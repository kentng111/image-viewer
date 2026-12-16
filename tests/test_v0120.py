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
        assert card.pane.size_slider.value() == 400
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


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
    app.clipboard().clear()
