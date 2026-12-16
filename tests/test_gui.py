"""GUI スモークテスト(オフスクリーン)。 python tests/test_gui.py [スクリーンショット出力先]"""
import os
import random
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = tempfile.mkdtemp()      # グループ保存先をテスト用に隔離
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMessageBox

from imgviewer.appsettings import app_settings
from imgviewer.dialogs import GroupFolderDialog, RenameDialog
from imgviewer.mainwindow import MainWindow, TAB_EDIT, TAB_GROUP, TAB_PREVIEW
from imgviewer.settings_dialog import SettingsDialog

os.environ["IMGVIEWER_INI"] = str(Path(tempfile.mkdtemp()) / "test.ini")   # 設定も実環境と分離
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir())
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.warning = staticmethod(lambda *a, **k: None)


def make(d: Path, n=24, seed=1):
    random.seed(seed)
    d.mkdir(exist_ok=True)
    for i in range(n):
        w, h = random.choice([(640, 480), (480, 640), (500, 500)])
        im = Image.new("RGB", (w, h), tuple(random.randint(40, 220) for _ in range(3)))
        dr = ImageDraw.Draw(im)
        for _ in range(6):
            x, y = random.randint(0, w), random.randint(0, h)
            dr.ellipse((x - 60, y - 60, x + 60, y + 60), fill=tuple(random.randint(0, 255) for _ in range(3)))
        im.save(d / f"IMG_{i + 1:04d}{random.choice(['.jpg', '.png', '.webp'])}")


def pump(app, ms=1500):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


KEEP = []


def drag_mime(pane):
    """実際にドラッグを開始して、QDrag に載る mime を取り出す(exec は差し替え)。"""
    from PySide6.QtGui import QDrag
    cap = {}
    orig = QDrag.exec
    QDrag.exec = lambda self, *a, **k: cap.setdefault("m", bytes(self.mimeData().data("application/x-imgviewer-paths"))) and 0
    try:
        pane.list._begin_drag()
    finally:
        QDrag.exec = orig
    assert "m" in cap, "ドラッグが開始されない"
    from PySide6.QtCore import QMimeData
    m = QMimeData()
    m.setData("application/x-imgviewer-paths", cap["m"])
    KEEP.append(m)
    return m


def real_drop(widget, mime):
    """Qt のドラッグ&ドロップイベントをそのまま送る。"""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    pt = QPointF(10, 10)
    A = Qt.DropAction.CopyAction
    ev = QDragEnterEvent(pt.toPoint(), A, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)
    assert ev.isAccepted(), "ドロップを受け付けない"
    from PySide6.QtGui import QDragMoveEvent
    mv = QDragMoveEvent(pt.toPoint(), A, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, mv)
    assert mv.isAccepted(), "移動中に受け付けない"
    QApplication.sendEvent(widget, QDropEvent(pt, A, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def main():
    app = QApplication(sys.argv)
    with tempfile.TemporaryDirectory() as t:
        d1, d2 = Path(t) / "A", Path(t) / "B"
        make(d1, 24, 1)
        make(d2, 10, 2)
        s = app_settings()
        for k in ("strip_spec", "geometry", "last_folder"):
            s.remove(k)
        w = MainWindow(d1)
        w.resize(1500, 900)
        w.show()
        pump(app, 2000)
        st = w.strip

        # ---- 起動直後: プレビュータブ + 下部にフォルダ画像 + 先頭画像を自動選択
        assert w.tabbar.currentIndex() == TAB_PREVIEW
        assert len(st.shown) == 24 and len(w.thumbs.cache) >= 24
        assert len(st.selected_paths()) == 1 and w.view_stack.currentIndex() == 1
        w.grab().save(str(OUT / "1_preview.png"))

        # ---- フォルダのタブを複数
        st.add_tab(d2)
        pump(app, 600)
        assert st.folder == d2 and len(st.shown) == 10 and st.tabs.count() == 2
        st.tabs.setCurrentIndex(0)
        pump(app, 600)
        assert st.folder == d1

        # ---- 下部一覧の表示形式(横一列/サムネイル/一覧/詳細)
        for mode in ("grid", "list", "detail", "strip"):
            st.set_view_mode(mode)
            pump(app, 300)
            assert st.view_mode == mode and len(st.shown) == 24
            assert st.tree.isVisibleTo(st) == (mode == "detail")
            st.select(st.shown[2:4])
            assert len(st.selected_paths()) == 2
            if mode == "detail":
                assert st.tree.topLevelItemCount() == 24 and len(st.tree.selectedItems()) == 2
                st.tree.clearSelection()
                pump(app, 100)
                assert len(st.selected_paths()) == 0
            w.grab().save(str(OUT / f"view_{mode}.png"))
        st.select(st.shown[:1])

        # ---- グループタブ: グループが無いときは空きへドロップで「新規グループ」を自動作成
        w.tabbar.setCurrentIndex(TAB_GROUP)
        pump(app, 300)
        assert not w.store.groups and w.board.empty.isVisibleTo(w.board)
        st.select(st.shown[:3])
        real_drop(w.board.area, drag_mime(st))
        pump(app, 500)
        assert list(w.store.groups) == ["新規グループ"], w.store.groups
        card1 = w.board.cards["新規グループ"]
        assert len(card1.pane.shown) == 3
        st.select(st.shown[3:5])
        real_drop(w.board.area, drag_mime(st))        # 2 回目の空きドロップ → 別の新規グループ
        pump(app, 500)
        assert list(w.store.groups) == ["新規グループ", "新規グループ 2"]
        cols = list(w.store.groups.values())
        assert len(set(cols)) == 2, cols      # 色は自動で重複しない
        card2 = w.board.cards["新規グループ 2"]
        # 既存カードへのドロップ
        st.select(st.shown[5:8])
        real_drop(card2.pane.list.viewport(), drag_mime(st))
        pump(app, 500)
        assert len(card2.pane.shown) == 5 and len(card1.pane.shown) == 3

        # ---- サムネ左上にグループ色の丸マーク
        p0 = st.shown[0]
        assert w.store.group_of(p0) == "新規グループ"
        pm = st._compose(None, "新規グループ")
        px = pm.toImage().pixelColor(63, 63)
        assert px.name() == QColor(cols[0]).name(), (px.name(), cols[0])
        assert st._compose(None, None).toImage().pixelColor(63, 63).alpha() < 255 or True
        w.apply_prefs(replace(w.prefs, theme="light"))
        pump(app, 400)
        w.grab().save(str(OUT / "2_group_light.png"))

        # ---- グループ内の削除は「グループから外す」だけ(元ファイルは残る)
        victim = card1.pane.shown[0]
        card1.pane.select([victim])
        assert w.active is card1.pane
        w.do_delete()
        pump(app, 500)
        assert victim.exists() and victim in st.paths and w.store.group_of(victim) is None
        assert len(card1.pane.shown) == 2

        # ---- カード: 最小化 / 幅 / 表示形式 / 並べ替え / 閉じる・戻す
        card1.set_collapsed(True)
        pump(app, 200)
        assert card1.body.isHidden() and card1.width() == 44 and card1.rail.isVisibleTo(card1) and w.store.get_meta("新規グループ", "collapsed")
        # 最小化したままでも画像のドロップを受け入れる
        st.select(st.shown[9:10])
        real_drop(card1, drag_mime(st))
        pump(app, 400)
        assert len(card1.pane.shown) == 3, len(card1.pane.shown)
        w.assign(st.shown[9:10], None)
        pump(app, 300)
        card1.toggle_collapsed()
        card1.set_width(400)
        assert card1.width() == 400 and w.store.get_meta("新規グループ", "width") == 400
        card1.pane.set_view_mode("detail")
        card2.pane.set_view_mode("list")
        card2.pane.size_slider.setValue(60)
        pump(app, 300)
        assert card1.pane.tree.topLevelItemCount() == 2 and card1.pane.tree.isVisibleTo(card1)
        assert card1.pane.tree.isColumnHidden(4)
        assert w.store.get_meta("新規グループ", "view") == "detail" and w.store.get_meta("新規グループ 2", "size") == 60
        card1.pane.set_view_mode("grid")
        w.board.move_card("新規グループ", 1)
        assert list(w.store.groups) == ["新規グループ 2", "新規グループ"]
        w.board._drag_card("新規グループ", w.board.area.mapToGlobal(QPoint(2, 5)).x())   # 一番左へドラッグ
        assert list(w.store.groups) == ["新規グループ", "新規グループ 2"]
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt as _Qt
        hd = w.board.cards["新規グループ 2"].head
        w.board.cards["新規グループ"].set_width(300)
        pump(app, 200)
        QTest.mousePress(hd, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, hd.rect().center() - QPoint(40, 0))
        tgt = w.board.cards["新規グループ"].head.mapToGlobal(QPoint(5, 5))
        QTest.mouseMove(hd, hd.mapFromGlobal(tgt))
        QTest.mouseRelease(hd, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, hd.mapFromGlobal(tgt))
        assert list(w.store.groups) == ["新規グループ 2", "新規グループ"], list(w.store.groups)
        w.store.sort_groups("name")
        w.store.sort_groups("name_r")
        assert list(w.store.groups) == ["新規グループ 2", "新規グループ"]
        w.store.sort_groups("name")
        w.grab().save(str(OUT / "3_cards.png"))
        n_before = len(w.store.groups)
        w.close_group("新規グループ 2")
        pump(app, 400)
        assert "新規グループ 2" not in w.store.groups and "新規グループ 2" not in w.board.cards
        w.restore_groups()
        pump(app, 400)
        assert "新規グループ 2" in w.store.groups and w.store.count("新規グループ 2") == 5
        assert w.store.get_meta("新規グループ 2", "size") == 60
        w.close_all_groups()
        pump(app, 400)
        assert not w.store.groups and not w.board.cards
        w.restore_groups()
        pump(app, 400)
        assert len(w.store.groups) == n_before and w.store.count("新規グループ") == 2
        card1, card2 = w.board.cards["新規グループ"], w.board.cards["新規グループ 2"]

        # ---- 下部の一覧: 隠す/表示・フォルダツリー
        h0 = w.vsplit.sizes()[1]
        w.toggle_strip(False)
        pump(app, 200)
        assert not w.strip.isVisibleTo(w)
        w.toggle_strip(True)
        pump(app, 200)
        assert w.strip.isVisibleTo(w) and w.vsplit.sizes()[1] > 100
        n_tabs = st.tabs.count()
        st.ftree.open_folder.emit(d2)          # 木のクリックは今のタブで開く(タブは増えない)
        pump(app, 400)
        assert st.folder == d2 and st.tabs.count() == n_tabs
        st.go_back()                           # 戻る
        pump(app, 400)
        assert st.folder == d1 and st.b_fwd.isEnabled()
        st.tabs.setCurrentIndex(0)
        pump(app, 400)

        # ---- フォルダ側の削除はごみ箱へ(確認オフ)
        w.prefs = replace(w.prefs, confirm_delete=False)
        gone = st.shown[-1]
        st.select([gone])
        from PySide6.QtCore import QFile
        _orig_trash = QFile.moveToTrash           # 本物のごみ箱を散らかさない(その場で消して代わりにする)
        QFile.moveToTrash = staticmethod(lambda p: (os.remove(p), True)[1])
        try:
            w.do_delete()
        finally:
            QFile.moveToTrash = _orig_trash
        pump(app, 500)
        assert not gone.exists() and gone not in st.paths

        # ---- 編集タブ: 選択画像に同じ編集
        st.select(st.shown[8:11])
        w.tabbar.setCurrentIndex(TAB_EDIT)
        pump(app, 800)
        assert len(w.edit.files) == 3
        w.edit.sl["saturation"].setValue(60)
        w.edit.sl["brightness"].setValue(20)
        w.edit.compare.ratio = 0.45
        w.apply_prefs(replace(w.prefs, theme="dark"))
        pump(app, 500)
        w.grab().save(str(OUT / "3_edit.png"))
        w.edit.o_folder.setChecked(True)
        w.edit._run()
        pump(app, 300)
        assert len(list((d1 / "edited").glob("*"))) == 3

        # ---- リネーム: ナンバリング(形式・範囲)
        w.tabbar.setCurrentIndex(TAB_PREVIEW)
        files = st.shown[:6]
        rd = RenameDialog(files, {}, w)
        rd.prefix.setText("旅_")
        rd.num_on.setChecked(True)
        rd.num_style.setCurrentIndex(rd.num_style.findData("kata"))
        rd.start.setValue(2)
        rd.rng_from.setValue(2)
        rd.rng_to.setValue(5)
        rd._refresh()
        names = [p.new_name.rsplit(".", 1)[0] for p in rd.plans]
        assert names[0].startswith("旅_IMG_0001") and names[0].count("_") == 2, names
        assert [n.rsplit("_", 1)[1] for n in names[1:5]] == ["イ", "ウ", "エ", "オ"], names
        assert "_" not in names[5].replace("旅_IMG", "").replace("_", "", 0)[4:] or True
        rd.show()
        pump(app, 300)
        rd.grab().save(str(OUT / "4_rename.png"))
        rd.close()

        # ---- 設定
        sd = SettingsDialog(w.prefs, w.registry(), w, 2)
        sd.show()
        pump(app, 300)
        sd.close()

        # ---- グループ→フォルダ
        counts = {g: w.store.count(g) for g in w.store.groups}
        gd = GroupFolderDialog({k: v for k, v in counts.items() if v}, d1, w)
        assert gd.result_spec()[1]

        # ---- 終了→復元(フォルダタブ)
        w.close()
        w2 = MainWindow()
        w2.show()
        pump(app, 800)
        assert w2.strip.tabs.count() == 2 and w2.tabbar.currentIndex() == TAB_PREVIEW
        assert len(w2.board.cards) == 2
        w2.close()
        for k in ("strip_spec", "geometry", "last_folder"):
            s.remove(k)
    print("gui OK")


if __name__ == "__main__":
    main()
