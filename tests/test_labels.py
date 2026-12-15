"""色タグ・評価のテスト(offscreen。保存先は一時フォルダ。本物の labels.json / groups.json は触らない)。

python tests/test_labels.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())
os.environ["IMGVIEWER_INI"] = str(TMP / "t.ini")
os.environ["IMGVIEWER_DATA"] = str(TMP / "data")
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from imgviewer.labels import COLORS, LabelStore, stars_text  # noqa: E402


def make_images(folder: Path, n=5) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        p = folder / f"img{i}.png"
        Image.new("RGB", (40 + i, 30), (i * 40, 100, 200)).save(p)
        out.append(p)
    return out


def test_store():
    path = TMP / "labels_unit.json"
    s = LabelStore(path)
    a, b = TMP / "a.jpg", TMP / "b.jpg"
    s.set_rating([a, b], 3)
    s.set_color([a], "red")
    assert s.rating_of(a) == 3 and s.color_of(a) == "red" and s.color_of(b) is None
    s.toggle_color([a], "red")                         # 同じ色 → 外す
    assert s.color_of(a) is None
    s.toggle_color([a, b], "blue")
    assert s.color_of(a) == s.color_of(b) == "blue"
    s.set_rating([b], 0)
    assert s.rating_of(b) == 0 and s.color_of(b) == "blue"
    s.set_rating([a], 9)                               # 上限 5
    assert s.rating_of(a) == 5
    # 絞り込み
    assert s.matches(a, {"blue"}, 0) and not s.matches(a, {"red"}, 0)
    assert s.matches(a, set(), 4) and not s.matches(b, set(), 1)
    assert s.matches(b, set(), 0, unrated_only=True) and not s.matches(a, set(), 0, unrated_only=True)
    assert s.matches(TMP / "c.jpg", {"none"}, 0)
    # 名前の変更・削除・保存して読み直し
    c = TMP / "c.jpg"
    s.rename_file(b, c)
    assert s.color_of(c) == "blue" and s.color_of(b) is None
    s.save()
    s2 = LabelStore(path)
    assert s2.rating_of(a) == 5 and s2.color_of(c) == "blue"
    s2.forget([c])
    assert LabelStore(path).color_of(c) is None
    # 壊れた内容は無視する
    path.write_text(json.dumps({"x.jpg": {"c": "pink", "r": 99}, "y.jpg": "bad"}), encoding="utf-8")
    s3 = LabelStore(path)
    assert s3.data == {}
    assert stars_text(2) == "★★☆☆☆" and stars_text(0) == ""
    assert [k for k, _n, _c in COLORS] == ["red", "orange", "green", "blue", "purple"]


def _window(folder):
    from imgviewer.mainwindow import MainWindow
    w = MainWindow(folder)
    w.show()
    app.processEvents()
    return w


def _settle():
    for _ in range(5):
        app.processEvents()
        QTest.qWait(20)


def test_window_keys_menu_editor():
    imgs = make_images(TMP / "pics1")
    w = _window(imgs[0].parent)
    try:
        assert w.labels.path.parent == TMP / "data"          # 本物の保存先ではない
        strip = w.strip
        strip.select(imgs[:2])
        strip.list.setFocus()
        _settle()
        QTest.keyClick(strip.list, Qt.Key.Key_3)                 # 3 キー = ★3
        assert w.labels.rating_of(imgs[0]) == 3 and w.labels.rating_of(imgs[1]) == 3
        QTest.keyClick(strip.list, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)   # Alt+2 = オレンジ
        assert w.labels.color_of(imgs[0]) == "orange"
        QTest.keyClick(strip.list, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)   # もう一度で外す
        assert w.labels.color_of(imgs[0]) is None
        QTest.keyClick(strip.list, Qt.Key.Key_0)
        assert w.labels.rating_of(imgs[0]) == 0
        # 検索欄で数字を打っても評価は変わらない
        strip.search.setFocus()
        _settle()
        QTest.keyClick(strip.search, Qt.Key.Key_4)
        assert strip.search.text() == "4" and w.labels.rating_of(imgs[0]) == 0
        strip.search.clear()
        # 情報欄の星・色をクリック
        strip.select([imgs[2]])
        _settle()
        QTest.qWait(150)
        app.processEvents()
        ed = w.label_editor
        assert ed.isEnabled()
        star4 = ed._star_rect(3).center().toPoint()
        QTest.mouseClick(ed, Qt.MouseButton.LeftButton, pos=star4)
        assert w.labels.rating_of(imgs[2]) == 4
        QTest.qWait(150)
        app.processEvents()
        assert ed.rating == 4
        QTest.mouseClick(ed, Qt.MouseButton.LeftButton, pos=star4)   # 同じ星 → 外す
        assert w.labels.rating_of(imgs[2]) == 0
        green = ed._dot_rect(2).center().toPoint()
        QTest.mouseClick(ed, Qt.MouseButton.LeftButton, pos=green)
        assert w.labels.color_of(imgs[2]) == "green"
        # メニュー(右クリック用・ラベルメニュー)に項目がある
        from PySide6.QtWidgets import QMenu
        m = QMenu()
        w._fill_label_menu(m, submenus=True)
        titles = [a.text() for a in m.actions()]
        assert "評価" in titles and "色タグ" in titles
        # ショートカット一覧にも出る
        from imgviewer.shortcut_dialog import action_rows
        keys = {k for k, _o, _w in action_rows(w._actions)}
        assert {"3", "0", "Alt+1"} <= keys, keys
    finally:
        w.close()


def test_filter_sort_detail_rename():
    imgs = make_images(TMP / "pics2")
    w = _window(imgs[0].parent)
    try:
        lab = w.labels
        lab.set_rating([imgs[0]], 5)
        lab.set_rating([imgs[1]], 2)
        lab.set_color([imgs[1], imgs[2]], "blue")
        lab.set_color([imgs[3]], "red")
        _settle()
        strip = w.strip
        assert len(strip.shown) == 5
        strip.set_filter(colors={"blue"})
        assert set(strip.shown) == {imgs[1], imgs[2]} and strip.b_filter.isChecked()
        assert "/ 全 5" in strip.count_lbl.text()
        strip.set_filter(colors={"blue", "red"}, min_rating=2)
        assert strip.shown == [imgs[1]]
        strip.set_filter(colors={"none"}, min_rating=0)
        assert set(strip.shown) == {imgs[0], imgs[4]}
        strip.set_filter(colors=set(), unrated=True)
        assert set(strip.shown) == {imgs[2], imgs[3], imgs[4]}
        strip._fill_filter_menu()                              # メニューが作れる
        assert any(a.text() == "絞り込みを解除" and a.isEnabled() for a in strip.filter_menu.actions())
        strip.set_filter(colors=set(), min_rating=0, unrated=False)
        assert len(strip.shown) == 5 and not strip.b_filter.isChecked()
        # 評価順
        strip.sort_box.setCurrentIndex(strip.sort_box.findData("rating_r"))
        assert strip.shown[:2] == [imgs[0], imgs[1]]
        # 詳細表示の「評価」列
        strip.set_view_mode("detail")
        it = strip.tree_items[str(imgs[0])]
        assert it.text(5) == "★★★★★"
        assert not strip.tree_items[str(imgs[1])].icon(5).isNull()
        strip.set_view_mode("strip")
        # 一覧のサムネイルの説明
        assert "評価: ★★☆☆☆" in strip.items[str(imgs[1])].toolTip()
        # 名前を変えてもラベルが付いたまま
        new = imgs[1].with_name("renamed.png")
        imgs[1].rename(new)
        w._after_rename([(imgs[1], new)], True)
        assert lab.rating_of(new) == 2 and lab.color_of(new) == "blue"
        assert LabelStore(lab.path).color_of(new) == "blue"   # 保存もされている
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
