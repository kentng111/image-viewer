"""動画: サムネイル(最初のほうの1コマ)と、プレビューでの再生。

Qt の QtMultimedia(中身は FFmpeg)を使う。動画を選ぶまで読み込まないので、起動は遅くならない。
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QToolButton, QVBoxLayout, QWidget

from .icons import themed


def placeholder(size: int, ext: str = "") -> QImage:
    """フレームを取り出せる前・取り出せないときの絵(フィルムと再生マーク)。"""
    img = QImage(size, int(size * 0.75), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#2b2f36"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    w, h = img.width(), img.height()
    p.setBrush(QColor("#1d2025"))
    p.setPen(Qt.PenStyle.NoPen)
    for y in (0, h - h // 9):
        p.drawRect(0, y, w, h // 9)
    p.setBrush(QColor("#4a505a"))
    hole = max(4, w // 26)
    for x in range(hole, w, hole * 3):
        for y in (h // 36, h - h // 9 + h // 36):
            p.drawRoundedRect(QRectF(x, y, hole * 1.4, h // 18), 2, 2)
    draw_play_badge(p, w, h)
    if ext:
        f = QFont()
        f.setPixelSize(max(12, h // 10))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#c9ced6"))
        p.drawText(QRectF(0, h * 0.68, w, h * 0.18), Qt.AlignmentFlag.AlignCenter, ext.upper().lstrip("."))
    p.end()
    return img


def draw_play_badge(p: QPainter, w: int, h: int):
    r = min(w, h) * 0.16
    c = QPointF(w / 2, h / 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 140))
    p.drawEllipse(c, r, r)
    tri = QPainterPath(QPointF(c.x() - r * 0.35, c.y() - r * 0.5))
    tri.lineTo(QPointF(c.x() + r * 0.55, c.y()))
    tri.lineTo(QPointF(c.x() - r * 0.35, c.y() + r * 0.5))
    tri.closeSubpath()
    p.setBrush(QColor("white"))
    p.drawPath(tri)


def with_badge(img: QImage, size: int) -> QImage:
    out = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out = out.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_play_badge(p, out.width(), out.height())
    p.end()
    return out


class FrameGrabber(QObject):
    """動画から1コマ取り出す(1本ずつ順番に。メインスレッドで動く)。"""
    grabbed = Signal(str, object, QImage)       # path, 識別子, 画像(null なら失敗)
    TIMEOUT_MS = 6000

    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self.size = size
        self.queue: deque = deque()
        self.queued: set[str] = set()
        self.cur = None
        self.player = None
        self.sink = None
        self.timer = QTimer(self, singleShot=True, interval=self.TIMEOUT_MS)
        self.timer.timeout.connect(lambda: self._finish(QImage()))

    def request(self, path: Path, ident):
        k = str(path)
        if k in self.queued:
            return
        self.queued.add(k)
        self.queue.append((k, ident))
        if self.cur is None:
            QTimer.singleShot(0, self._next)

    def _ensure_player(self):
        if self.player is None:
            from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
            self.player = QMediaPlayer(self)
            self.sink = QVideoSink(self)
            self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self._frame)
            self.player.errorOccurred.connect(lambda *_: self._finish(QImage()))

    def _next(self):
        if self.cur is not None or not self.queue:
            return
        self.cur = self.queue.popleft()
        try:
            self._ensure_player()
        except Exception:  # noqa: BLE001 — 動画の部品が無い(配布物から外れた等)
            self._finish(QImage())
            return
        self.frames_seen = 0
        self.player.setSource(QUrl.fromLocalFile(self.cur[0]))
        self.player.play()
        self.timer.start()

    def _frame(self, frame):
        if self.cur is None or not frame.isValid():
            return
        self.frames_seen += 1
        if self.frames_seen < 3:            # 最初のコマは真っ黒なことが多いので少し進める
            return
        img = frame.toImage()
        if not img.isNull():
            self._finish(with_badge(img, self.size))

    def _finish(self, img: QImage):
        if self.cur is None:
            return
        self.timer.stop()
        k, ident = self.cur
        self.cur = None
        self.queued.discard(k)
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        self.grabbed.emit(k, ident, img)
        QTimer.singleShot(0, self._next)


def _fmt_ms(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class VideoPanel(QWidget):
    """プレビューの動画再生(再生/一時停止・位置・音量)。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        self.QMediaPlayer = QMediaPlayer
        self.video = QVideoWidget()
        self.video.setStyleSheet("background:black;")
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.6)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.b_play = QToolButton()
        self.b_play.setAutoRaise(True)
        self.b_play.setToolTip("再生 / 一時停止 (Space)")
        self.b_play.clicked.connect(self.toggle)
        self.pos = QSlider(Qt.Orientation.Horizontal)
        self.pos.setRange(0, 0)
        self.pos.sliderMoved.connect(self.player.setPosition)
        self.time = QLabel("0:00 / 0:00")
        self.b_mute = QToolButton()
        self.b_mute.setAutoRaise(True)
        self.b_mute.setCheckable(True)
        self.b_mute.setToolTip("消音")
        self.b_mute.toggled.connect(self._mute)
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(60)
        self.vol.setFixedWidth(90)
        self.vol.setToolTip("音量")
        self.vol.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.err = QLabel()
        self.err.setObjectName("muted")
        self.err.hide()
        row = QHBoxLayout()
        row.setContentsMargins(4, 2, 4, 2)
        row.addWidget(self.b_play)
        row.addWidget(self.pos, 1)
        row.addWidget(self.time)
        row.addSpacing(8)
        row.addWidget(self.b_mute)
        row.addWidget(self.vol)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.video, 1)
        lay.addWidget(self.err)
        lay.addLayout(row)
        self.player.positionChanged.connect(self._pos)
        self.player.durationChanged.connect(self._dur)
        self.player.playbackStateChanged.connect(lambda *_: self._sync_icons())
        self.player.errorOccurred.connect(self._error)
        self.path: Path | None = None
        self._priming = False            # 最初のコマを出すために少しだけ再生している間
        self.video.videoSink().videoFrameChanged.connect(self._primed)
        self._sync_icons()

    def set_source(self, path: Path | None):
        self.player.stop()
        self.err.hide()
        self.path = Path(path) if path else None
        self.player.setSource(QUrl.fromLocalFile(str(path)) if path else QUrl())
        if path:
            # 最初のコマを出すため、音を消して再生し、コマが出たら止める(再生ボタンを押したら取りやめ)
            self._priming = True
            self.audio.setMuted(True)
            self.player.play()

    def _primed(self, frame):
        if self._priming and frame.isValid():
            self._priming = False
            self.player.pause()
            self.audio.setMuted(self.b_mute.isChecked())

    def toggle(self):
        if self._priming:                # まだ最初のコマを待っている → そのまま再生を続ける
            self._priming = False
            self.audio.setMuted(self.b_mute.isChecked())
            self._sync_icons()
            return
        if self.player.playbackState() == self.QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def stop(self):
        self._priming = False
        self.player.stop()

    def _mute(self, on: bool):
        self.audio.setMuted(on)
        self._sync_icons()

    def _pos(self, ms: int):
        if not self.pos.isSliderDown():
            self.pos.setValue(ms)
        self.time.setText(f"{_fmt_ms(ms)} / {_fmt_ms(self.player.duration())}")

    def _dur(self, ms: int):
        self.pos.setRange(0, max(0, ms))
        self._pos(self.player.position())

    def _error(self, *_):
        self.err.setText(f"再生できません: {self.player.errorString()}")
        self.err.show()

    def _sync_icons(self):
        playing = (self.player.playbackState() == self.QMediaPlayer.PlaybackState.PlayingState
                   and not self._priming)
        themed(self.b_play, "pause" if playing else "play-solid", "text", 18)
        themed(self.b_mute, "mute" if self.b_mute.isChecked() else "volume", "muted", 16)
