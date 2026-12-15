"""スライドショー・似た画像探し・フォルダの自動更新のテスト(offscreen。保存先は一時フォルダ)。

python tests/test_stage4.py
"""
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["IMGVIEWER_INI"] = str(TMP / "t.ini")
os.environ["IMGVIEWER_DATA"] = str(TMP / "data")
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageEnhance  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from imgviewer import dupfind  # noqa: E402


def photo(seed, size=(640, 480)):
    r = random.Random(seed)
    im = Image.new("RGB", size, (r.randint(0, 255), r.randint(0, 255), r.randint(0, 255)))
    d = ImageDraw.Draw(im)
    for _ in range(25):
        x, y = r.randint(0, size[0] - 40), r.randint(0, size[1] - 40)
        d.ellipse((x, y, x + r.randint(20, 200), y + r.randint(20, 200)),
                  fill=(r.randint(0, 255), r.randint(0, 255), r.randint(0, 255)))
    return im


def make_set(folder: Path) -> Path:
    """a.jpg と同じ中身 a_copy.jpg、縮小 a_small.png、明るさ違い a_bright.jpg、別の写真 b/c、サブフォルダに b の複製。"""
    folder.mkdir(parents=True)
    a = photo(1)
    a.save(folder / "a.jpg", quality=92)
    shutil.copy(folder / "a.jpg", folder / "a_copy.jpg")
    a.resize((320, 240)).save(folder / "a_small.png")
    ImageEnhance.Brightness(a).enhance(1.1).save(folder / "a_bright.jpg", quality=80)
    photo(2).save(folder / "b.jpg")
    photo(3).save(folder / "c.jpg")
    (folder / "sub").mkdir()
    shutil.copy(folder / "b.jpg", folder / "sub" / "b_dup.jpg")
    return folder


def settle(ms=60):
    for _ in range(5):
        app.processEvents()
        QTest.qWait(ms // 5 or 1)


def wait_until(cond, ms=4000):
    for _ in range(ms // 50):
        if cond():
            return True
        QTest.qWait(50)
    return cond()


def window(folder):
    from imgviewer.mainwindow import MainWindow
    w = MainWindow(folder)
    w.show()
    settle()
    return w


# ---------------------------------------------------------------- 似た画像(計算)
def test_dupfind_levels():
    f = make_set(TMP / "calc")
    names = lambda cl: [sorted(i.path.name for i in c.items) for c in cl]  # noqa: E731
    exact = dupfind.find(dupfind.list_targets(f, False), -1)
    assert names(exact) == [["a.jpg", "a_copy.jpg"]] and exact[0].exact
    near = dupfind.find(dupfind.list_targets(f, False), 8)
    assert names(near) == [["a.jpg", "a_bright.jpg", "a_copy.jpg", "a_small.png"]]
    assert near[0].keep.name in ("a.jpg", "a_copy.jpg")              # 大きい方を残す
    rec = dupfind.find(dupfind.list_targets(f, True), -1)
    assert sorted(names(rec)) == [["a.jpg", "a_copy.jpg"], ["b.jpg", "b_dup.jpg"]]
    # 途中でやめられる
    assert dupfind.find(dupfind.list_targets(f, False), 8, cancelled=lambda: True) == []
    # 読めないファイルがあっても止まらない
    (f / "broken.jpg").write_bytes(b"not an image")
    assert names(dupfind.find(dupfind.list_targets(f, False), 8))[0][0] == "a.jpg"


# ---------------------------------------------------------------- 似た画像(画面)
def test_dup_dialog_trash_and_select():
    f = make_set(TMP / "dlg")
    w = window(f)
    try:
        w.find_similar()
        dlg = w.dup_dialog
        assert dlg is not None and dlg.folder == f
        dlg.level.setCurrentIndex(dlg.level.findData(8))
        dlg.start()
        assert dlg.wait_done()
        assert dlg.tree.topLevelItemCount() == 1 and len(dlg.file_items()) == 4
        assert not dlg.b_trash.isEnabled()
        dlg.check_all_but_keep()
        checked = dlg.checked_paths()
        assert len(checked) == 3 and dlg.clusters[0].keep not in checked
        assert "3 枚" in dlg.b_trash.text()
        # 確認で「いいえ」なら何もしない
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.No)
        dlg.trash_checked()
        assert all(p.exists() for p in checked)
        # 「はい」でごみ箱へ(本物のごみ箱を使うが、テスト用の一時ファイルだけ)
        moved = []
        w.trash_files = lambda paths: (moved.extend(paths) or (list(paths), []))
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
        dlg.trash_checked()
        QMessageBox.question = orig
        assert sorted(moved) == sorted(checked)
        assert dlg.tree.topLevelItemCount() == 0 and not dlg.b_trash.isEnabled()   # 1枚になった組は消える
        # サブフォルダも含めて探し直し → 一覧で選ぶ
        del w.trash_files
        dlg.sub.setChecked(True)
        dlg.level.setCurrentIndex(dlg.level.findData(-1))
        dlg.start()
        assert dlg.wait_done()
        assert dlg.tree.topLevelItemCount() == 2
        first = dlg.file_items()[0]
        first.setCheckState(0, Qt.CheckState.Checked)
        dlg.select_in_list()
        assert w.strip.selected_paths() == [Path(first.data(0, 256))]
        # 設定が残る
        assert int(w.settings.value("dup_level")) == -1
    finally:
        w.close()


def test_trash_files():
    """trash_files: ファイルを移し、グループ・ラベルからも外し、一覧から消える。
    本物のごみ箱を散らかさないよう、ごみ箱への移動は「その場で消す」に差し替えて確かめる。"""
    from PySide6.QtCore import QFile
    f = TMP / "trash"
    f.mkdir()
    photo(5).save(f / "x.jpg")
    shutil.copy(f / "x.jpg", f / "x_copy.jpg")
    w = window(f)
    orig = QFile.moveToTrash
    QFile.moveToTrash = staticmethod(lambda p: (os.remove(p), True)[1])
    try:
        w.labels.set_rating([f / "x_copy.jpg"], 4)
        w.store.set([f / "x_copy.jpg"], w.store.ensure("T"))
        gone, failed = w.trash_files([f / "x_copy.jpg"])
        assert gone == [f / "x_copy.jpg"] and not failed
        assert not (f / "x_copy.jpg").exists()
        assert w.labels.rating_of(f / "x_copy.jpg") == 0 and w.store.group_of(f / "x_copy.jpg") is None
        assert f / "x_copy.jpg" not in w.strip.paths
    finally:
        QFile.moveToTrash = orig
        w.close()


# ---------------------------------------------------------------- スライドショー
def test_slideshow():
    f = TMP / "show"
    f.mkdir()
    for i in range(4):
        photo(10 + i, (200, 150)).save(f / f"s{i}.jpg")
    (f / "zz_broken.jpg").write_bytes(b"bad")
    w = window(f)
    try:
        w.labels.set_rating([f / "s1.jpg", f / "s3.jpg"], 4)
        w.strip.set_filter(min_rating=4)                 # 絞り込みどおりに流れる
        w.strip.select([f / "s3.jpg"])
        settle()
        w.start_slideshow()
        ss = w.slideshow
        assert ss is not None and ss.files == [f / "s1.jpg", f / "s3.jpg"] and ss.current() == f / "s3.jpg"
        assert ss.timer.isActive() and ss.timer.interval() == 5000
        QTest.keyClick(ss, Qt.Key.Key_Right)
        assert ss.current() == f / "s1.jpg"
        QTest.keyClick(ss, Qt.Key.Key_Left)
        assert ss.current() == f / "s3.jpg"
        QTest.keyClick(ss, Qt.Key.Key_Space)
        assert ss.paused and not ss.timer.isActive()
        QTest.keyClick(ss, Qt.Key.Key_Space)
        assert not ss.paused and ss.timer.isActive()
        QTest.keyClick(ss, Qt.Key.Key_Up)
        assert ss.interval == 8 and int(w.settings.value("slideshow_interval")) == 8
        QTest.keyClick(ss, Qt.Key.Key_R)
        assert ss.shuffled and ss.current() == f / "s3.jpg" and sorted(ss.files) == sorted(ss.order)
        QTest.keyClick(ss, Qt.Key.Key_R)
        assert ss.files == ss.order
        ss.grab()                                         # 描けること
        QTest.keyClick(ss, Qt.Key.Key_Escape)
        settle()
        assert w.slideshow is None
        # 自動で進む(間隔を短くして確かめる)
        w.strip.set_filter(min_rating=0)
        w.strip.select([f / "s0.jpg"])
        w.start_slideshow()
        ss = w.slideshow
        assert ss.interval == 8                           # 前回の間隔を覚えている
        ss.timer.start(50)
        assert wait_until(lambda: ss.current() != f / "s0.jpg", 2000)
        # 読めない画像でも止まらない
        ss.index = ss.files.index(f / "zz_broken.jpg")
        ss._load()
        assert ss.error and ss.grab() is not None
        ss.close()
        settle()
    finally:
        w.close()


# ---------------------------------------------------------------- フォルダの自動更新
def test_auto_refresh_folder_and_groups():
    f = TMP / "watch"
    f.mkdir()
    for i in range(3):
        photo(20 + i, (60, 40)).save(f / f"w{i}.png")
    w = window(f)
    try:
        assert len(w.strip.paths) == 3
        photo(30, (60, 40)).save(f / "new.png")
        assert wait_until(lambda: len(w.strip.paths) == 4), "追加が反映されない"
        (f / "w0.png").unlink()
        assert wait_until(lambda: len(w.strip.paths) == 3), "削除が反映されない"
        # 別のフォルダにあるグループの画像を、エクスプローラーで消した場合
        other = TMP / "watch_other"
        other.mkdir()
        photo(40, (60, 40)).save(other / "g.png")
        w.store.set([other / "g.png", f / "w1.png"], w.store.ensure("G"))
        settle()
        card = w.board.cards["G"].pane
        assert len(card.paths) == 2
        assert str(other) in w.board.watcher.directories()
        (other / "g.png").unlink()
        assert wait_until(lambda: len(card.paths) == 1), "グループのカードに反映されない"
        (f / "w1.png").rename(f / "w1_renamed.png")
        assert wait_until(lambda: len(card.paths) == 0 and f / "w1_renamed.png" in w.strip.paths)
    finally:
        w.close()


def test_actions_and_shortcuts():
    f = TMP / "act"
    f.mkdir()
    photo(50, (60, 40)).save(f / "a.png")
    w = window(f)
    try:
        assert w.act("slideshow").shortcut().toString() == "F11"
        assert w.act("find_similar").shortcut().toString() == "Ctrl+D"
        from imgviewer.shortcut_dialog import ShortcutDialog
        dlg = ShortcutDialog(w, w._actions)
        dlg.filter.setText("スライドショー")
        assert dlg.visible_count() >= 6
        dlg.close()
    finally:
        w.close()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
