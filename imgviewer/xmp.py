"""評価・色タグを写真の XMP に書き出す / 読み込む(Lightroom・Bridge・Windows のエクスプローラーで見える)。

- JPEG: ファイルの中の XMP(APP1)だけを書き換える。画素データは1バイトも変えない(再圧縮しない)。更新日時もそのまま。
- そのほか(PNG・HEIC・RAW など): 同じ名前の .xmp ファイル(サイドカー)を横に置く(Lightroom と同じやり方)。
- 既に XMP がある場合は xmp:Rating と xmp:Label だけを入れ替え、ほかの情報(現像設定など)は残す。
色の対応: 赤 Red / オレンジ Yellow(Lightroom に橙が無いため黄に)/ 緑 Green / 青 Blue / 紫 Purple。
"""
from __future__ import annotations

import os
import re
import struct
import tempfile
from pathlib import Path

XMP_NS_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
LABEL_OUT = {"red": "Red", "orange": "Yellow", "green": "Green", "blue": "Blue", "purple": "Purple"}
LABEL_IN = {"red": "red", "orange": "orange", "yellow": "orange", "green": "green", "blue": "blue",
            "purple": "purple"}
JPEG_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif"}

EMPTY_PACKET = """<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="ImageViewer">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


class XmpError(Exception):
    pass


# ---------------------------------------------------------------- XMP の文字列
def _set_prop(xmp: str, name: str, value: str | None) -> str:
    """xmp:Name を value にする(None なら消す)。属性形式・要素形式のどちらにも対応。"""
    attr = re.compile(r'\sxmp:' + name + r'="[^"]*"')
    elem = re.compile(r'\s*<xmp:' + name + r'>[^<]*</xmp:' + name + r'>')
    xmp = attr.sub("", xmp)
    xmp = elem.sub("", xmp)
    if value is None:
        return xmp
    m = re.search(r'<rdf:Description\b[^>]*?(/?)>', xmp)
    if not m:
        raise XmpError("XMP の形式を読み取れません")
    tag = m.group(0)
    if 'xmlns:xmp="' not in xmp:
        tag_new = tag[:-2 if m.group(1) else -1].rstrip() + ' xmlns:xmp="http://ns.adobe.com/xap/1.0/"'
        tag_new += "/>" if m.group(1) else ">"
        xmp = xmp.replace(tag, tag_new, 1)
        tag = tag_new
    esc = value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    tag_new = tag[:-2 if tag.endswith("/>") else -1].rstrip() + f' xmp:{name}="{esc}"'
    tag_new += "/>" if tag.endswith("/>") else ">"
    return xmp.replace(tag, tag_new, 1)


def merge(existing: str | None, rating: int, color: str | None) -> str:
    xmp = existing if existing and "rdf:Description" in existing else EMPTY_PACKET
    xmp = _set_prop(xmp, "Rating", str(max(0, min(5, int(rating)))))
    xmp = _set_prop(xmp, "Label", LABEL_OUT.get(color) if color else None)
    return xmp


def parse(xmp: str | None) -> tuple[int, str | None]:
    """(評価, 色キー)。"""
    if not xmp:
        return 0, None
    m = re.search(r'xmp:Rating(?:="|>)\s*(-?\d+)', xmp)
    rating = max(0, min(5, int(m.group(1)))) if m else 0
    m = re.search(r'xmp:Label(?:="|>)([^"<]*)', xmp)
    color = LABEL_IN.get(m.group(1).strip().lower()) if m else None
    return rating, color


# ---------------------------------------------------------------- JPEG の中の XMP
def _segments(data: bytes):
    """JPEG の頭のセグメント (開始位置, 終了位置, マーカー) を SOS の手前まで返す。"""
    if data[:2] != b"\xff\xd8":
        raise XmpError("JPEG ではありません")
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise XmpError("JPEG の構造が読めません")
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xDA, 0xD9):           # 画像データの始まり / 終わり
            return
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        yield i, i + 2 + length, marker
        i += 2 + length


def read_jpeg_xmp(data: bytes) -> str | None:
    for a, b, marker in _segments(data):
        if marker == 0xE1 and data[a + 4:a + 4 + len(XMP_NS_HEADER)] == XMP_NS_HEADER:
            return data[a + 4 + len(XMP_NS_HEADER):b].decode("utf-8", "replace")
    return None


def write_jpeg_xmp(data: bytes, xmp: str) -> bytes:
    payload = XMP_NS_HEADER + xmp.encode("utf-8")
    if len(payload) + 2 > 0xFFFF:
        raise XmpError("XMP が大きすぎます(拡張 XMP には対応していません)")
    seg = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    segs = list(_segments(data))
    old = [(a, b) for a, b, m in segs if m == 0xE1 and data[a + 4:a + 4 + len(XMP_NS_HEADER)] == XMP_NS_HEADER]
    if old:
        a, b = old[0]
        out = data[:a] + seg + data[b:]
    else:
        # APP0(JFIF)・EXIF(APP1)の後ろに入れる
        pos = 2
        for a, b, m in segs:
            if m in (0xE0, 0xE1):
                pos = b
            else:
                break
        out = data[:pos] + seg + data[pos:]
    return out


def _atomic_write(path: Path, data: bytes):
    st = path.stat()
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".xmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))     # 更新日時は変えない


# ---------------------------------------------------------------- 入口
def sidecar_of(path: Path) -> Path:
    return path.with_suffix(".xmp")


def write(path: Path, rating: int, color: str | None) -> str:
    """書き出す。戻り値: "embedded"(JPEG の中)か "sidecar"(.xmp ファイル)。"""
    path = Path(path)
    if path.suffix.lower() in JPEG_EXTS:
        data = path.read_bytes()
        new = write_jpeg_xmp(data, merge(read_jpeg_xmp(data), rating, color))
        _atomic_write(path, new)
        return "embedded"
    sc = sidecar_of(path)
    existing = sc.read_text(encoding="utf-8", errors="replace") if sc.exists() else None
    text = merge(existing, rating, color)
    if sc.exists():
        _atomic_write(sc, text.encode("utf-8"))
    else:
        sc.write_text(text, encoding="utf-8")
    return "sidecar"


def read(path: Path) -> tuple[int, str | None]:
    """写真(JPEG は中、ほかはサイドカー。無ければ画像の中の XMP)から (評価, 色キー)。"""
    path = Path(path)
    xmp = None
    try:
        if path.suffix.lower() in JPEG_EXTS:
            with open(path, "rb") as f:
                xmp = read_jpeg_xmp(f.read(256 * 1024))
        if xmp is None and sidecar_of(path).exists():
            xmp = sidecar_of(path).read_text(encoding="utf-8", errors="replace")
        if xmp is None and path.suffix.lower() not in JPEG_EXTS:
            from PIL import Image
            with Image.open(path) as im:
                raw = im.info.get("xmp") or im.info.get("XML:com.adobe.xmp")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                xmp = raw
    except (OSError, XmpError, ValueError):
        return 0, None
    except Exception:  # noqa: BLE001 — 読めない画像は「なし」
        return 0, None
    return parse(xmp)
