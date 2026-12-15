"""撮影場所(GPS)と色の分布(ヒストグラム)。画面なしの計算部分と、情報欄に置く小さな部品。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


# ---------------------------------------------------------------- 撮影場所
def _deg(v) -> float:
    d, m, s = (float(x) for x in v)
    return d + m / 60 + s / 3600


def gps_of(path: Path) -> tuple[float, float] | None:
    """(緯度, 経度)。位置情報が無ければ None。"""
    try:
        with Image.open(path) as im:
            g = im.getexif().get_ifd(0x8825)
    except Exception:  # noqa: BLE001
        return None
    try:
        if 2 not in g or 4 not in g:
            return None
        lat, lon = _deg(g[2]), _deg(g[4])
        if str(g.get(1, "N")).upper().startswith("S"):
            lat = -lat
        if str(g.get(3, "E")).upper().startswith("W"):
            lon = -lon
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return None
        return round(lat, 6), round(lon, 6)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def map_url(lat: float, lon: float, zoom: int = 16) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map={zoom}/{lat}/{lon}"


def format_latlon(lat: float, lon: float) -> str:
    return f"{abs(lat):.5f}°{'N' if lat >= 0 else 'S'}, {abs(lon):.5f}°{'E' if lon >= 0 else 'W'}"


# ---------------------------------------------------------------- 色の分布
def histogram(path: Path, size: int = 400) -> dict[str, list[int]] | None:
    """赤・緑・青・明るさ それぞれ 256 段階の数。読めなければ None。"""
    try:
        with Image.open(path) as im:
            if im.format == "JPEG":
                im.draft("RGB", (size, size))
            im = im.convert("RGB")
            im.thumbnail((size, size))
            h = im.histogram()
            lum = im.convert("L").histogram()
    except Exception:  # noqa: BLE001
        return None
    return {"r": h[0:256], "g": h[256:512], "b": h[512:768], "l": lum}


class HistogramWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.data: dict[str, list[int]] | None = None
        self.setFixedHeight(84)
        self.setToolTip("色の分布(左ほど暗く、右ほど明るい)。灰色は明るさ、赤・緑・青は各色")

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(128, 128, 128, 90), 1))
        p.setBrush(QColor(0, 0, 0, 25))
        p.drawRoundedRect(r, 4, 4)
        if not self.data:
            p.setPen(QColor(128, 128, 128))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "—")
            p.end()
            return
        # いちばん多い所(端の真っ黒・真っ白を除く)で高さをそろえる
        peak = max(max(v[1:255]) for v in self.data.values()) or 1
        for key, col in (("l", QColor(140, 140, 140, 110)), ("r", QColor(230, 60, 60, 90)),
                         ("g", QColor(60, 180, 75, 90)), ("b", QColor(60, 110, 230, 90))):
            vals = self.data[key]
            path = QPainterPath(QPointF(r.left(), r.bottom()))
            for i, v in enumerate(vals):
                x = r.left() + r.width() * i / 255
                y = r.bottom() - r.height() * min(1.0, v / peak)
                path.lineTo(QPointF(x, y))
            path.lineTo(QPointF(r.right(), r.bottom()))
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPath(path)
        p.end()
