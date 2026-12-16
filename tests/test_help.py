"""ヘルプマーク(丸に ?)がすべての画面に付き、説明が出ること。

offscreen。設定・保存先は一時フォルダ。Windows 連携のタブは、テスト用の登録場所を読むだけ(書かない)。
python tests/test_help.py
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
os.environ["IMGVIEWER_INSTANCE"] = "helptest"
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF  # noqa: E402
from PySide6.QtGui import QEnterEvent, QHelpEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabWidget, QToolTip  # noqa: E402

app = QApplication.instance() or QApplication([])

from imgviewer import helptexts  # noqa: E402
from imgviewer.helpmark import HelpMark, marks_in  # noqa: E402

ALL_TEXTS = {v for name in ("EDIT", "META", "OUT", "RENAME", "PDF", "SETTINGS", "SEARCH", "DUP", "CULL",
                            "COMPARE", "UPDATE") for v in getattr(helptexts, name).values()}
SEEN: set[str] = set()


def _images(n=3) -> list[Path]:
    d = TMP / "imgs"
    d.mkdir(exist_ok=True)
    out = []
    for i in range(n):
        p = d / f"p{i}.png"
        Image.new("RGB", (60, 40), (40 * i, 100, 200)).save(p)
        out.append(p)
    return out


def _check(widget, expected: int, where: str):
    marks = marks_in(widget)
    assert len(marks) == expected, (where, len(marks), expected)
    for m in marks:
        assert m.tip.strip() and m.tip in ALL_TEXTS, (where, m.tip)
        assert not m.icon().isNull(), where
        SEEN.add(m.tip)
    return marks


def _main():
    from imgviewer.mainwindow import MainWindow
    w = MainWindow()
    return w


def test_screens():
    from imgviewer.cull import CullDialog
    from imgviewer.dialogs import EditPanel, RenameDialog
    from imgviewer.dupdialog import DuplicateDialog
    from imgviewer.pdfdialog import PdfExportDialog
    from imgviewer.searchdialog import SearchDialog
    from imgviewer.settings_dialog import SettingsDialog
    from imgviewer.sidebyside import CompareDialog
    from imgviewer.update_dialog import UpdateDialog

    files = _images()
    w = _main()
    dialogs = []

    e = EditPanel()
    tabs = e.findChild(QTabWidget)
    for i, n in enumerate((10, 6, 6, 6)):            # 見た目・ゆがみ補正・メタデータ・出力
        _check(tabs.widget(i), n, f"編集 {tabs.tabText(i)}")
    dialogs.append(e)

    r = RenameDialog(files, {})
    _check(r, 10, "一括リネーム")
    dialogs.append(r)

    p = PdfExportDialog(w.settings, selection=files, selection_title="選択", folder=files, folder_title="f",
                        groups=[("A", "#e33", files)])
    pt = p.findChild(QTabWidget)
    for i, n in enumerate((3, 4, 3, 1, 4, 6, 4)):
        _check(pt.widget(i), n, f"PDF {pt.tabText(i)}")
    dialogs.append(p)

    SettingsDialog.SHELL_ROOT = r"Software\ImageViewerAppHelpTest\Classes"   # 読むだけ。無い場所
    try:
        s = SettingsDialog(w.prefs, w.registry(), w)
        st = s.findChild(QTabWidget)
        for i, n in enumerate((3, 4, 1, 2)):          # 外観・表示・ツールバー・Windows 連携
            _check(st.widget(i), n, f"設定 {st.tabText(i)}")
        dialogs.append(s)
    finally:
        SettingsDialog.SHELL_ROOT = None

    _check(SearchDialog(w, files[0].parent), 5, "検索")
    _check(DuplicateDialog(w, files[0].parent), 2, "似た画像")
    _check(CullDialog(w, files), 1, "ふるい分け")
    _check(CompareDialog(files[:2], w), 1, "比べる")
    _check(UpdateDialog(w, w.settings, auto_check=False), 2, "更新")

    unused = ALL_TEXTS - SEEN
    assert not unused, f"どこにも付いていない説明: {unused}"
    for d in dialogs:
        d.deleteLater()
    w.close()
    w.deleteLater()


def test_hover_and_disabled():
    """ホバーですぐ出る。無効になった枠の中のマークも、通常のツールチップで説明が出る。"""
    from imgviewer.pdfdialog import PdfExportDialog
    files = _images()
    w = _main()
    p = PdfExportDialog(w.settings, selection=files, selection_title="選択", folder=files, folder_title="f",
                        groups=[])
    p.show()
    pt = p.findChild(QTabWidget)
    pt.setCurrentIndex(5)                             # 画像・透かし
    p.compare_box.setChecked(False)                   # 比較の枠を無効に
    app.processEvents()
    m = next(x for x in marks_in(p.compare_box) if "編集前と編集後" in x.tip)
    assert not m.isEnabled()
    QToolTip.hideText()
    QTest.qWait(400)
    app.sendEvent(m, QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), m.mapToGlobal(QPoint(5, 5))))
    app.processEvents()
    assert QToolTip.isVisible() and "編集前と編集後" in QToolTip.text(), QToolTip.text()
    QToolTip.hideText()
    QTest.qWait(400)
    # 有効なマークはホバーですぐ出る
    m2 = next(x for x in marks_in(pt.widget(5)) if "解像度" not in x.tip and x.isEnabled())
    pos = QPointF(4, 4)
    app.sendEvent(m2, QEnterEvent(pos, pos, QPointF(m2.mapToGlobal(pos.toPoint()))))
    app.processEvents()
    assert QToolTip.isVisible(), m2.tip
    QToolTip.hideText()
    assert isinstance(m2, HelpMark)
    p.close()
    w.close()


def test_radio_groups_kept():
    """マークを付けても、丸いボタンは 1 つだけ選べるまま。"""
    from imgviewer.dialogs import EditPanel
    e = EditPanel()
    e.o_folder.setChecked(True)
    e.o_over.setChecked(True)
    assert (e.o_suffix.isChecked(), e.o_folder.isChecked(), e.o_over.isChecked()) == (False, False, True)
    e.d_set.setChecked(True)
    e.d_shift.setChecked(True)
    assert (e.d_none.isChecked(), e.d_set.isChecked(), e.d_shift.isChecked()) == (False, False, True)
    e.deleteLater()


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for f in tests:
        f()
        print("ok", f.__name__)
    QApplication.clipboard().clear()
    print(f"{len(tests)} tests passed")
