"""編集前後を同位置に重ね、バーをスライドして比較するウィジェット。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class CompareWidget(QWidget):
    def __init__(self, accent: str = "#3b82f6"):
        super().__init__()
        self.before: QPixmap | None = None
        self.after: QPixmap | None = None
        self.ratio = 0.5
        self.vertical = False        # False: 左右に分割(縦のバー) / True: 上下に分割
        self.accent = QColor(accent)
        self.bg = QColor("#181a1d")
        self.setMinimumSize(280, 280)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self._drag = False

    def set_images(self, before: QPixmap | None, after: QPixmap | None):
        self.before, self.after = before, after
        self.update()

    def set_vertical(self, v: bool):
        self.vertical = v
        self.setCursor(Qt.CursorShape.SplitVCursor if v else Qt.CursorShape.SplitHCursor)
        self.update()

    def _fit(self, pm: QPixmap) -> QRectF:
        w, h = self.width(), self.height()
        s = min(w / pm.width(), h / pm.height())
        iw, ih = pm.width() * s, pm.height() * s
        return QRectF((w - iw) / 2, (h - ih) / 2, iw, ih)

    def _split_pos(self) -> float:
        return (self.height() if self.vertical else self.width()) * self.ratio

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self.bg)
        pos = self._split_pos()
        W, H = self.width(), self.height()
        # 編集前(左/上)と編集後(右/下)を同じ位置に描き、分割線でクリップ
        for pm, clip, label in ((self.before, QRectF(0, 0, pos, H) if not self.vertical else QRectF(0, 0, W, pos), "BEFORE"),
                                (self.after, QRectF(pos, 0, W - pos, H) if not self.vertical else QRectF(0, pos, W, H - pos), "AFTER")):
            if pm is None or pm.isNull():
                continue
            p.save()
            p.setClipRect(clip)
            p.drawPixmap(self._fit(pm), pm, QRectF(pm.rect()))
            p.restore()
            self._tag(p, label, clip, label == "AFTER")
        # バー
        p.setPen(QPen(self.accent, 2))
        if self.vertical:
            p.drawLine(QPointF(0, pos), QPointF(W, pos))
            c = QPointF(W / 2, pos)
        else:
            p.drawLine(QPointF(pos, 0), QPointF(pos, H))
            c = QPointF(pos, H / 2)
        p.setBrush(self.accent)
        p.setPen(QPen(QColor("white"), 2))
        p.drawEllipse(c, 13, 13)
        p.setPen(QPen(QColor("white"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.vertical:
            p.drawLine(QPointF(c.x() - 4, c.y() - 3), QPointF(c.x(), c.y() - 6))
            p.drawLine(QPointF(c.x(), c.y() - 6), QPointF(c.x() + 4, c.y() - 3))
            p.drawLine(QPointF(c.x() - 4, c.y() + 3), QPointF(c.x(), c.y() + 6))
            p.drawLine(QPointF(c.x(), c.y() + 6), QPointF(c.x() + 4, c.y() + 3))
        else:
            p.drawLine(QPointF(c.x() - 3, c.y() - 4), QPointF(c.x() - 6, c.y()))
            p.drawLine(QPointF(c.x() - 6, c.y()), QPointF(c.x() - 3, c.y() + 4))
            p.drawLine(QPointF(c.x() + 3, c.y() - 4), QPointF(c.x() + 6, c.y()))
            p.drawLine(QPointF(c.x() + 6, c.y()), QPointF(c.x() + 3, c.y() + 4))

    def _tag(self, p: QPainter, text: str, clip: QRectF, right: bool):
        f = QFont()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(text) + 14
        if clip.width() < w + 16 or clip.height() < 40:
            return
        x = clip.right() - w - 8 if right and not self.vertical else clip.left() + 8
        y = clip.top() + 8 if not (self.vertical and right) else clip.bottom() - 28
        r = QRectF(x, y, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(r, 9, 9)
        p.setPen(QColor("white"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _set_from(self, pt):
        if self.vertical:
            self.ratio = min(1.0, max(0.0, pt.y() / max(1, self.height())))
        else:
            self.ratio = min(1.0, max(0.0, pt.x() / max(1, self.width())))
        self.update()

    def mousePressEvent(self, e):
        self._drag = True
        self._set_from(e.position())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._set_from(e.position())

    def mouseReleaseEvent(self, e):
        self._drag = False

    def mouseDoubleClickEvent(self, e):
        self.ratio = 0.5
        self.update()
