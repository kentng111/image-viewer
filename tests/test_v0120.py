"""v0.12.0 のテスト(offscreen。保存先は一時フォルダ)。

python tests/test_v0120.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["IMGVIEWER_INI"] = str(TMP / "t.ini")
os.environ["IMGVIEWER_DATA"] = str(TMP / "data")
OUT = Path(os.environ.get("IMGVIEWER_SHOTS", TMP / "shots"))
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox  # noqa: E402

app = QApplication.instance() or QApplication([])


def make_images(folder: Path, n=5) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        p = folder / f"img{i}.png"
        Image.new("RGB", (40 + i, 30), (i * 40, 100, 200)).save(p)
        out.append(p)
    return out


def _settle(n=5):
    for _ in range(n):
        app.processEvents()
        QTest.qWait(20)


def _window(folder):
    from imgviewer.mainwindow import MainWindow
    w = MainWindow(folder)
    w.resize(1400, 900)
    w.show()
    _settle()
    return w


# ------------------------------------------------------------------ ① 小さな修正
def test_exif_text():
    from imgviewer.ops import _fmt
    assert _fmt(b"\x01\x02\x03\x00", 0x9101) == "Y Cb Cr"
    assert _fmt(b"0230") == "0230"
    assert _fmt(b"ASCII\x00\x00\x00hello", 0x9286) == "hello"
    assert _fmt(b"UNICODE\x00" + "こんにちは".encode("utf-16-le"), 0x9286) == "こんにちは"
    assert _fmt("abc\x00") == "abc"
    assert "\x01" not in _fmt(b"\x01\x02\x05\x09\x00\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b")


def test_rename_focus():
    from imgviewer.dialogs import RenameDialog
    d = RenameDialog([Path("a.jpg")], {})
    d.show()
    _settle()
    assert app.focusWidget() is d.prefix
    d.close()


def test_checkbox_style():
    """一覧の中のチェック欄にも四角い枠のスタイルが付いている。"""
    ss = app.styleSheet()
    from imgviewer import theme
    theme.apply_theme(app, theme.Prefs())
    ss = app.styleSheet()
    assert "QAbstractItemView::indicator" in ss and "QGroupBox::indicator" in ss
    QCheckBox()


# ------------------------------------------------------------------ ② 画像一覧
def test_strip_explorer():
    root = TMP / "explore"
    make_images(root, 3)
    sub = root / "sub_a"
    make_images(sub, 2)
    (root / "sub_b").mkdir()
    w = _window(root)
    st = w.strip
    try:
        _settle(10)
        # サブフォルダが一覧の先頭に並ぶ(画像の数・選択には入らない)
        assert [p.name for p in st.folder_shown] == ["sub_a", "sub_b"]
        assert len(st.shown) == 3 and st.list.count() == 5
        st.list.selectAll()
        assert all(p.suffix == ".png" for p in st.selected_paths())
        # ダブルクリック相当 → 今のタブでフォルダに入る(タブは増えない)
        n_tabs = st.tabs.count()
        st._item_activated(st.list.item(0))
        _settle(10)
        assert st.folder == sub and st.tabs.count() == n_tabs and len(st.shown) == 2
        assert st.address.text() == str(sub)
        # 親へ・戻る・進む
        st.go_up()
        _settle(10)
        assert st.folder == root
        st.go_back()
        _settle(10)
        assert st.folder == sub
        st.go_forward()
        _settle(10)
        assert st.folder == root
        # アドレス欄に入力して Enter
        st.address.setText(str(sub))
        st._address_entered()
        _settle(10)
        assert st.folder == sub
        # 中クリック相当 → 新しいタブ
        st.open_in_new_tab(root / "sub_b")
        _settle(10)
        assert st.tabs.count() == n_tabs + 1 and st.folder == root / "sub_b"
        # 画像をダブルクリック → 正しい画像が開く(フォルダの分だけずれない)
        st.tabs.setCurrentIndex(0)
        _settle(10)
        got = []
        st.open_requested.disconnect()          # 拡大ビューア(モーダル)を開かない
        st.open_requested.connect(lambda paths, i: got.append(paths[i]))
        st.set_folder(root)
        _settle(10)
        st._item_activated(st.items[str(st.shown[1])])
        assert got and got[-1] == st.shown[1]
        # 詳細表示にもフォルダの行
        st.set_view_mode("detail")
        _settle()
        assert st.tree.topLevelItem(0).text(1) == "フォルダ"
        st.set_view_mode("strip")
        # フォルダを出さない設定
        st.act_show_dirs.setChecked(False)
        _settle()
        assert st.list.count() == 3
        st.act_show_dirs.setChecked(True)
        # 木で今のフォルダが選ばれている
        st.ftree.reveal(sub)
        cur = st.ftree.currentItem()
        assert cur is not None and Path(cur.data(0, Qt.ItemDataRole.UserRole)) == sub
        w.grab().save(str(OUT / "strip_bottom.png"))
    finally:
        w.close()


def test_strip_side():
    root = TMP / "side"
    make_images(root, 4)
    w = _window(root)
    try:
        for side in ("left", "right", "bottom"):
            w.set_strip_side(side)
            _settle(10)
            sp = w.vsplit
            si = sp.indexOf(w.strip)
            assert si == (0 if side == "left" else 1)
            assert (sp.orientation() == Qt.Orientation.Vertical) == (side == "bottom")
            assert w.strip.side == side
            w.grab().save(str(OUT / f"strip_{side}.png"))
        # 高さ: 小さくも大きくもできる
        sp = w.vsplit
        total = sum(sp.sizes())
        sp.setSizes([total - 80, 80])
        _settle()
        assert sp.sizes()[1] <= 100
        sp.setSizes([130, total - 130])
        _settle()
        assert sp.sizes()[1] >= total - 200
        # 設定が残る
        w.set_strip_side("right")
        assert w.settings.value("strip_side") == "right"
    finally:
        w.close()


# ------------------------------------------------------------------ ③ グループ画面
def test_store_nesting():
    from imgviewer.groups import GroupStore
    st = GroupStore(TMP / "nest.json")
    for n in ("A", "B", "C", "D"):
        st.ensure(n)
    st.set_parent("C", "A")
    st.set_parent("D", "C")
    assert st.children(None) == ["A", "B"] and st.children("A") == ["C"]
    assert st.ancestors("D") == ["A", "C", "D"] and st.descendants("A") == ["C", "D"]
    assert st.ordered() == ["A", "C", "D", "B"]
    try:
        st.set_parent("A", "D")                    # 輪になる親子は作れない
        raise AssertionError("cycle allowed")
    except ValueError:
        pass
    st.rename_group("C", "C2")
    assert st.parent_of("D") == "C2"
    st.move_among_siblings("B", 0)
    assert st.children(None) == ["B", "A"]
    st.delete_group("C2")                          # 子は一つ上へ
    assert st.parent_of("D") == "A"
    assert GroupStore(TMP / "nest.json").parent_of("D") == "A"     # 保存される


def test_group_board():
    from PySide6.QtWidgets import QMessageBox
    root = TMP / "board"
    imgs = make_images(root, 6)
    w = _window(root)
    try:
        long_name = "とても長いグループの名前で見切れないかどうかを確かめるためのグループ"
        w.store.ensure(long_name)
        w.store.set(imgs[:2], long_name)
        w.store.ensure("子")
        w.store.set(imgs[2:4], "子")
        w.store.ensure("別")
        w.store.set(imgs[4:], "別")
        w.set_group_parent("子", long_name)
        w.tabbar.setCurrentIndex(1)
        _settle(15)
        b = w.board
        card, kid = b.cards[long_name], b.cards["子"]
        # 名前は 2 段目に全部(省略しない)、上の段は 表示方法・_・…・×
        assert card.name.text() == long_name and card.name.wordWrap()
        assert card.view_box.isVisibleTo(card) and card.b_min.isVisibleTo(card) and card.b_close.isVisibleTo(card)
        # 子グループは親カードの中
        assert kid.parentWidget() is card.kids and kid.stacked and card.kids.isVisibleTo(card)
        assert "+子 2" in card.count.text()
        # サムネイルの大きさ: 両端のボタン
        card.b_small.click()
        assert card.pane.size_slider.value() == 32
        card.b_large.click()
        assert card.pane.size_slider.value() == 800
        # 大きく表示するときは大きいサムネイルで描き直す・すき間は詰める
        pane = card.pane
        pane._update_ratio()
        assert abs(pane._ratio - 0.75) < 0.02, pane._ratio      # 横長の写真なら枠も横長
        assert pane.list.gridSize().width() == pane.list.iconSize().width() + 8
        assert pane.list.gridSize().height() - pane.list.iconSize().height() <= pane.list.fontMetrics().lineSpacing() + 14
        for _ in range(100):
            app.processEvents()
            if pane.items and all(pane.ctx.thumbs.big.get(k) for k in pane.items):
                break
            QTest.qWait(30)
        pane._recompose()
        it = next(iter(pane.items.values()))
        assert it.icon().availableSizes()[0].width() > 256
        # 幅いっぱい(1 列): つまみを動かすと解除
        card.b_fit.click()
        assert pane.fit_width and card.ctx.store.get_meta(card.group, "fit") is True
        assert pane.list.gridSize().width() <= pane.list.width()
        assert pane.thumb_size() > pane.list.width() - 60
        card._set_size(82)
        assert not pane.fit_width and not card.b_fit.isChecked()
        card.pane.size_slider.setValue(82)
        # 幅は広く・高さも変えられる
        card.set_width(1500)
        assert card.width() == 1500
        card.set_width(272)
        kid.set_height(150)
        assert kid.pane.height() == 150
        # 最小化(縦・子は見出しだけ)
        kid.set_collapsed(True)
        assert kid.head.isVisibleTo(kid) and not kid.body.isVisibleTo(kid)
        kid.set_collapsed(False)
        w.grab().save(str(OUT / "board_h.png"))
        # 縦に並べる
        b.set_vertical(True)
        _settle(10)
        assert b.row.direction() == b.row.Direction.TopToBottom and card.stacked
        assert w.store.extra.get("layout") == "v"
        w.grab().save(str(OUT / "board_v.png"))
        b.move_card("別", -1)
        assert w.store.children(None) == ["別", long_name]
        b.set_vertical(False)
        _settle()
        assert not card.stacked and kid.stacked
        # 親を閉じると子もいっしょに閉じ、戻すと親子も戻る
        w.close_group(long_name)
        _settle(5)
        assert "子" not in w.store.groups
        w.restore_groups()
        _settle(5)
        assert w.store.parent_of("子") == long_name
    finally:
        QMessageBox.information = QMessageBox.information
        w.close()


def test_create_folders_reorganize():
    from PySide6.QtWidgets import QMessageBox
    from imgviewer import mainwindow as mw
    root = TMP / "reorg"
    imgs = make_images(root, 4)
    w = _window(root)
    msgs = []
    orig_info, orig_warn = QMessageBox.information, QMessageBox.warning
    QMessageBox.information = staticmethod(lambda *a, **k: msgs.append(a[2] if len(a) > 2 else ""))
    QMessageBox.warning = staticmethod(lambda *a, **k: msgs.append(a[2] if len(a) > 2 else ""))
    orig_exec, orig_spec = mw.GroupFolderDialog.exec, mw.GroupFolderDialog.result_spec
    seen_base = []

    def fake_spec(self):
        base, spec, _move = orig_spec(self)
        seen_base.append(base)
        return base, spec, True                    # 移動する
    mw.GroupFolderDialog.exec = lambda self: mw.GroupFolderDialog.DialogCode.Accepted
    mw.GroupFolderDialog.result_spec = fake_spec
    try:
        st = w.store
        st.ensure("A")
        st.set(imgs[:2], "A")
        st.ensure("B")
        st.set(imgs[2:], "B")
        st.ensure("B1")
        st.set_parent("B1", "B")
        st.set(imgs[3:], "B1")
        w.create_folders()
        _settle(5)
        assert seen_base[-1] == root
        assert (root / "A" / "img0.png").exists() and (root / "B" / "img2.png").exists()
        assert (root / "B" / "B1" / "img3.png").exists()           # 子は親フォルダの中
        # 作ったフォルダの中を開いた状態で、グループを組み替えて作り直す
        w.strip.set_folder(root / "A")
        _settle(5)
        st.set([root / "A" / "img1.png"], "B")
        st.set([root / "B" / "img2.png"], "A")
        w.create_folders()
        _settle(5)
        assert seen_base[-1] == root, seen_base                    # フォルダの中にフォルダを作らない
        assert not (root / "A" / "A").exists() and not (root / "A" / "B").exists()
        assert (root / "B" / "img1.png").exists() and (root / "A" / "img2.png").exists()
        assert (root / "A" / "img0.png").exists() and (root / "B" / "B1" / "img3.png").exists()
        # グループ B1 を外して作り直すと、空になった B1 フォルダは片付く
        st.set([root / "B" / "B1" / "img3.png"], "B")
        w.create_folders()
        _settle(5)
        assert (root / "B" / "img3.png").exists() and not (root / "B" / "B1").exists()
    finally:
        mw.GroupFolderDialog.exec, mw.GroupFolderDialog.result_spec = orig_exec, orig_spec
        QMessageBox.information, QMessageBox.warning = orig_info, orig_warn
        w.close()


def test_pdf_group_order():
    from imgviewer.appsettings import app_settings
    from imgviewer.pdfdialog import PdfExportDialog
    root = TMP / "pdford"
    imgs = make_images(root, 3)
    d = PdfExportDialog(app_settings(), selection=[], selection_title="選択", folder=[], folder_title="f",
                        groups=[("A", "#e33", imgs[:1]), ("B", "#3e3", imgs[1:2]), ("C", "#33e", imgs[2:])])
    d.group_list.setCurrentRow(2)
    d._move_group(-1)
    d._move_group(-1)
    assert [s.title for s in d.sections()] == ["C", "A", "B"]
    d.close()


# ------------------------------------------------------------------ ④ 元に戻す
def test_undo_groups_and_rename():
    import time
    root = TMP / "undo"
    imgs = make_images(root, 4)
    w = _window(root)
    try:
        st = w.store
        undo = w.act("undo")
        assert not undo.isEnabled()
        st.ensure("G")
        st.set(imgs[:2], "G")                      # 作る + 入れる = 1 回分
        time.sleep(0.9)
        assert undo.isEnabled() and "グループ" in undo.text()
        st.set(imgs[:1], None)                     # 外す
        time.sleep(0.9)
        st.ensure("H")
        st.set(imgs[1:2], "H")                     # 別のグループへ移す
        time.sleep(0.9)
        st.rename_group("H", "H2")
        time.sleep(0.9)
        # 表示の設定(大きさ)は元に戻す対象にしない
        n = len(w.history)
        st.set_meta("G", size=120)
        assert len(w.history) == n
        w.undo_last()                              # 名前の変更を戻す
        assert "H" in st.groups and "H2" not in st.groups
        w.undo_last()                              # H を作って移したのを戻す
        assert "H" not in st.groups and st.group_of(imgs[1]) == "G"
        assert st.get_meta("G", "size") == 120     # 表示の設定は残る
        w.undo_last()                              # 外したのを戻す
        assert st.group_of(imgs[0]) == "G"
        w.undo_last()                              # 作ったのを戻す
        assert "G" not in st.groups
        assert not undo.isEnabled()
        # リネームとグループの変更が混ざっても、新しい順に戻る
        from imgviewer.rename import RenameOptions, apply_plans, build_plans
        st.ensure("K")
        st.set(imgs[2:3], "K")
        time.sleep(0.9)
        plans = build_plans([imgs[3]], RenameOptions(prefix="x_"), {})
        done = apply_plans(plans)
        w.undo_stack.append(done)
        w._push_history("rename")
        w._after_rename(done, True)
        assert (root / "x_img3.png").exists() and "リネーム" in undo.text()
        w.undo_last()
        assert imgs[3].exists() and not (root / "x_img3.png").exists()
        assert "グループ" in undo.text()
        w.undo_last()
        assert "K" not in st.groups
    finally:
        w.close()


def _gps_jpeg(path, lat, lon):
    import piexif

    def rational(v):
        d = int(v)
        m = int((v - d) * 60)
        s = round(((v - d) * 60 - m) * 60 * 100)
        return ((d, 1), (m, 1), (s, 100))
    exif = {"0th": {}, "Exif": {}, "GPS": {
        piexif.GPSIFD.GPSLatitudeRef: b"N" if lat >= 0 else b"S", piexif.GPSIFD.GPSLatitude: rational(abs(lat)),
        piexif.GPSIFD.GPSLongitudeRef: b"E" if lon >= 0 else b"W", piexif.GPSIFD.GPSLongitude: rational(abs(lon))}}
    Image.new("RGB", (60, 40), (90, 120, 200)).save(path, quality=90, exif=piexif.dump(exif))
    return Path(path)


def test_photo_map():
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    root = TMP / "map"
    root.mkdir()
    a = _gps_jpeg(root / "tokyo&1.jpg", 35.6812, 139.7671)
    b = _gps_jpeg(root / "osaka.jpg", 34.7025, 135.4959)
    c = make_images(root / "nogps", 1)[0]
    w = _window(root)
    opened, msgs = [], []
    orig = (QDesktopServices.openUrl, QFileDialog.getSaveFileName, QMessageBox.information)
    QDesktopServices.openUrl = staticmethod(lambda u: opened.append(u) or True)
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(root / "out.kml"), ""))
    QMessageBox.information = staticmethod(lambda *a, **k: msgs.append(a[2] if len(a) > 2 else ""))
    try:
        f = w.show_photo_map([a, b, c])
        assert f and f.exists() and opened
        html = f.read_text(encoding="utf-8")
        assert "osaka.jpg" in html and "35.6812" in html and "google.com/maps" in html
        out = w.export_kml([a, b, c])
        k = out.read_text(encoding="utf-8")
        assert k.count("<Placemark>") == 2 and "139.7671,35.6812" in k and "tokyo&amp;1.jpg" in k
        assert w.show_photo_map([c]) is None and msgs                       # 位置情報なし
    finally:
        QDesktopServices.openUrl, QFileDialog.getSaveFileName, QMessageBox.information = orig
        w.close()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
    app.clipboard().clear()
