"""v0.6.0: 並べて比べる・ふるい分け・撮影日/カメラ・クリップボード・一括編集の設定・ほかのアプリで開く。

offscreen。保存先・設定は一時フォルダ。確認や完了のメッセージは差し替えて画面に出さない。
python tests/test_v060.py
"""
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["IMGVIEWER_INI"] = str(TMP / "t.ini")
os.environ["IMGVIEWER_DATA"] = str(TMP / "data")
sys.path.insert(0, str(ROOT))

import piexif  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QFile, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

# メッセージは出さずに記録する(「はい」を返す)
ASKED: list[str] = []
QMessageBox.question = staticmethod(lambda *a, **k: (ASKED.append(a[2] if len(a) > 2 else ""),
                                                     QMessageBox.StandardButton.Yes)[1])
QMessageBox.information = staticmethod(lambda *a, **k: ASKED.append(a[2] if len(a) > 2 else ""))
QMessageBox.warning = staticmethod(lambda *a, **k: ASKED.append("warn: " + (a[2] if len(a) > 2 else "")))
QFile.moveToTrash = staticmethod(lambda p: (os.remove(p), True)[1])   # 本物のごみ箱を使わない


def jpeg(path: Path, color, size=(320, 240), shot: str | None = None, model: str | None = None, make=None):
    im = Image.new("RGB", size, color)
    exif = {"0th": {}, "Exif": {}}
    if shot:
        exif["Exif"][piexif.ExifIFD.DateTimeOriginal] = shot.encode()
    if model:
        exif["0th"][piexif.ImageIFD.Model] = model.encode()
    if make:
        exif["0th"][piexif.ImageIFD.Make] = make.encode()
    im.save(path, quality=90, exif=piexif.dump(exif))
    os.utime(path, (time.time(), time.time()))
    return path


def settle(ms=80):
    for _ in range(4):
        app.processEvents()
        QTest.qWait(ms // 4)


def activate(widget):
    """offscreen ではウィンドウが自動で「使用中」にならないので、本物の画面と同じにする。"""
    widget.activateWindow()
    QApplication.setActiveWindow(widget) if hasattr(QApplication, "setActiveWindow") else None
    widget.setFocus()
    settle()
    assert QApplication.activeWindow() is widget, QApplication.activeWindow()


def window(folder):
    from imgviewer.mainwindow import MainWindow
    w = MainWindow(folder)
    w.show()
    settle()
    return w


# ---------------------------------------------------------------- 並べて比べる
def test_compare():
    f = TMP / "cmp"
    f.mkdir()
    a = jpeg(f / "a.jpg", (200, 0, 0), (800, 600))
    b = jpeg(f / "b.jpg", (0, 0, 200), (400, 300))
    c = jpeg(f / "c.jpg", (0, 200, 0), (600, 600))
    w = window(f)
    try:
        w.strip.select([a])
        w.compare_selected()                                  # 1枚では開かない
        assert w.__dict__.get("compare_dialog") is None and ASKED
        w.strip.select([a, b, c])
        w.compare_selected()
        dlg = w.compare_dialog
        activate(dlg)
        assert len(dlg.cells) == 3
        va, vb = dlg.cells[0].view, dlg.cells[1].view
        va.zoom_by(2.0)
        assert abs(vb.zoom - 2.0) < 1e-6
        # 解像度が違っても同じ大きさで見える
        assert abs(va.transform().m11() * 800 - vb.transform().m11() * 400) < 2
        va.horizontalScrollBar().setValue(va.horizontalScrollBar().value() + 40)
        assert abs(va.cx - vb.cx) < 1e-6 and va.cx > 0.5
        dlg.sync.setChecked(False)                           # 連動を切る
        va.zoom_by(1.5)
        assert abs(vb.zoom - 2.0) < 1e-6
        dlg.sync.setChecked(True)
        QTest.keyClick(dlg, Qt.Key.Key_0)
        assert all(abs(c_.view.zoom - 1.0) < 1e-6 for c_ in dlg.cells)
        dlg.select(dlg.cells[1])
        QTest.keyClick(dlg, Qt.Key.Key_4)
        assert w.labels.rating_of(b) == 4 and "★★★★" in dlg.cells[1].caption.text()
        dlg.remove(dlg.cells[2])
        assert len(dlg.cells) == 2
        dlg.select(dlg.cells[1])
        dlg.pick_in_list()
        settle()
        assert w.strip.selected_paths() == [b]
    finally:
        w.close()


# ---------------------------------------------------------------- ふるい分け
def test_cull():
    f = TMP / "cull"
    f.mkdir()
    ps = [jpeg(f / f"c{i}.jpg", (i * 40, 80, 120)) for i in range(5)]
    w = window(f)
    try:
        w.strip.select([ps[1]])
        w.start_cull()
        dlg = w.cull_dialog
        activate(dlg)
        assert dlg.current() == ps[1]
        QTest.keyClick(dlg, Qt.Key.Key_P)                    # 残す → 次へ
        assert dlg.marks[ps[1]] == "keep" and dlg.current() == ps[2]
        QTest.keyClick(dlg, Qt.Key.Key_X)                    # 不要 → 次へ
        QTest.keyClick(dlg, Qt.Key.Key_Down)                 # 不要(↓)
        assert dlg.marks[ps[2]] == dlg.marks[ps[3]] == "reject" and dlg.current() == ps[4]
        QTest.keyClick(dlg, Qt.Key.Key_3)                    # 星
        assert w.labels.rating_of(ps[4]) == 3
        QTest.keyClick(dlg, Qt.Key.Key_Left)
        QTest.keyClick(dlg, Qt.Key.Key_U)                    # 印を外す(移動しない)
        assert ps[3] not in dlg.marks and dlg.current() == ps[3]
        assert "残す 1" in dlg.counts.text() and "不要 1" in dlg.counts.text()
        # Esc → 片付け方を聞く。「続ける」なら閉じない
        dlg.ask_finish = lambda: "cancel"
        QTest.keyClick(dlg, Qt.Key.Key_Escape)
        assert dlg.isVisible()
        # 色タグにする
        dlg.ask_finish = lambda: "tag"
        dlg.finish()
        settle()
        assert w.labels.color_of(ps[1]) == "green" and w.labels.color_of(ps[2]) == "red"
        assert all(p.exists() for p in ps)
        # もう一度: 不要をごみ箱へ
        w.strip.select([ps[0]])
        w.start_cull()
        dlg = w.cull_dialog
        activate(dlg)
        dlg.mark("reject")
        dlg.mark("keep")
        dlg.finish("trash")
        settle()
        assert not ps[0].exists() and ps[1].exists() and ps[0] not in w.strip.paths
        # 残すを一覧で選ぶ
        w.strip.select([ps[2]])
        w.start_cull()
        dlg = w.cull_dialog
        activate(dlg)
        dlg.mark("keep")
        dlg.mark("keep")
        dlg.finish("select")
        settle()
        assert w.strip.selected_paths() == [ps[2], ps[3]]
    finally:
        w.close()


# ---------------------------------------------------------------- 撮影日・カメラ
def test_shot_sort_and_filter():
    from imgviewer import shotinfo
    f = TMP / "shot"
    f.mkdir()
    p1 = jpeg(f / "z_old.jpg", (10, 10, 10), shot="2024:05:03 10:00:00", model="Canon EOS R6", make="Canon")
    p2 = jpeg(f / "a_new.jpg", (20, 20, 20), shot="2026:08:15 09:30:00", model="iPhone 15", make="Apple")
    p3 = jpeg(f / "m_mid.jpg", (30, 30, 30), shot="2026:08:01 12:00:00", model="iPhone 15", make="Apple")
    p4 = f / "none.png"
    Image.new("RGB", (50, 50)).save(p4)
    assert shotinfo.info(p1) == (datetime(2024, 5, 3, 10), "Canon EOS R6")
    assert shotinfo.info(p2)[1] == "Apple iPhone 15"
    assert shotinfo.info(p4) == (None, None)
    w = window(f)
    try:
        st = w.strip
        st.sort_box.setCurrentIndex(st.sort_box.findData("shot_r"))
        settle()
        # 撮影日がない none.png は更新日時(今)で並ぶので先頭
        assert st.shown == [p4, p2, p3, p1], [p.name for p in st.shown]
        st.sort_box.setCurrentIndex(st.sort_box.findData("shot"))
        assert st.shown.index(p1) < st.shown.index(p3) < st.shown.index(p2)
        months, cams = st.shot_values()
        assert months == {"2024-05": 1, "2026-08": 2, "日付なし": 1}
        assert cams == {"Canon EOS R6": 1, "Apple iPhone 15": 2, "不明": 1}
        st.set_filter(months={"2026-08"})
        assert set(st.shown) == {p2, p3} and st.b_filter.isChecked()
        st.set_filter(months=set(), cameras={"Canon EOS R6", "不明"})
        assert set(st.shown) == {p1, p4}
        st._fill_filter_menu()
        titles = [a.text() for a in st.filter_menu.actions()]
        assert any(t.startswith("撮影した月") for t in titles) and any(t.startswith("カメラ") for t in titles)
        st.set_filter(colors=set(), min_rating=0, unrated=False, months=set(), cameras=set())
        assert len(st.shown) == 4 and not st.b_filter.isChecked()
    finally:
        w.close()


# ---------------------------------------------------------------- クリップボード
def test_copy_image():
    f = TMP / "clip"
    f.mkdir()
    a = jpeg(f / "a.jpg", (250, 10, 10), (64, 48))
    b = jpeg(f / "b.jpg", (10, 250, 10), (64, 48))
    w = window(f)
    try:
        w.strip.select([a, b])
        w.copy_image()
        md = QApplication.clipboard().mimeData()
        assert md.hasImage()
        img = QApplication.clipboard().image()
        assert img.width() == 64 and img.pixelColor(10, 10).red() > 200
        assert [Path(u.toLocalFile()) for u in md.urls()] == [a, b]
    finally:
        # offscreen では、クリップボードにデータを残したまま終わると終了時に落ちる(本物の Windows 画面では落ちない)
        QApplication.clipboard().clear()
        w.close()


# ---------------------------------------------------------------- 一括編集の設定
def test_presets():
    from imgviewer import editpresets
    from imgviewer.ops import EditParams, MetaParams, OutputParams
    d = editpresets.make(EditParams(brightness=10, resize_mode="long_side", resize_value=100),
                         MetaParams(remove_gps=True, artist="Me", date_mode="set"),
                         OutputParams(mode="folder", folder_name="web", convert_to=".jpg", quality=80))
    edit, meta, out = editpresets.to_params(d)
    assert edit.brightness == 10 and meta.remove_gps and meta.artist == "Me" and meta.date_mode == "none"
    assert out.mode == "folder" and out.convert_to == ".jpg" and out.quality == 80
    text = editpresets.describe(d)
    for word in ("明度 +10", "長い辺を 100px", "位置情報を削除", ".jpg", "web"):
        assert word in text, text
    # 古い形式(見た目だけ)も読める
    from imgviewer.appsettings import app_settings
    s = app_settings()
    s.setValue("edit_presets", '{"old": {"brightness": 5, "grayscale": true}}')
    old = editpresets.load_all(s)["old"]
    e2, _m2, o2 = editpresets.to_params(old)
    assert e2.brightness == 5 and e2.grayscale and o2 is None
    # 編集タブで保存 → 読み込み
    f = TMP / "preset"
    f.mkdir()
    src = [jpeg(f / f"p{i}.jpg", (100, 100, 100), (400, 300)) for i in range(2)]
    w = window(f)
    try:
        ed = w.edit
        ed.set_files(src)
        ed.sl["brightness"].setValue(20)
        ed.m_gps.setChecked(True)
        ed.o_folder.setChecked(True)
        ed.o_folder_t.setText("web")
        ed.rs_mode.setCurrentIndex(ed.rs_mode.findData("long_side"))
        ed.rs_val.setValue(200)
        from PySide6.QtWidgets import QInputDialog
        orig = QInputDialog.getText
        QInputDialog.getText = staticmethod(lambda *a, **k: ("Web用", True))
        ed._save_preset()
        QInputDialog.getText = orig
        saved = editpresets.load_all(w.settings)["Web用"]
        assert saved["meta"]["remove_gps"] and saved["out"]["folder_name"] == "web"
        ed._reset_all()
        ed.o_suffix.setChecked(True)
        ed.preset_box.setCurrentIndex(ed.preset_box.findData("Web用"))
        ed._apply_preset()
        assert ed.sl["brightness"].value() == 20 and ed.m_gps.isChecked() and ed.o_folder.isChecked()
        # 右クリックの「保存した設定で一括編集」(確認 → 実行)
        ASKED.clear()
        res = w.run_preset("Web用", src)
        assert res is not None and all(r.ok for r in res), [r.message for r in res]
        outs = sorted((f / "web").glob("*.jpg"))
        assert [o.name for o in outs] == ["p0.jpg", "p1.jpg"]
        with Image.open(outs[0]) as im:
            assert max(im.size) == 200
        assert any("Web用" in q and "位置情報を削除" in q for q in ASKED)
        assert all(p.exists() for p in src)                 # 元は残る
    finally:
        w.close()


# ---------------------------------------------------------------- ほかのアプリで開く
def test_open_with():
    f = TMP / "openwith"
    f.mkdir()
    a = jpeg(f / "a b.jpg", (1, 2, 3))
    log = TMP / "args.txt"
    bat = TMP / "fakeapp.bat"
    bat.write_bytes(f'@echo off\r\necho %* > "{log}"\r\n'.encode("mbcs"))
    w = window(f)
    try:
        assert w.open_with_apps() == []
        w.add_open_with(str(bat), "テストアプリ")
        w.add_open_with(str(bat), "同じアプリ")                # 同じ場所は置き換え
        apps = w.open_with_apps()
        assert len(apps) == 1 and apps[0]["name"] == "同じアプリ"
        from PySide6.QtWidgets import QMenu
        m = QMenu()
        w._fill_open_with_menu(m)
        assert [x.text() for x in m.actions()][0] == "同じアプリ"
        proc = w.open_with(0, [a])
        proc.wait(10)
        assert wait_file(log) and "a b.jpg" in log.read_text(encoding="mbcs")
        w.remove_open_with(0)
        assert w.open_with_apps() == []
        # 見つからないアプリは知らせる
        w.add_open_with(str(TMP / "nothing.exe"), "なし")
        ASKED.clear()
        assert w.open_with(0, [a]) is None and any("見つかりません" in q or "nothing" in q for q in ASKED)
    finally:
        w.close()


def wait_file(p: Path, sec=5.0) -> bool:
    end = time.time() + sec
    while time.time() < end:
        if p.exists() and p.stat().st_size:
            return True
        time.sleep(0.05)
    return False


def test_dup_compare_and_keys():
    import shutil
    f = TMP / "dupcmp"
    f.mkdir()
    a = jpeg(f / "a.jpg", (120, 40, 40), (300, 200))
    shutil.copy(a, f / "a2.jpg")
    w = window(f)
    try:
        w.find_similar()
        dlg = w.dup_dialog
        dlg.start()
        assert dlg.wait_done()
        assert sorted(p.name for p in dlg.compare_paths()) == ["a.jpg", "a2.jpg"]
        dlg.compare()
        assert len(dlg._compare.cells) == 2
        dlg._compare.close()
        dlg.close()
        keys = {w.act(i).shortcut().toString() for i in ("compare", "cull", "copy_image")}
        assert keys == {"Ctrl+K", "Ctrl+J", "Ctrl+Shift+C"}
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
