"""Qt 補助: Pillow→QImage 変換、非同期サムネイル生成。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy

from . import formats  # noqa: F401  (HEIF 登録)

THUMB_SIZE = 256
BIG_THUMB_SIZE = 1024       # グループのカードで大きく表示するとき用


def pil_to_qimage(im: Image.Image) -> QImage:
    im = im.convert("RGBA")
    data = im.tobytes("raw", "RGBA")
    qi = QImage(data, im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888)
    return qi.copy()  # data の寿命から切り離す


def load_qimage(path: Path, max_side: int | None = None) -> QImage:
    """向き補正済みの QImage を返す。max_side 指定で縮小読み込み(JPEG は高速)。"""
    with Image.open(path) as im:
        if max_side and im.format == "JPEG":
            im.draft("RGB", (max_side * 2, max_side * 2))
        try:
            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        if max_side:
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        im.load()
        return pil_to_qimage(im)


class ThumbSignals(QObject):
    done = Signal(object, str, QImage)  # 識別子(mtime_ns), path, image(null なら失敗)


class ThumbTask(QRunnable):
    def __init__(self, gen, path: Path, signals: ThumbSignals, size: int = THUMB_SIZE):
        super().__init__()
        self.gen, self.path, self.signals, self.size = gen, path, signals, size

    def run(self):
        try:
            if formats.is_video(self.path):
                from .video import placeholder
                img = placeholder(self.size, self.path.suffix)
            else:
                img = load_qimage(self.path, self.size)
        except Exception:
            img = QImage()
        try:
            self.signals.done.emit(self.gen, str(self.path), img)
        except RuntimeError:
            pass  # ウィンドウ破棄後


class ScaledLabel(QLabel):
    """自分のサイズに合わせて画像を縮小表示するラベル(画像サイズでレイアウトを押し広げない)。"""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self._pm: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_image(self, img) -> None:
        """QImage / QPixmap / None"""
        if img is None:
            self._pm = None
            super().setPixmap(QPixmap())
            return
        self._pm = img if isinstance(img, QPixmap) else QPixmap.fromImage(img)
        self._rescale()

    def _rescale(self):
        if self._pm is not None and self.width() > 4 and self.height() > 4:
            super().setPixmap(self._pm.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rescale()
