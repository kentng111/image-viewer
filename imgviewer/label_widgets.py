"""情報欄の上に置く、色タグ・評価をクリックで付ける小さな欄。

星(1〜5)をクリック → その評価(同じ星をもう一度で外す)。色の丸をクリック → その色(同じ色をもう一度で外す)。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .labels import COLORS, MAX_RATING

STAR = 20       # 星1つの大きさ
DOT = 16        # 色の丸の大きさ
GAP = 6


def _star_path(cx: float, cy: float, r: float) -> QPainterPath:
    import math
    path = QPainterPath()
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pt = QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    return path


class LabelEditor(QWidget):
    ratingClicked = Signal(int)          # 0 = 外す
    colorClicked = Signal(object)        # 色キー / None = 外す

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rating = 0
        self.color: str | None = None
        self.muted = QColor("#888888")
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(STAR + 8)
        self.setMinimumWidth(self._dots_x() + len(COLORS) * (DOT + GAP) + 4)
        self.setToolTip("星・色をクリックで付ける(同じものをもう一度クリックで外す)\n"
                        "キー: 1〜5 = 星、0 = 星を外す、Alt+1〜5 = 色、Alt+0 = 色を外す")
        self.setEnabled(False)

    def set_state(self, rating: int, color: str | None, enabled: bool = True):
        self.rating, self.color = rating, color
        self.setEnabled(enabled)
        self.update()

    def set_muted(self, color: str):
        self.muted = QColor(color)
        self.update()

    # ---- 配置
    def _star_rect(self, i: int) -> QRectF:
        return QRectF(i * (STAR + 2), 4, STAR, STAR)

    def _dots_x(self) -> int:
        return MAX_RATING * (STAR + 2) + 18

    def _dot_rect(self, i: int) -> QRectF:
        x = self._dots_x() + i * (DOT + GAP)
        return QRectF(x, 4 + (STAR - DOT) / 2, DOT, DOT)

    def hit(self, pos) -> tuple[str, object] | None:
        for i in range(MAX_RATING):
            if self._star_rect(i).adjusted(-1, -4, 1, 4).contains(pos):
                return ("rating", i + 1)
        for i, (key, _n, _c) in enumerate(COLORS):
            if self._dot_rect(i).adjusted(-3, -4, 3, 4).contains(pos):
                return ("color", key)
        return None

    # ---- 描画・操作
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        alpha = 255 if self.isEnabled() else 90
        for i in range(MAX_RATING):
            r = self._star_rect(i)
            path = _star_path(r.center().x(), r.center().y(), STAR / 2)
            if i < self.rating:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(245, 180, 0, alpha))
            else:
                c = QColor(self.muted)
                c.setAlpha(alpha)
                p.setPen(QPen(c, 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        for i, (key, _n, col) in enumerate(COLORS):
            r = self._dot_rect(i)
            c = QColor(col)
            c.setAlpha(alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawEllipse(r)
            if key == self.color:     # 付いている色は外側に輪
                ring = QColor(self.muted)
                ring.setAlpha(alpha)
                p.setPen(QPen(ring, 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(r.adjusted(-3, -3, 3, 3))
        p.end()

    def mouseMoveEvent(self, e):
        h = self.hit(e.position())
        if h and h[0] == "color":
            from .labels import COLOR_NAME
            self.setToolTip(f"色タグ: {COLOR_NAME[h[1]]}")
        elif h:
            self.setToolTip(f"評価: {'★' * h[1]}")
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        h = self.hit(e.position())
        if not h:
            return
        kind, val = h
        if kind == "rating":
            self.ratingClicked.emit(0 if val == self.rating else val)
        else:
            self.colorClicked.emit(None if val == self.color else val)
