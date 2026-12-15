"""スライドショー(全画面)。

一覧に今見えている画像(絞り込み・並び順どおり)を、選んでいる画像から順に切り替えて表示する。
キー: Space 一時停止/再開、← → 前後、↑ ↓ 間隔を変える、R 順番をシャッフル、Esc 終了。クリックで次へ。
"""
from __future__ import annotations

import random
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent, QPainter
from PySide6.QtWidgets import QWidget

from .qtutil import load_qimage

INTERVALS = (2, 3, 5, 8, 10, 15, 30)       # 秒
DEFAULT_INTERVAL = 5


def clamp_interval(sec) -> int:
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL
    return sec if sec in INTERVALS else DEFAULT_INTERVAL


class Slideshow(QWidget):
    def __init__(self, files: list[Path], start: int = 0, interval: int = DEFAULT_INTERVAL,
                 settings=None, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("スライドショー")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.order = list(files)
        self.files = list(files)
        self.index = max(0, min(start, len(files) - 1)) if files else 0
        self.interval = clamp_interval(interval)
        self.settings = settings
        self.paused = False
        self.shuffled = False
        self.image: QImage | None = None
        self.error = ""
        self.note = ""                       # 一時的に出す文字(一時停止・間隔など)
        self.setStyleSheet("background:black;")
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setMouseTracking(True)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next)
        self.note_timer = QTimer(self, singleShot=True, interval=1800)
        self.note_timer.timeout.connect(self._clear_note)
        self.cursor_timer = QTimer(self, singleShot=True, interval=1500)
        self.cursor_timer.timeout.connect(lambda: self.setCursor(Qt.CursorShape.BlankCursor))
        self._load()
        self._restart_timer()
        self._flash(f"スライドショー  {self.interval} 秒ごと    Space 一時停止  ←→ 前後  ↑↓ 間隔  R シャッフル  Esc 終了")

    # ---- 状態
    def current(self) -> Path | None:
        return self.files[self.index] if self.files else None

    def _load(self):
        p = self.current()
        self.error = ""
        self.image = None
        if p is not None:
            try:
                self.image = load_qimage(p, 4096)
            except Exception as e:  # noqa: BLE001 — 読めない画像は名前だけ出して次へ進める
                self.error = f"表示できません: {p.name}\n{e}"
        self.update()

    def _restart_timer(self):
        self.timer.stop()
        if not self.paused and len(self.files) > 1:
            self.timer.start(self.interval * 1000)

    def _flash(self, text: str):
        self.note = text
        self.note_timer.start()
        self.update()

    def _clear_note(self):
        self.note = ""
        self.update()

    # ---- 操作
    def next(self):
        if self.files:
            self.index = (self.index + 1) % len(self.files)
            self._load()
            self._restart_timer()

    def prev(self):
        if self.files:
            self.index = (self.index - 1) % len(self.files)
            self._load()
            self._restart_timer()

    def toggle_pause(self):
        self.paused = not self.paused
        self._restart_timer()
        self._flash("一時停止中(Space で再開)" if self.paused else f"再開  {self.interval} 秒ごと")

    def change_interval(self, step: int):
        i = INTERVALS.index(self.interval)
        self.interval = INTERVALS[max(0, min(len(INTERVALS) - 1, i + step))]
        if self.settings is not None:
            self.settings.setValue("slideshow_interval", self.interval)
        self._restart_timer()
        self._flash(f"{self.interval} 秒ごと")

    def toggle_shuffle(self):
        cur = self.current()
        self.shuffled = not self.shuffled
        if self.shuffled:
            rest = [p for p in self.order if p != cur]
            random.shuffle(rest)
            self.files = ([cur] if cur is not None else []) + rest
            self.index = 0
        else:
            self.files = list(self.order)
            self.index = self.files.index(cur) if cur in self.files else 0
        self._restart_timer()
        self._flash("シャッフル: オン" if self.shuffled else "シャッフル: オフ(元の順番)")

    def keyPressEvent(self, e: QKeyEvent):
        k = e.key()
        if k in (Qt.Key.Key_Escape, Qt.Key.Key_Q):
            self.close()
        elif k == Qt.Key.Key_Space:
            self.toggle_pause()
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.next()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_PageUp, Qt.Key.Key_Backspace):
            self.prev()
        elif k == Qt.Key.Key_Up:
            self.change_interval(+1)
        elif k == Qt.Key.Key_Down:
            self.change_interval(-1)
        elif k == Qt.Key.Key_R:
            self.toggle_shuffle()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.next()
        elif e.button() == Qt.MouseButton.RightButton:
            self.prev()

    def mouseMoveEvent(self, e):
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.cursor_timer.start()

    def wheelEvent(self, e):
        self.prev() if e.angleDelta().y() > 0 else self.next()

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)

    # ---- 描画
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("black"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        W, H = self.width(), self.height()
        if self.image is not None and not self.image.isNull():
            iw, ih = self.image.width(), self.image.height()
            s = min(W / iw, H / ih)
            w, h = iw * s, ih * s
            p.drawImage(QRectF((W - w) / 2, (H - h) / 2, w, h), self.image)
        f = QFont()
        f.setPixelSize(max(14, H // 45))
        p.setFont(f)
        if self.error or not self.files:
            p.setPen(QColor("#dddddd"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.error or "表示する画像がありません(Esc で終了)")
        # 下に「番号 / 枚数  名前」、一時停止中は常に出す
        cur = self.current()
        if cur is not None and (self.note or self.paused):
            self._caption(p, f"{self.index + 1} / {len(self.files)}    {cur.name}" + ("    (一時停止中)" if self.paused else ""),
                          bottom=True)
        if self.note:
            self._caption(p, self.note, bottom=False)
        p.end()

    def _caption(self, p: QPainter, text: str, bottom: bool):
        fm = p.fontMetrics()
        w = min(self.width() - 40, fm.horizontalAdvance(text) + 32)
        h = fm.height() + 16
        x = (self.width() - w) / 2
        y = self.height() - h - 24 if bottom else 24
        r = QRectF(x, y, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor("#f0f0f0"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, fm.elidedText(text, Qt.TextElideMode.ElideMiddle, int(w) - 24))
