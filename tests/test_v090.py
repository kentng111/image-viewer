"""v0.9.0: ゆがみ補正(細かい角度・縦横のあおり・レンズのゆがみ)。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["IMGVIEWER_INI"] = str(TMP / "t.ini")
os.environ["IMGVIEWER_DATA"] = str(TMP / "data")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from imgviewer import editpresets, geometry  # noqa: E402
from imgviewer.ops import EditParams, apply_edits  # noqa: E402


def _dark_cols(im: Image.Image, y: int) -> list[int]:
    g = im.convert("L")
    return [x for x in range(im.width) if g.getpixel((x, y)) < 100]


def _dark_rows(im: Image.Image, x: int) -> list[int]:
    g = im.convert("L")
    return [y for y in range(im.height) if g.getpixel((x, y)) < 100]


def _mean(v):
    return sum(v) / len(v)


def test_identity():
    im = Image.new("RGB", (120, 80), (10, 20, 30))
    assert EditParams().is_identity()
    assert apply_edits(im, EditParams()) is im
    out, a = geometry.correct(im, None)
    assert out is im and a is None


def test_angle_clockwise_and_crop():
    im = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(im).line([(0, 150), (399, 150)], fill="black", width=3)
    out = apply_edits(im, EditParams(angle=100))            # 10° 時計回り
    assert out.size == im.size
    left, right = _mean(_dark_rows(out, 60)), _mean(_dark_rows(out, 340))
    assert right > left + 20, (left, right)                 # 右が下がる
    # 角は切り落とされて黒くならない
    for c in ((0, 0), (399, 0), (0, 299), (399, 299)):
        assert out.getpixel(c) == (255, 255, 255), c
    # 角を切らないと黒い角が出る
    raw = apply_edits(im, EditParams(angle=100, auto_crop=False))
    assert raw.getpixel((0, 0)) == (0, 0, 0)
    # 反対向きは右が上がる
    out2 = apply_edits(im, EditParams(angle=-100))
    assert _mean(_dark_rows(out2, 340)) < _mean(_dark_rows(out2, 60))


def test_straighten_tilted_line():
    """5° 傾いた線を -5° で戻すと水平になる。"""
    im = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(im).line([(0, 150), (399, 150)], fill="black", width=3)
    tilted = apply_edits(im, EditParams(angle=50, auto_crop=False))
    back = apply_edits(tilted, EditParams(angle=-50, auto_crop=False))
    def line_y(x):   # 角を切らないので黒い空白が出る → 真ん中の帯だけ見る
        return _mean([y for y in _dark_rows(back, x) if 100 < y < 200])
    assert abs(line_y(120) - line_y(280)) < 1.5


def test_keystone_vertical():
    """上がすぼまった 2 本の縦線が、縦のあおり補正で平行に近づく。"""
    im = Image.new("RGB", (400, 400), "white")
    d = ImageDraw.Draw(im)
    d.line([(80, 399), (130, 0)], fill="black", width=3)
    d.line([(320, 399), (270, 0)], fill="black", width=3)

    def spread(img, y):
        xs = _dark_cols(img, y)
        mid = img.width / 2
        return _mean([x for x in xs if x > mid]) - _mean([x for x in xs if x < mid])

    before = spread(im, 60) / spread(im, 340)
    out = apply_edits(im, EditParams(keystone_v=40))
    after = spread(out, 60) / spread(out, 340)
    assert before < 0.85 and after > before + 0.08, (before, after)
    # 反対向きはさらにすぼまる
    worse = apply_edits(im, EditParams(keystone_v=-40))
    assert spread(worse, 60) / spread(worse, 340) < before


def test_keystone_horizontal_and_lens():
    im = Image.new("RGB", (300, 200), "white")
    d = ImageDraw.Draw(im)
    for x in range(0, 300, 30):
        d.line([(x, 0), (x, 199)], fill="black")
    for p in (EditParams(keystone_h=50), EditParams(lens=60), EditParams(lens=-60),
              EditParams(angle=-30, keystone_v=20, keystone_h=-20, lens=30)):
        out = apply_edits(im, p)
        assert out.size == im.size
        g = out.convert("L")
        for c in ((0, 0), (299, 0), (0, 199), (299, 199)):
            assert g.getpixel(c) > 0, (p, c)                   # 角に黒い空白が残らない
    # たる型の補正: 中心は動かず、縁の近くの線が外へ広がる(= 中心から遠い所を内側から取る)
    m = geometry.make_mapper((300, 200), lens=60)
    cx, cy = m(150, 100)
    assert abs(cx - 150) < 1e-6 and abs(cy - 100) < 1e-6
    sx, _ = m(290, 100)
    assert sx < 290


def test_alpha_kept():
    im = Image.new("RGBA", (100, 80), (0, 200, 0, 128))
    out = apply_edits(im, EditParams(angle=70))
    assert out.mode == "RGBA" and out.size == (100, 80)
    assert out.getpixel((50, 40))[3] == 128
    raw = apply_edits(im, EditParams(angle=70, auto_crop=False))
    assert raw.getpixel((0, 0))[3] == 0                         # 角は透明


def test_tiny_image():
    for size in ((1, 1), (3, 50), (50, 3)):
        out = apply_edits(Image.new("RGB", size, "red"), EditParams(angle=150, lens=50))
        assert out.size == size


def test_process_file_and_preset():
    from imgviewer.ops import MetaParams, OutputParams, process_file
    with tempfile.TemporaryDirectory() as t:
        src = Path(t) / "a.jpg"
        Image.new("RGB", (200, 150), (200, 80, 40)).save(src)
        r = process_file(src, EditParams(angle=25, keystone_v=10), MetaParams(),
                         OutputParams(mode="suffix", suffix="_fix"))
        assert r.ok, r
        assert Image.open(r.dest).size == (200, 150)
    d = editpresets.make(EditParams(angle=-15, keystone_h=20, auto_crop=False), None, None)
    text = editpresets.describe(d)
    assert "角度 -1.5°" in text and "横のあおり +20" in text and "角を切らない" in text, text
    e, _, _ = editpresets.to_params(d)
    assert e.angle == -15 and e.keystone_h == 20 and e.auto_crop is False
    # 古い設定(新しい項目がない)も読める
    e2, _, _ = editpresets.to_params({"edit": {"brightness": 10}})
    assert e2.angle == 0 and e2.auto_crop is True


def test_edit_panel():
    from PySide6.QtWidgets import QApplication, QTabWidget
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from imgviewer.dialogs import EditPanel, _with_grid
    src = TMP / "p.png"
    Image.new("RGB", (300, 200), "white").save(src)
    w = EditPanel()
    w.set_files([src])
    tabs = w.findChild(QTabWidget)
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["見た目", "ゆがみ補正", "メタデータ", "出力"]
    w.sl["angle"].setValue(-23)
    assert w.sl["angle"].lbl.text() == "-2.3°"
    w.sl["keystone_v"].setValue(30)
    w.g_crop.setChecked(False)
    e = w.edit_params()
    assert (e.angle, e.keystone_v, e.keystone_h, e.lens, e.auto_crop) == (-23, 30, 0, 0, False)
    w._render_after()
    assert w.lbl_after.pixmap() is not None if hasattr(w.lbl_after, "pixmap") else True
    # プリセットへ保存 → 読み戻し
    d = editpresets.make(w.edit_params(), None, None)
    w._reset_all()
    assert w.edit_params() == EditParams()
    e2, _, _ = editpresets.to_params(d)
    w._set_params(e2)
    assert w.edit_params().angle == -23 and w.g_crop.isChecked() is False
    w._reset_geometry()
    assert w.edit_params().angle == 0 and w.g_crop.isChecked()
    # グリッドは複製に描き、元は変えない
    from PySide6.QtGui import QPixmap, QColor
    pm = QPixmap(80, 60)
    pm.fill(QColor("red"))
    g = _with_grid(pm)
    assert pm.toImage().pixelColor(10, 30) == QColor("red")
    assert g.toImage().pixelColor(10, 30) != QColor("red")    # x=10 に縦線
    w.deleteLater()


def test_help_marks():
    """見た目・ゆがみ補正タブの各項目に「丸に ?」のマーク。ホバーですぐ説明が出る。"""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEnterEvent
    from PySide6.QtWidgets import QApplication, QTabWidget, QToolTip
    app = QApplication.instance() or QApplication([])
    from imgviewer.dialogs import HELP, EditPanel
    from imgviewer.helpmark import HelpMark, marks_in
    w = EditPanel()
    w.resize(1200, 700)
    w.show()
    tabs = w.findChild(QTabWidget)
    adjust, geo = tabs.widget(0), tabs.widget(1)
    assert len(marks_in(adjust)) == 10, len(marks_in(adjust))    # プリセット・スライダー6・フィルタ・向き・サイズ
    assert len(marks_in(geo)) == 6, len(marks_in(geo))           # 角度・あおり2・レンズ・角を切る・グリッド
    for m in marks_in(adjust) + marks_in(geo):
        assert m.tip and m.tip in HELP.values(), m.tip
        assert not m.icon().isNull()
    tabs.setCurrentIndex(1)
    app.processEvents()
    m = marks_in(geo)[0]
    assert "時計回り" in m.tip
    p = QPointF(5, 5)
    app.sendEvent(m, QEnterEvent(p, p, QPointF(m.mapToGlobal(p.toPoint()))))
    app.processEvents()
    assert QToolTip.isVisible() and "時計回り" in QToolTip.text(), QToolTip.text()
    app.sendEvent(m, QEvent(QEvent.Type.Leave))
    from PySide6.QtTest import QTest
    QTest.qWait(600)                       # Qt は少し待ってから消す
    assert not QToolTip.isVisible()
    m.click()                                                     # クリックでも出る
    app.processEvents()
    assert QToolTip.isVisible()
    QToolTip.hideText()
    # 説明の HTML は特殊文字を壊さない
    from imgviewer.helpmark import _rich
    assert "&lt;b&gt;" in _rich("<b>") and "<br>" in _rich("1\n2")
    assert isinstance(m, HelpMark)
    w.close()
    w.deleteLater()


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for f in tests:
        f()
        print("ok", f.__name__)
    print("all ok")
