"""対応画像形式の定義とフォルダ内の画像列挙。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

try:  # HEIC/HEIF/AVIF
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover
    HEIF_OK = False

# Pillow が読める主な拡張子
IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".gif", ".bmp", ".webp",
    ".tif", ".tiff", ".ico", ".ppm", ".pgm", ".pbm", ".tga", ".dds",
    ".heic", ".heif", ".avif", ".jp2", ".j2k",
}

# 書き出し時の拡張子 → Pillow の format 名
SAVE_FORMATS = {
    ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG",
    ".gif": "GIF", ".bmp": "BMP", ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF",
    ".ico": "ICO", ".tga": "TGA", ".heic": "HEIF", ".heif": "HEIF", ".avif": "AVIF",
    ".jp2": "JPEG2000",
}

JPEG_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif"}


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


# 一覧に出して再生できる動画
VIDEO_EXTS = {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".mts", ".m2ts", ".3gp", ".mpg", ".mpeg"}
ANIM_EXTS = {".gif", ".webp"}        # アニメーションのことがある画像


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


def images_only(paths) -> list[Path]:
    return [p for p in paths if not is_video(Path(p))]


def list_media(folder: Path, videos: bool = True) -> list[Path]:
    """フォルダ直下の画像(と動画)。"""
    if not videos:
        return list_images(folder)
    out = []
    try:
        for p in folder.iterdir():
            if p.is_file() and (is_image(p) or is_video(p)):
                out.append(p)
    except OSError:
        pass
    out.sort(key=lambda p: natural_key(p.name))
    return out


def list_images(folder: Path) -> list[Path]:
    """フォルダ直下の画像ファイルを返す(サブフォルダは含めない)。"""
    out = []
    try:
        for p in folder.iterdir():
            if p.is_file() and is_image(p):
                out.append(p)
    except OSError:
        pass
    out.sort(key=lambda p: natural_key(p.name))
    return out


def natural_key(s: str):
    import re

    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def open_image(path: Path) -> Image.Image:
    """画像を開き EXIF の向きを反映して返す(読み込み済み)。"""
    from PIL import ImageOps

    im = Image.open(path)
    im.load()
    try:
        im = ImageOps.exif_transpose(im)
    except Exception:
        pass
    return im
