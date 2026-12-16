"""2〜4枚を並べて比べる画面。

ズームと表示位置は「画像の大きさに対する割合」でそろえるので、解像度が違う画像でも同じ場所を同じ大きさで見比べられる。
操作: ホイール ズーム、ドラッグ 移動、0 全体表示、+/- 拡大縮小、クリックで「選ぶ」(1〜5 で星、0 は全体表示)、Esc 閉じる。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPixmap, QTransform
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
                               QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget)

from .helpmark import HelpMark
from .helptexts import COMPARE
from .icons import themed
from .qtutil import load_qimage

MAX_FILES = 4


class SyncView(QGraphicsView):
    """ズーム(全体表示に対する倍率)と中心(画像に対する割合)で表示状態を持つビュー。"""
    stateChanged = Signal(float, float, float)     # zoom, cx, cy
    clicked = Signal()

    def __init__(self):
        self._scene = QGraphicsScene()
        super().__init__(self._scene)
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setBackgroundBrush(Qt.GlobalColor.black)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.zoom, self.cx, self.cy = 1.0, 0.5, 0.5
        self._applying = False
        self._press = None
        self.horizontalScrollBar().valueChanged.connect(self._scrolled)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    # ---- 画像
    def set_image(self, img):
        self.item.setPixmap(QPixmap.fromImage(img) if img is not None else QPixmap())
        r = self.item.boundingRect()
        # 端まで動かせるよう、周りに余白を付けた場面にする
        self._scene.setSceneRect(r.adjusted(-r.width(), -r.height(), r.width(), r.height()))
        self.apply(1.0, 0.5, 0.5)

    def image_size(self) -> tuple[float, float]:
        r = self.item.boundingRect()
        return max(1.0, r.width()), max(1.0, r.height())

    def fit_scale(self) -> float:
        iw, ih = self.image_size()
        vw, vh = max(1, self.viewport().width()), max(1, self.viewport().height())
        return min(vw / iw, vh / ih)

    # ---- 状態
    def apply(self, zoom: float, cx: float, cy: float):
        self._applying = True
        try:
            self.zoom = max(0.1, min(40.0, zoom))
            self.cx, self.cy = cx, cy
            s = self.fit_scale() * self.zoom
            self.setTransform(QTransform.fromScale(s, s))
            iw, ih = self.image_size()
            self.centerOn(QPointF(cx * iw, cy * ih))
        finally:
            self._applying = False

    def _read_center(self):
        iw, ih = self.image_size()
        c = self.mapToScene(self.viewport().rect().center())
        self.cx, self.cy = c.x() / iw, c.y() / ih

    def _scrolled(self, _v):
        if self._applying:
            return
        try:
            self._read_center()
        except RuntimeError:     # 閉じる途中(画像が先に片付けられた)
            return
        self.stateChanged.emit(self.zoom, self.cx, self.cy)

    def zoom_by(self, f: float, at=None):
        iw, ih = self.image_size()
        if at is not None:                      # マウスの下の点を動かさない
            before = self.mapToScene(at)
            self.apply(self.zoom * f, self.cx, self.cy)
            after = self.mapToScene(at)
            self.cx += (before.x() - after.x()) / iw
            self.cy += (before.y() - after.y()) / ih
            self.apply(self.zoom, self.cx, self.cy)
        else:
            self.apply(self.zoom * f, self.cx, self.cy)
        self.stateChanged.emit(self.zoom, self.cx, self.cy)

    # ---- 操作
    def wheelEvent(self, e):
        self.zoom_by(1.2 if e.angleDelta().y() > 0 else 1 / 1.2, e.position().toPoint())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.apply(self.zoom, self.cx, self.cy)

    def mousePressEvent(self, e):
        self._press = e.position()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._press is not None and (e.position() - self._press).manhattanLength() < 4:
            self.clicked.emit()
        self._press = None


class Cell(QFrame):
    removeRequested = Signal(object)

    def __init__(self, path: Path, labels=None):
        super().__init__()
        self.path = path
        self.labels = labels
        self.setObjectName("cmpCell")
        self.view = SyncView()
        self.caption = QLabel()
        self.caption.setWordWrap(False)
        self.b_remove = QToolButton()
        self.b_remove.setAutoRaise(True)
        self.b_remove.setToolTip("この画像を比べる対象から外す")
        themed(self.b_remove, "x", "muted", 14)
        self.b_remove.clicked.connect(lambda: self.removeRequested.emit(self))
        cap = QHBoxLayout()
        cap.setContentsMargins(6, 2, 2, 2)
        cap.addWidget(self.caption, 1)
        cap.addWidget(self.b_remove)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(0)
        lay.addWidget(self.view, 1)
        lay.addLayout(cap)
        self.dims = ""
        try:
            img = load_qimage(path)
            self.dims = f"{img.width()} x {img.height()}"
            self.view.set_image(img)
        except Exception as e:  # noqa: BLE001
            self.view.set_image(None)
            self.dims = f"読み込めません: {e}"
        self.update_caption()

    def update_caption(self):
        try:
            kb = f"{self.path.stat().st_size / 1024:,.0f} KB"
        except OSError:
            kb = "(見つかりません)"
        stars = ""
        if self.labels is not None and self.labels.rating_of(self.path):
            stars = "    " + "★" * self.labels.rating_of(self.path)
        self.caption.setText(f"{self.path.name}    {self.dims}    {kb}{stars}")
        self.caption.setToolTip(str(self.path))

    def set_selected(self, on: bool, accent: str):
        self.setStyleSheet(f"QFrame#cmpCell {{ border: 3px solid {accent if on else 'transparent'}; border-radius: 6px; }}")


class CompareDialog(QDialog):
    def __init__(self, files: list[Path], window=None):
        super().__init__(window)
        self.win = window
        self.labels = getattr(window, "labels", None)
        tk = getattr(window, "tk", None) or {}
        self.accent = tk.get("accent", "#3b82f6")
        self.setWindowTitle("並べて比べる")
        self.resize(1300, 800)
        self.cells: list[Cell] = []
        self.current: Cell | None = None

        top = QHBoxLayout()
        self.sync = QCheckBox("ズーム・位置を連動")
        self.sync.setChecked(True)
        self.sync.setToolTip("オンにすると、1枚をズーム・移動するとほかも同じ場所・同じ大きさになります")
        b_fit = QPushButton("全体表示")
        themed(b_fit, "fit", "text", 15)
        b_fit.setToolTip("全体表示 (0)")
        b_fit.clicked.connect(self.fit_all)
        b_in = QPushButton("拡大")
        themed(b_in, "zoom-in", "text", 15)
        b_in.setToolTip("拡大 (+)")
        b_in.clicked.connect(lambda: self.zoom_all(1.25))
        self.hint = QLabel("クリックで選ぶ → 1〜5 で星    ホイール ズーム    ドラッグ 移動    Esc 閉じる")
        self.hint.setObjectName("muted")
        top.addWidget(self.sync)
        top.addWidget(HelpMark(COMPARE["sync"]))
        top.addWidget(b_fit)
        top.addWidget(b_in)
        top.addStretch(1)
        top.addWidget(self.hint)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)

        bottom = QHBoxLayout()
        self.b_pick = QPushButton("選んだ画像を一覧で選ぶ")
        themed(self.b_pick, "eye", "text", 15)
        self.b_pick.clicked.connect(self.pick_in_list)
        b_close = QPushButton("閉じる")
        b_close.clicked.connect(self.close)
        bottom.addWidget(self.b_pick)
        bottom.addStretch(1)
        bottom.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.grid_host, 1)
        lay.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)          # フォーカスで青い主ボタンにならないように
        for p in files[:MAX_FILES]:
            self._add(Path(p))
        self._relayout()
        if self.cells:
            self.select(self.cells[0])

    # ---- 並び
    def _add(self, path: Path):
        c = Cell(path, self.labels)
        c.view.stateChanged.connect(lambda z, x, y, c=c: self._broadcast(c, z, x, y))
        c.view.clicked.connect(lambda c=c: self.select(c))
        c.removeRequested.connect(self.remove)
        self.cells.append(c)

    def _relayout(self):
        for c in self.cells:
            self.grid.removeWidget(c)
        n = len(self.cells)
        cols = 2 if n == 4 else max(1, n)
        for i, c in enumerate(self.cells):
            self.grid.addWidget(c, i // cols, i % cols)
        self.setWindowTitle(f"並べて比べる({n} 枚)")
        for c in self.cells:
            c.b_remove.setEnabled(n > 1)

    def remove(self, cell: Cell):
        if len(self.cells) <= 1:
            return
        self.cells.remove(cell)
        self.grid.removeWidget(cell)
        cell.deleteLater()
        self._relayout()
        if self.current is cell:
            self.select(self.cells[0])

    def select(self, cell: Cell):
        self.current = cell
        for c in self.cells:
            c.set_selected(c is cell, self.accent)

    # ---- ズーム・位置
    def _broadcast(self, src: Cell, z: float, x: float, y: float):
        if not self.sync.isChecked():
            return
        for c in self.cells:
            if c is not src:
                c.view.apply(z, x, y)

    def fit_all(self):
        for c in self.cells:
            c.view.apply(1.0, 0.5, 0.5)

    def zoom_all(self, f: float):
        if self.sync.isChecked() or self.current is None:
            src = self.current or self.cells[0]
            src.view.zoom_by(f)
        else:
            self.current.view.zoom_by(f)

    # ---- 星・選択
    def rate_current(self, n: int):
        if self.labels is not None and self.current is not None:
            self.labels.set_rating([self.current.path], n)
            self.current.update_caption()

    def pick_in_list(self):
        if self.win is None or self.current is None:
            return
        strip = self.win.strip
        if self.current.path in strip.shown:
            strip.select([self.current.path])
        self.close()

    def keyPressEvent(self, e: QKeyEvent):
        k = e.key()
        if k == Qt.Key.Key_0:
            self.fit_all()
        elif Qt.Key.Key_1 <= k <= Qt.Key.Key_5:
            self.rate_current(k - Qt.Key.Key_0)
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_all(1.25)
        elif k == Qt.Key.Key_Minus:
            self.zoom_all(0.8)
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_Tab) and self.cells:
            i = self.cells.index(self.current) if self.current in self.cells else -1
            self.select(self.cells[(i + 1) % len(self.cells)])
        elif k == Qt.Key.Key_Left and self.cells:
            i = self.cells.index(self.current) if self.current in self.cells else 0
            self.select(self.cells[(i - 1) % len(self.cells)])
        elif k == Qt.Key.Key_F:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        else:
            super().keyPressEvent(e)
