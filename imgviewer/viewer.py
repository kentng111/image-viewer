"""拡大表示ビューア(左右キーで前後、ホイールでズーム)。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QPixmap, QWheelEvent
from PySide6.QtWidgets import (QDialog, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
                               QLabel, QVBoxLayout)

from .qtutil import load_qimage


class _View(QGraphicsView):
    def __init__(self, scene):
        super().__init__(scene)
        self.fit = True
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHints(self.renderHints())
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)

    def fit_now(self):
        self.fit = True
        if self.scene().items():
            self.fitInView(self.scene().itemsBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self, e: QWheelEvent):
        self.fit = False
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fit:
            self.fit_now()


class ViewerDialog(QDialog):
    def __init__(self, files: list[Path], index: int, parent=None):
        super().__init__(parent)
        self.files, self.index = files, index
        self.setWindowTitle("ビューア")
        self.resize(1100, 760)
        self.scene = QGraphicsScene(self)
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene.addItem(self.item)
        self.view = _View(self.scene)
        self.view.setBackgroundBrush(Qt.GlobalColor.black)
        self.info = QLabel()
        self.info.setStyleSheet("padding:4px 8px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.info)
        self._show()

    def _start_movie(self, p: Path):
        """GIF・WebP のアニメーションなら動かす。"""
        if getattr(self, "movie", None) is not None:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
        from . import formats
        if p.suffix.lower() not in formats.ANIM_EXTS:
            return
        from PySide6.QtGui import QMovie
        mv = QMovie(str(p), parent=self)
        if mv.isValid() and mv.frameCount() != 1:
            mv.frameChanged.connect(lambda _i, mv=mv: self.item.setPixmap(mv.currentPixmap()))
            mv.start()
            self.movie = mv
        else:
            mv.deleteLater()

    def _show(self):
        p = self.files[self.index]
        try:
            qi = load_qimage(p)
            self.item.setPixmap(QPixmap.fromImage(qi))
            self._start_movie(p)
            self.scene.setSceneRect(self.item.boundingRect())
            self.view.resetTransform()
            self.view.fit_now()
            dim = f"{qi.width()} x {qi.height()}"
        except Exception as e:
            self.item.setPixmap(QPixmap())
            dim = f"読み込めません: {e}"
        self.setWindowTitle(p.name)
        self.info.setText(f"{self.index + 1} / {len(self.files)}    {p.name}    {dim}    "
                          "[←→ 前後  ホイール ズーム  0 全体表示  1 等倍  F 全画面  Esc 閉じる]")

    def keyPressEvent(self, e: QKeyEvent):
        k = e.key()
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.index = (self.index + 1) % len(self.files)
            self._show()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp, Qt.Key.Key_Backspace):
            self.index = (self.index - 1) % len(self.files)
            self._show()
        elif k == Qt.Key.Key_0:
            self.view.resetTransform()
            self.view.fit_now()
        elif k == Qt.Key.Key_1:
            self.view.fit = False
            self.view.resetTransform()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.view.fit = False
            self.view.scale(1.25, 1.25)
        elif k == Qt.Key.Key_Minus:
            self.view.fit = False
            self.view.scale(0.8, 0.8)
        elif k == Qt.Key.Key_F:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        else:
            super().keyPressEvent(e)


class ImageView(_View):
    """埋め込み用の画像表示(ホイールでズーム、ドラッグで移動、ダブルクリックで拡大ビューア)。"""
    doubleClicked = Signal()

    def __init__(self):
        scene = QGraphicsScene()
        super().__init__(scene)
        self._scene = scene          # 参照を保持(GC 対策)
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        scene.addItem(self.item)

    def set_image(self, img):
        if img is None:
            self.item.setPixmap(QPixmap())
            return
        self.item.setPixmap(QPixmap.fromImage(img))
        self.scene().setSceneRect(self.item.boundingRect())
        self.resetTransform()
        self.fit_now()

    def actual_size(self):
        self.fit = False
        self.resetTransform()

    def mouseDoubleClickEvent(self, e):
        self.doubleClicked.emit()
