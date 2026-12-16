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


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
    app.clipboard().clear()
