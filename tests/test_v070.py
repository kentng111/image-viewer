"""v0.7.0: 外へのドラッグ・地図・色の分布・XMP・フォルダをまたいだ検索・動画と GIF アニメ。

offscreen。保存先・設定は一時フォルダ。メッセージ・ブラウザは差し替えて画面に出さない。
python tests/test_v070.py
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import piexif  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDesktopServices, QDragEnterEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from avi_writer import write_mjpeg_avi  # noqa: E402

app = QApplication.instance() or QApplication([])
ASKED: list[str] = []
QMessageBox.question = staticmethod(lambda *a, **k: (ASKED.append(a[2] if len(a) > 2 else ""),
                                                     QMessageBox.StandardButton.Yes)[1])
QMessageBox.information = staticmethod(lambda *a, **k: ASKED.append(a[2] if len(a) > 2 else ""))
QMessageBox.warning = staticmethod(lambda *a, **k: ASKED.append("warn: " + (a[2] if len(a) > 2 else "")))
OPENED: list[str] = []
QDesktopServices.openUrl = staticmethod(lambda url: (OPENED.append(url.toString()), True)[1])   # ブラウザを開かない


def settle(ms=80):
    for _ in range(4):
        app.processEvents()
        QTest.qWait(ms // 4)


def wait_until(cond, ms=6000):
    for _ in range(ms // 50):
        if cond():
            return True
        app.processEvents()
        QTest.qWait(50)
    return cond()


def window(folder):
    from imgviewer.mainwindow import MainWindow
    w = MainWindow(folder)
    w.show()
    settle()
    return w


def rational(v):
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60 * 100)
    return ((d, 1), (m, 1), (s, 100))


def jpeg(path, color=(120, 120, 120), gps=None, size=(200, 150)):
    exif = {"0th": {}, "Exif": {}, "GPS": {}}
    if gps:
        lat, lon = gps
        exif["GPS"] = {piexif.GPSIFD.GPSLatitudeRef: b"N" if lat >= 0 else b"S",
                       piexif.GPSIFD.GPSLatitude: rational(abs(lat)),
                       piexif.GPSIFD.GPSLongitudeRef: b"E" if lon >= 0 else b"W",
                       piexif.GPSIFD.GPSLongitude: rational(abs(lon))}
    Image.new("RGB", size, color).save(path, quality=90, exif=piexif.dump(exif))
    return Path(path)


# ---------------------------------------------------------------- 外へのドラッグ
def test_drag_out_mime():
    f = TMP / "drag"
    f.mkdir()
    a, b = jpeg(f / "a.jpg"), jpeg(f / "b.jpg")
    w = window(f)
    try:
        captured = {}
        from PySide6.QtGui import QDrag
        orig = QDrag.exec
        QDrag.exec = lambda self, *a_, **k: (captured.setdefault("mime", self.mimeData()), Qt.DropAction.IgnoreAction)[1]
        try:
            w.strip.select([a, b])
            w.strip.list._begin_drag()
        finally:
            QDrag.exec = orig
        md = captured["mime"]
        from imgviewer.panes import PATHS_MIME, mime_paths
        assert md.hasFormat(PATHS_MIME) and mime_paths(md) == [a, b]
        assert sorted(Path(u.toLocalFile()) for u in md.urls()) == [a, b]       # エクスプローラー等へ渡せる
        # アプリ内から掴んだものは、メイン画面で「開く」にしない
        ev = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
        ev.setAccepted(False)
        w.dragEnterEvent(ev)
        assert not ev.isAccepted()
        outside = QMimeData()
        outside.setUrls([QUrl.fromLocalFile(str(f))])
        ev2 = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, outside, Qt.MouseButton.LeftButton,
                              Qt.KeyboardModifier.NoModifier)
        ev2.setAccepted(False)
        w.dragEnterEvent(ev2)
        assert ev2.isAccepted()                                                  # 外からのフォルダは今まで通り
    finally:
        w.close()


# ---------------------------------------------------------------- 地図・色の分布
def test_map_and_histogram():
    from imgviewer import photoextras
    f = TMP / "gps"
    f.mkdir()
    a = jpeg(f / "tokyo.jpg", (250, 20, 20), gps=(35.681236, 139.767125))
    b = jpeg(f / "south.jpg", gps=(-33.8568, -151.2153))
    c = jpeg(f / "none.jpg", (10, 10, 10))
    lat, lon = photoextras.gps_of(a)
    assert abs(lat - 35.681236) < 1e-3 and abs(lon - 139.767125) < 1e-3
    lat2, lon2 = photoextras.gps_of(b)
    assert lat2 < 0 and lon2 < 0
    assert photoextras.gps_of(c) is None
    assert "openstreetmap.org" in photoextras.map_url(lat, lon) and "35.68" in photoextras.map_url(lat, lon)
    h = photoextras.histogram(a)
    assert max(range(256), key=lambda i: h["r"][i]) > 240 and max(range(256), key=lambda i: h["g"][i]) < 30
    w = window(f)
    try:
        w.strip.select([a])
        settle(200)
        QTest.qWait(150)
        settle()
        assert w.b_map.isVisible()
        rows = {w.meta.item(r, 0).text(): w.meta.item(r, 1).text() for r in range(w.meta.rowCount())}
        assert rows.get("撮影場所", "").startswith("35.68")
        assert w.hist.data is not None
        url = w.open_map()
        assert url and OPENED and OPENED[-1].startswith("https://www.openstreetmap.org/?mlat=35.68")
        w.strip.select([c])
        QTest.qWait(150)
        settle()
        assert not w.b_map.isVisible()
        assert w.open_map() is None
        w.b_hist.setChecked(False)
        assert not w.hist.isVisible() and w.settings.value("show_histogram") in (False, "false")
        w.hist.grab()
    finally:
        w.close()


# ---------------------------------------------------------------- XMP
def test_xmp_export_import():
    import hashlib
    from imgviewer import xmp
    f = TMP / "xmp"
    f.mkdir()
    a = jpeg(f / "a.jpg", (200, 50, 50))
    b = f / "b.png"
    Image.new("RGB", (30, 30), (1, 2, 3)).save(b)
    c = jpeg(f / "c.jpg")                    # ラベルなし → 書き出さない

    def pixels(p):
        with Image.open(p) as im:
            return hashlib.md5(im.tobytes()).hexdigest()
    px, mt = pixels(a), a.stat().st_mtime_ns
    c_bytes = c.read_bytes()
    w = window(f)
    try:
        w.labels.set_rating([a], 4)
        w.labels.set_color([a], "orange")
        w.labels.set_rating([b], 2)
        w.labels.set_color([b], "purple")
        ASKED.clear()
        res = w.export_xmp([a, b, c])
        assert res == {"embedded": 1, "sidecar": 1, "failed": 0}, res
        assert any("Yellow" in q for q in ASKED)                    # オレンジの注意が出る
        assert pixels(a) == px and a.stat().st_mtime_ns == mt and c.read_bytes() == c_bytes
        assert xmp.read(a) == (4, "orange") and xmp.read(b) == (2, "purple") and (f / "b.xmp").exists()
        # アプリの記録を消してから読み込み直す
        w.labels.set_rating([a, b], 0)
        w.labels.set_color([a, b], None)
        n = w.import_xmp([a, b, c])
        assert n == 2 and w.labels.rating_of(a) == 4 and w.labels.color_of(b) == "purple"
        assert w.labels.rating_of(c) == 0
        # 何も付いていなければ書き出さない
        ASKED.clear()
        assert w.export_xmp([c]) is None and ASKED
    finally:
        w.close()


# ---------------------------------------------------------------- フォルダをまたいだ検索
def test_search():
    from imgviewer.searchdialog import Criteria, candidates
    root = TMP / "search"
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "_backup").mkdir()
    p1 = jpeg(root / "cat_1.jpg")
    p2 = jpeg(root / "sub" / "cat_2.jpg")
    p3 = jpeg(root / "sub" / "deep" / "dog.jpg")
    jpeg(root / "_backup" / "cat_old.jpg")
    other = TMP / "elsewhere"
    other.mkdir()
    p4 = jpeg(other / "cat_far.jpg")
    w = window(root)
    try:
        w.labels.set_rating([p2, p3], 4)
        w.labels.set_color([p4], "red")
        assert candidates("folder", root, None, None) == [p1]
        tree = candidates("tree", root, None, None)
        assert set(tree) == {p1, p2, p3}                           # _backup は見ない
        mine = lambda ps: {p for p in ps if root in p.parents or p.parent == other}  # noqa: E731 (ほかのテストの画像を除く)
        assert mine(candidates("labeled", root, w.labels, w.store)) == {p2, p3, p4}
        assert Criteria("CAT").match(p2, w.labels, w.store) and not Criteria("cat").match(p3, w.labels, w.store)
        assert Criteria(min_rating=4).match(p3, w.labels, w.store)
        assert Criteria(colors={"red"}).match(p4, w.labels, w.store)
        assert not Criteria(group="*").match(p1, w.labels, w.store)

        w.open_search()
        dlg = w.search_dialog
        dlg.scope.setCurrentIndex(dlg.scope.findData("tree"))
        dlg.text.setText("cat")
        dlg.start()
        assert dlg.wait_done()
        assert set(dlg.results) == {p1, p2}
        dlg.scope.setCurrentIndex(dlg.scope.findData("labeled"))
        dlg.text.setText("")
        dlg.rating.setCurrentIndex(dlg.rating.findData(0))
        dlg.color_boxes["red"].setChecked(True)
        dlg.start()
        assert dlg.wait_done() and mine(dlg.results) == {p4}
        dlg.color_boxes["red"].setChecked(False)
        dlg.start()
        assert dlg.wait_done() and mine(dlg.results) == {p2, p3, p4}
        dlg.results = [p for p in dlg.results if p in mine(dlg.results)]
        name = dlg.make_group("見つけた")
        settle()
        assert name == "見つけた" and set(w.store.members("見つけた")) == {p2, p3, p4}   # フォルダをまたいで1つに
        dlg.list.item(0).setSelected(True)
        dlg.show_in_folder(dlg.selected())
        settle()
        assert w.strip.folder == dlg.selected()[0].parent
        dlg.close()
    finally:
        w.close()


# ---------------------------------------------------------------- 動画・GIF アニメ
def test_video_and_gif():
    f = TMP / "media"
    f.mkdir()
    frames = [Image.new("RGB", (160, 120), (200, 30 + i * 20, 40)) for i in range(10)]
    vid = write_mjpeg_avi(f / "clip.avi", frames)
    gif_frames = [Image.new("RGB", (40, 40), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    gif = f / "anim.gif"
    gif_frames[0].save(gif, save_all=True, append_images=gif_frames[1:], duration=80, loop=0)
    still = f / "still.gif"
    gif_frames[0].save(still)
    png = jpeg(f / "photo.jpg")
    w = window(f)
    try:
        assert set(w.strip.paths) == {vid, gif, still, png}
        # サムネイル: 仮の絵 → 本物のコマ(赤っぽい)に差し替わる
        assert wait_until(lambda: (e := w.thumbs.cache.get(str(vid))) is not None
                          and e[1].pixelColor(e[1].width() // 4, e[1].height() // 2).red() > 150, 10000)
        # プレビューで再生
        w.strip.select([vid])
        assert wait_until(lambda: getattr(w, "video_panel", None) is not None
                          and w.view_stack.currentWidget() is w.video_panel
                          and w.video_panel.player.duration() > 0, 8000)
        rows = {w.meta.item(r, 0).text(): w.meta.item(r, 1).text() for r in range(w.meta.rowCount())}
        assert rows.get("種類", "").startswith("動画")
        vp = w.video_panel
        assert wait_until(lambda: not vp._priming, 5000)               # 最初のコマを出して止まる
        assert vp.player.playbackState() == vp.QMediaPlayer.PlaybackState.PausedState
        vp.toggle()
        assert wait_until(lambda: vp.player.position() > 0, 5000)
        assert not vp.audio.isMuted()
        # GIF アニメ
        w.strip.select([gif])
        assert wait_until(lambda: w._movie is not None, 3000)
        from PySide6.QtGui import QMovie
        assert w._movie.state() == QMovie.MovieState.Running
        assert w.video_panel.player.playbackState() != w.video_panel.QMediaPlayer.PlaybackState.PlayingState
        w.strip.select([still])                                   # 1コマの GIF は普通の画像
        QTest.qWait(150)
        settle()
        assert w._movie is None
        # 画像だけを使う機能では動画を外す
        w.strip.select([png, vid])
        w.start_slideshow()
        assert vid not in w.slideshow.files
        w.slideshow.close()
        w.start_cull()
        assert vid not in w.cull_dialog.files
        w.cull_dialog.close()
        settle()
        w.tabbar.setCurrentIndex(2)
        settle(150)
        assert vid not in w.edit.files
        # 設定で動画を一覧から外せる
        w.act_videos.setChecked(False)
        settle()
        assert vid not in w.strip.paths
        w.act_videos.setChecked(True)
        settle()
        assert vid in w.strip.paths
    finally:
        w.close()


def test_menus():
    f = TMP / "menus"
    f.mkdir()
    jpeg(f / "a.jpg")
    w = window(f)
    try:
        assert w.act("search").shortcut().toString() == "Ctrl+F"
        texts = [a.text() for a in w.menuBar().actions()]
        lab = next(a.menu() for a in w.menuBar().actions() if a.text().startswith("ラベル"))
        names = [a.text() for a in lab.actions()]
        assert any("XMP" in n and "書き出す" in n for n in names) and any("読み込む" in n for n in names)
        assert texts
    finally:
        w.close()


def test_simple_preview():
    f = TMP / "simple"
    f.mkdir()
    a = jpeg(f / "a.jpg")
    w = window(f)
    try:
        w.strip.select([a])
        settle()
        assert w.prev_right.isVisible() and w.prev_bar.isVisible() and not w.b_unsimple.isVisible()
        w.act("simple_preview").trigger()                       # I キー
        settle()
        assert not w.prev_right.isVisible() and not w.prev_bar.isVisible() and not w.mode_title.isVisible()
        assert w.b_unsimple.isVisible() and w.view.isVisible()
        assert w.settings.value("simple_preview") == "true"
        assert w.b_unsimple.x() + w.b_unsimple.width() <= w.prev_left.width()
        w.tabbar.setCurrentIndex(1)                             # ほかのタブでは見出しを出す
        settle()
        assert w.mode_title.isVisible()
        w.tabbar.setCurrentIndex(0)
        settle()
        assert not w.mode_title.isVisible()
        w.grab()
    finally:
        w.close()
    w2 = window(f)                                              # 次に開いたときも画像だけ
    try:
        assert not w2.prev_right.isVisible() and w2.b_unsimple.isVisible()
        w2.b_unsimple.click()
        settle()
        assert w2.prev_right.isVisible() and w2.prev_bar.isVisible() and w2.mode_title.isVisible()
        assert w2.settings.value("simple_preview") == "false"
    finally:
        w2.close()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
