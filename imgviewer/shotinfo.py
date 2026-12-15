"""撮影日時とカメラ名(EXIF)を読み、ファイルの更新時刻ごとに覚えておく。

並べ替え(撮影日順)と絞り込み(撮影した月・カメラ)で使う。EXIF の頭の部分だけ読むので速い。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

_cache: dict[str, tuple[int, datetime | None, str | None]] = {}
NO_DATE = "日付なし"
NO_CAMERA = "不明"


def _read(path: Path) -> tuple[datetime | None, str | None]:
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            sub = ex.get_ifd(0x8769)
            val = sub.get(0x9003) or sub.get(0x9004) or ex.get(0x0132)
            dt = None
            if val:
                try:
                    dt = datetime.strptime(str(val).strip().replace("\x00", "")[:19], "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    dt = None
            make = str(ex.get(0x010F) or "").strip().replace("\x00", "")
            model = str(ex.get(0x0110) or "").strip().replace("\x00", "")
            if make and model.lower().startswith(make.split()[0].lower()):
                make = ""          # 例: "Canon" + "Canon EOS R6" → "Canon EOS R6"
            cam = " ".join(x for x in (make, model) if x) or None
            return dt, cam
    except Exception:  # noqa: BLE001 — 読めないものは「なし」
        return None, None


def info(path: Path, mtime_ns: int | None = None) -> tuple[datetime | None, str | None]:
    """(撮影日時, カメラ名)。どちらも無ければ None。"""
    if mtime_ns is None:
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            return None, None
    k = str(path)
    ent = _cache.get(k)
    if ent and ent[0] == mtime_ns:
        return ent[1], ent[2]
    dt, cam = _read(path)
    _cache[k] = (mtime_ns, dt, cam)
    return dt, cam


def month_key(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m") if dt else NO_DATE


def camera_key(cam: str | None) -> str:
    return cam or NO_CAMERA
