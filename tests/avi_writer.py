"""テスト用: JPEG のコマを並べただけの小さな動画(MJPEG の AVI)を作る。外部のツールは使わない。"""
from __future__ import annotations

import io
import struct
from pathlib import Path


def _chunk(fourcc: bytes, data: bytes) -> bytes:
    pad = b"\x00" if len(data) % 2 else b""
    return fourcc + struct.pack("<I", len(data)) + data + pad


def _list(kind: bytes, data: bytes) -> bytes:
    return b"LIST" + struct.pack("<I", len(data) + 4) + kind + data


def write_mjpeg_avi(path: Path, frames, fps: int = 10):
    """frames: PIL.Image のリスト(同じ大きさ)。"""
    jpgs = []
    for im in frames:
        b = io.BytesIO()
        im.convert("RGB").save(b, "JPEG", quality=85)
        jpgs.append(b.getvalue())
    w, h = frames[0].size
    n = len(jpgs)
    usec = int(1_000_000 / fps)
    maxbytes = max(len(j) for j in jpgs)
    avih = struct.pack("<IIIIIIIIII4I", usec, maxbytes * fps, 0, 0x10, n, 0, 1, maxbytes, w, h, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"MJPG", 0, 0, 0, 0, 1, fps, 0, n, maxbytes,
                       0xFFFFFFFF, 0, 0, 0, w, h)
    strf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)
    hdrl = _list(b"hdrl", _chunk(b"avih", avih) + _list(b"strl", _chunk(b"strh", strh) + _chunk(b"strf", strf)))
    movi_body = b""
    idx = b""
    offset = 4
    for j in jpgs:
        c = _chunk(b"00dc", j)
        idx += struct.pack("<4sIII", b"00dc", 0x10, offset, len(j))
        movi_body += c
        offset += len(c)
    movi = _list(b"movi", movi_body)
    body = b"AVI " + hdrl + movi + _chunk(b"idx1", idx)
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return Path(path)
