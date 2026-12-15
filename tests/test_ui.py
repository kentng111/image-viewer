"""見た目まわりの確認(offscreen): ボタンのアイコン、説明のショートカット表示、ショートカット一覧、更新画面。

python tests/test_ui.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["IMGVIEWER_INI"] = os.path.join(tempfile.mkdtemp(), "t.ini")
os.environ["IMGVIEWER_DATA"] = tempfile.mkdtemp()      # グループ・ラベルの保存先も本物と分ける
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QPushButton, QToolButton  # noqa: E402

app = QApplication.instance() or QApplication([])

from imgviewer.mainwindow import MainWindow  # noqa: E402
from imgviewer.shortcut_dialog import ShortcutDialog  # noqa: E402
from imgviewer.update_dialog import UpdateDialog  # noqa: E402

SYMBOLS = set("▾◀▶←→↑↓＋✕⋯🗀")


def buttons(w):
    return w.findChildren(QPushButton) + w.findChildren(QToolButton)


def test_no_symbol_labels(w):
    for b in buttons(w):
        t = b.text().strip()        # 文中の矢印(「グループ→フォルダ」など)は対象外。先頭・末尾の記号だけ見る
        assert not (t and (t[0] in SYMBOLS or t[-1] in SYMBOLS)), f"記号のボタンが残っている: {t!r}"


def test_icons(w):
    names = ("新規グループ", "自動でグループ分け", "グループを並べ替え", "すべて最小化", "全体表示", "等倍")
    found = {b.text(): b for b in buttons(w) if b.text() in names}
    for n in names:
        assert n in found, n
        assert not found[n].icon().isNull(), f"アイコンがない: {n}"


def test_tooltips(w):
    assert w.act("group_new").toolTip().endswith("(Ctrl+G)"), w.act("group_new").toolTip()
    assert w.act("export_pdf").toolTip().endswith("(Ctrl+P)")
    assert "(" not in w.act("move").toolTip()           # キーのないものは付けない


def test_shortcut_dialog(w):
    d = ShortcutDialog(w, w._actions)
    keys = [d.table.item(r, 0).text() for r in range(d.table.rowCount())]
    assert "Ctrl+G" in keys and "F1" in keys and "F" in keys
    total = d.visible_count()
    d.filter.setText("グループ")
    assert 0 < d.visible_count() < total
    d.filter.setText("ctrl+p")
    assert d.visible_count() == 1
    d.filter.setText("")
    assert d.visible_count() == total


def test_pdf_dialog_icons(w):
    from imgviewer.pdfdialog import PdfExportDialog
    d = PdfExportDialog(w.settings, selection=[], selection_title="", folder=[], folder_title="", groups=[])
    test_no_symbol_labels(d)
    assert not d.b_prev.icon().isNull() and not d.b_next.icon().isNull()


def test_update_dialog(w):
    d = UpdateDialog(w, w.settings, auto_check=False)
    assert d.repo.text() == "kentng111/image-viewer"


if __name__ == "__main__":
    w = MainWindow()
    w.show()
    app.processEvents()
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(w)
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
