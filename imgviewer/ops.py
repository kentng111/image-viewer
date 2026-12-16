"""画像の見た目編集・メタデータ編集・書き出し(GUI 非依存)。"""
from __future__ import annotations

import io
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import piexif
from PIL import Image, ImageEnhance, ImageOps, ImageSequence, ExifTags
from PIL.PngImagePlugin import PngInfo

from . import geometry
from .formats import JPEG_EXTS, SAVE_FORMATS, open_image


# ---------------------------------------------------------------- 見た目編集
@dataclass
class EditParams:
    # -100..100 のスライダー値(0 = 変化なし)
    brightness: int = 0
    contrast: int = 0
    saturation: int = 0
    sharpness: int = 0
    hue: int = 0            # -180..180 度
    temperature: int = 0    # -100(寒色)..100(暖色)
    grayscale: bool = False
    sepia: bool = False
    invert: bool = False
    auto_contrast: bool = False
    rotate: int = 0         # 0/90/180/270 (時計回り)
    flip_h: bool = False
    flip_v: bool = False
    # ゆがみ補正(geometry.py)
    angle: int = 0          # 細かい角度。0.1° 単位(-450..450)、正 = 時計回り
    keystone_v: int = 0     # 縦のあおり -100..100
    keystone_h: int = 0     # 横のあおり -100..100
    lens: int = 0           # レンズのゆがみ -100..100(正 = たる型を直す)
    auto_crop: bool = True  # 補正で空いた角を切り落とす
    resize_mode: str = "none"   # none / percent / long_side
    resize_value: int = 100     # percent: %, long_side: px

    def is_identity(self) -> bool:
        return self == EditParams()


def _factor(v: int) -> float:
    return max(0.0, 1.0 + v / 100.0)


def apply_edits(im: Image.Image, p: EditParams, *, resize: bool = True) -> Image.Image:
    """1 枚(単フレーム)の画像に編集を適用する。"""
    if p.is_identity():
        return im

    alpha = None
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
        im = im.convert("RGB")
    elif im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    if im.mode == "L":
        im = im.convert("RGB")

    # --- ジオメトリ
    if p.rotate % 360:
        method = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                  270: Image.Transpose.ROTATE_90}[p.rotate % 360]
        im = im.transpose(method)
        alpha = alpha.transpose(method) if alpha else None
    if p.flip_h:
        im = ImageOps.mirror(im)
        alpha = ImageOps.mirror(alpha) if alpha else None
    if p.flip_v:
        im = ImageOps.flip(im)
        alpha = ImageOps.flip(alpha) if alpha else None
    if geometry.is_active(p.angle, p.keystone_v, p.keystone_h, p.lens):
        im, alpha = geometry.correct(im, alpha, angle_tenths=p.angle, keystone_v=p.keystone_v,
                                     keystone_h=p.keystone_h, lens=p.lens, auto_crop=p.auto_crop)
    if resize and p.resize_mode != "none":
        w, h = im.size
        if p.resize_mode == "percent":
            s = p.resize_value / 100.0
        else:
            s = p.resize_value / max(w, h)
        nw, nh = max(1, round(w * s)), max(1, round(h * s))
        if (nw, nh) != (w, h):
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
            alpha = alpha.resize((nw, nh), Image.Resampling.LANCZOS) if alpha else None

    # --- 色調
    if p.auto_contrast:
        im = ImageOps.autocontrast(im, cutoff=1)
    if p.temperature:
        t = p.temperature / 100.0
        r, g, b = im.split()
        r = r.point(lambda x: max(0, min(255, int(x * (1 + 0.25 * t)))))
        b = b.point(lambda x: max(0, min(255, int(x * (1 - 0.25 * t)))))
        im = Image.merge("RGB", (r, g, b))
    if p.hue:
        shift = round(p.hue / 360 * 256)
        h, s, v = im.convert("HSV").split()
        h = h.point([(i + shift) % 256 for i in range(256)])
        im = Image.merge("HSV", (h, s, v)).convert("RGB")
    if p.brightness:
        im = ImageEnhance.Brightness(im).enhance(_factor(p.brightness))
    if p.contrast:
        im = ImageEnhance.Contrast(im).enhance(_factor(p.contrast))
    if p.saturation:
        im = ImageEnhance.Color(im).enhance(_factor(p.saturation))
    if p.sharpness:
        im = ImageEnhance.Sharpness(im).enhance(_factor(p.sharpness) * (1 if p.sharpness < 0 else 1.5))
    if p.grayscale:
        im = im.convert("L").convert("RGB")
    if p.sepia:
        g = ImageOps.grayscale(im)
        im = ImageOps.colorize(g, black=(30, 15, 0), white=(255, 240, 192), mid=(150, 110, 70))
    if p.invert:
        im = ImageOps.invert(im)

    if alpha is not None:
        im = im.convert("RGBA")
        im.putalpha(alpha)
    return im


# ------------------------------------------------------------ メタデータ
@dataclass
class MetaParams:
    strip_all: bool = False        # 全メタデータ削除
    remove_gps: bool = False       # 位置情報のみ削除
    artist: str | None = None      # None = 変更しない
    copyright: str | None = None
    description: str | None = None
    software: str | None = None
    user_comment: str | None = None
    date_mode: str = "none"        # none / set / shift
    date_value: datetime | None = None
    date_step_sec: int = 0         # set 時、ファイルごとに加算する秒数
    shift_seconds: int = 0         # shift 時
    set_mtime: bool = False        # ファイル更新日時を撮影日時に合わせる

    def is_noop(self) -> bool:
        return self == MetaParams()


def _tag_name(tag: int, ifd: str = "") -> str:
    if ifd == "GPS":
        return ExifTags.GPSTAGS.get(tag, str(tag))
    return ExifTags.TAGS.get(tag, str(tag))


def read_metadata(path: Path) -> list[tuple[str, str]]:
    """表示用のメタデータ一覧 [(項目, 値)]。"""
    rows: list[tuple[str, str]] = []
    try:
        with Image.open(path) as im:
            rows.append(("形式", f"{im.format} / {im.mode}"))
            rows.append(("サイズ", f"{im.width} x {im.height} px"))
            n = getattr(im, "n_frames", 1)
            if n > 1:
                rows.append(("フレーム数", str(n)))
            ex = im.getexif()
            for tag, val in ex.items():
                rows.append((_tag_name(tag), _fmt(val, tag)))
            for ifd_id, ifd_name in ((0x8769, ""), (0x8825, "GPS")):
                try:
                    sub = ex.get_ifd(ifd_id)
                except Exception:
                    sub = {}
                for tag, val in sub.items():
                    rows.append((_tag_name(tag, ifd_name), _fmt(val, tag if not ifd_name else -1)))
            for k, v in im.info.items():
                if isinstance(v, str) and k not in ("exif",):
                    rows.append((f"[{k}]", v[:200]))
    except Exception as e:
        rows.append(("読み込みエラー", str(e)))
    st = path.stat()
    rows.append(("ファイルサイズ", f"{st.st_size:,} bytes"))
    rows.append(("更新日時", datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    return rows


_COMPONENTS = {0: "", 1: "Y", 2: "Cb", 3: "Cr", 4: "R", 5: "G", 6: "B"}


def _printable(s: str) -> bool:
    return all(c.isprintable() or c in "\r\n\t" for c in s)


def _cut(s: str) -> str:
    return s if len(s) < 200 else s[:200] + "…"


def _fmt(v, tag: int = -1) -> str:
    """EXIF の値を表示用の文字に。文字でない並び(制御文字を含むもの)は数字で見せる。"""
    if isinstance(v, bytes):
        if tag == 0x9101:   # ComponentsConfiguration: 1=Y 2=Cb 3=Cr ...
            return " ".join(_COMPONENTS.get(b, str(b)) for b in v if b) or "-"
        if tag in (0x9286, 0x9C9B, 0x9C9C, 0x9C9D, 0x9C9E, 0x9C9F):   # UserComment / XP 系
            if tag == 0x9286:
                head, body = v[:8], v[8:]
                enc = "utf-16" if head.startswith(b"UNICODE") else ("shift_jis" if head.startswith(b"JIS") else "utf-8")
            else:
                body, enc = v, "utf-16-le"
            try:
                t = body.decode(enc, errors="replace").strip("\x00 ").strip()
                if _printable(t):
                    return _cut(t) or "(空)"
            except Exception:
                pass
        try:
            s = v.rstrip(b"\x00").decode("utf-8")
            if s and _printable(s):
                return _cut(s)
        except Exception:
            pass
        if len(v) <= 16:
            if all(48 <= b <= 57 for b in v):   # "0230" など
                return v.decode()
            return " ".join(str(b) for b in v)
        return f"<{len(v)} bytes>"
    if isinstance(v, tuple) and len(v) <= 16:
        return ", ".join(_fmt(x) for x in v)
    s = str(v).rstrip("\x00")
    if not _printable(s):
        s = "".join(c if c.isprintable() else "·" for c in s)
    return _cut(s)


def get_date_taken(path: Path) -> datetime | None:
    """撮影日時(EXIF)。無ければ None。"""
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            val = ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132)
            if val:
                return datetime.strptime(str(val).strip()[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def _load_exif_dict(im: Image.Image) -> dict:
    try:
        data = im.info.get("exif") or im.getexif().tobytes()
        if data:
            return piexif.load(data)
    except Exception:
        pass
    return {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "Interop": {}, "thumbnail": None}


def _exif_after(exif: dict, meta: MetaParams, index: int, *, reset_orientation: bool) -> dict:
    """メタ編集を適用した piexif 辞書を返す。"""
    if meta.strip_all:
        return {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "Interop": {}, "thumbnail": None}
    exif = {k: (dict(v) if isinstance(v, dict) else v) for k, v in exif.items()}
    for k in ("0th", "Exif", "GPS", "1st", "Interop"):
        exif.setdefault(k, {})
    exif["thumbnail"] = None
    exif["1st"] = {}
    if reset_orientation:
        exif["0th"].pop(piexif.ImageIFD.Orientation, None)
    if meta.remove_gps:
        exif["GPS"] = {}

    def b(s: str) -> bytes:
        return s.encode("utf-8")

    if meta.artist is not None:
        exif["0th"][piexif.ImageIFD.Artist] = b(meta.artist)
    if meta.copyright is not None:
        exif["0th"][piexif.ImageIFD.Copyright] = b(meta.copyright)
    if meta.description is not None:
        exif["0th"][piexif.ImageIFD.ImageDescription] = b(meta.description)
    if meta.software is not None:
        exif["0th"][piexif.ImageIFD.Software] = b(meta.software)
    if meta.user_comment is not None:
        exif["Exif"][piexif.ExifIFD.UserComment] = b"UNICODE\x00" + meta.user_comment.encode("utf-16-be")

    dt = _new_date(exif, meta, index)
    if dt is not None:
        s = b(dt.strftime("%Y:%m:%d %H:%M:%S"))
        exif["Exif"][piexif.ExifIFD.DateTimeOriginal] = s
        exif["Exif"][piexif.ExifIFD.DateTimeDigitized] = s
        exif["0th"][piexif.ImageIFD.DateTime] = s
    return exif


def _new_date(exif: dict, meta: MetaParams, index: int) -> datetime | None:
    if meta.date_mode == "set" and meta.date_value:
        return meta.date_value + timedelta(seconds=meta.date_step_sec * index)
    if meta.date_mode == "shift" and meta.shift_seconds:
        raw = exif.get("Exif", {}).get(piexif.ExifIFD.DateTimeOriginal) or exif.get("0th", {}).get(
            piexif.ImageIFD.DateTime)
        if raw:
            try:
                base = datetime.strptime(raw.decode().strip()[:19], "%Y:%m:%d %H:%M:%S")
                return base + timedelta(seconds=meta.shift_seconds)
            except Exception:
                return None
    return None


# --------------------------------------------------------------- 書き出し
@dataclass
class OutputParams:
    mode: str = "suffix"          # overwrite / suffix / folder
    suffix: str = "_edited"
    folder_name: str = "edited"
    backup: bool = True           # overwrite 時に _backup へ退避
    convert_to: str | None = None  # 例 ".jpg"。None = 元形式のまま
    quality: int = 92


@dataclass
class Result:
    src: Path
    dest: Path | None = None
    ok: bool = True
    message: str = ""


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    i = 1
    while True:
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not cand.exists():
            return cand
        i += 1


def resolve_dest(src: Path, out: OutputParams) -> Path:
    ext = (out.convert_to or src.suffix).lower() if out.convert_to else src.suffix
    if out.mode == "overwrite":
        return src.with_suffix(ext) if ext.lower() != src.suffix.lower() else src
    if out.mode == "folder":
        d = src.parent / out.folder_name
        d.mkdir(exist_ok=True)
        return _unique(d / (src.stem + ext))
    return _unique(src.with_name(src.stem + out.suffix + ext))


def _supports_exif(fmt: str) -> bool:
    return fmt in ("JPEG", "WEBP", "PNG", "HEIF", "AVIF", "TIFF")


def process_file(src: Path, edit: EditParams, meta: MetaParams, out: OutputParams,
                 index: int = 0) -> Result:
    """1 ファイルに編集・メタ編集を適用して書き出す。"""
    try:
        return _process(src, edit, meta, out, index)
    except Exception as e:
        return Result(src, None, False, f"{type(e).__name__}: {e}")


def _process(src: Path, edit: EditParams, meta: MetaParams, out: OutputParams, index: int) -> Result:
    dest = resolve_dest(src, out)
    same_ext = dest.suffix.lower() == src.suffix.lower()
    fmt = SAVE_FORMATS.get(dest.suffix.lower())
    if fmt is None:
        return Result(src, None, False, f"書き出し非対応の形式: {dest.suffix}")

    notes = []
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=dest.suffix, dir=str(dest.parent))
    os.close(tmp_fd)
    tmp = Path(tmp_name)
    try:
        lossless_jpeg = (edit.is_identity() and same_ext and src.suffix.lower() in JPEG_EXTS
                         and out.convert_to is None)
        if lossless_jpeg:
            # 再エンコードせずメタデータだけ差し替える(画質劣化なし)
            shutil.copyfile(src, tmp)
            with Image.open(src) as im:
                exif = _load_exif_dict(im)
            new = _exif_after(exif, meta, index, reset_orientation=False)
            piexif.remove(str(tmp))
            if any(new[k] for k in ("0th", "Exif", "GPS")):
                piexif.insert(piexif.dump(new), str(tmp))
            exif_for_time = new
        else:
            with Image.open(src) as raw:
                exif = _load_exif_dict(raw)
                frames_n = getattr(raw, "n_frames", 1)
                animated = frames_n > 1 and fmt in ("GIF", "WEBP", "PNG")
                if animated:
                    frames, durations = [], []
                    for fr in ImageSequence.Iterator(raw):
                        durations.append(fr.info.get("duration", 100))
                        f = fr.convert("RGBA")
                        frames.append(apply_edits(f, edit))
                    loop = raw.info.get("loop", 0)
                    im = frames[0]
                else:
                    im = apply_edits(open_image(src), edit)
                    animated = False
                new = _exif_after(exif, meta, index, reset_orientation=True)
                exif_for_time = new
                kw: dict = {}
                if fmt == "JPEG":
                    if im.mode not in ("RGB", "L", "CMYK"):
                        bg = Image.new("RGB", im.size, (255, 255, 255))
                        im = im.convert("RGBA")
                        bg.paste(im, mask=im.getchannel("A"))
                        im = bg
                    kw.update(quality=out.quality, optimize=True)
                elif fmt == "WEBP":
                    kw.update(quality=out.quality)
                elif fmt in ("HEIF", "AVIF"):
                    kw.update(quality=out.quality)
                elif fmt in ("BMP",) and im.mode == "RGBA":
                    im = im.convert("RGB")
                elif fmt == "GIF" and not animated:
                    im = im.convert("RGBA") if im.mode == "RGBA" else im.convert("RGB")

                if _supports_exif(fmt):
                    if any(new[k] for k in ("0th", "Exif", "GPS")):
                        kw["exif"] = piexif.dump(new)
                    if "icc_profile" in raw.info and not meta.strip_all and fmt in ("JPEG", "PNG", "WEBP"):
                        kw["icc_profile"] = raw.info["icc_profile"]
                elif not meta.is_noop():
                    notes.append(f"{fmt} はメタデータ編集に非対応")

                if fmt == "PNG":
                    info = PngInfo()
                    if not meta.strip_all:
                        for k, v in raw.info.items():
                            if isinstance(v, str) and k not in ("exif",):
                                info.add_text(k, v)
                        for key, val in (("Author", meta.artist), ("Copyright", meta.copyright),
                                         ("Description", meta.description), ("Software", meta.software),
                                         ("Comment", meta.user_comment)):
                            if val is not None:
                                info.add_text(key, val)
                    kw["pnginfo"] = info
                if animated:
                    im.save(tmp, format=fmt, save_all=True, append_images=frames[1:],
                            duration=durations, loop=loop, **kw)
                else:
                    im.save(tmp, format=fmt, **kw)

        if meta.set_mtime:
            raw_dt = (exif_for_time.get("Exif", {}).get(piexif.ExifIFD.DateTimeOriginal)
                      or exif_for_time.get("0th", {}).get(piexif.ImageIFD.DateTime))
            if raw_dt:
                try:
                    ts = datetime.strptime(raw_dt.decode().strip()[:19], "%Y:%m:%d %H:%M:%S").timestamp()
                    os.utime(tmp, (ts, ts))
                except Exception:
                    pass
        else:
            st = src.stat()
            os.utime(tmp, (st.st_atime, st.st_mtime))

        if out.mode == "overwrite" and dest == src and out.backup:
            bdir = src.parent / "_backup"
            bdir.mkdir(exist_ok=True)
            shutil.copy2(src, _unique(bdir / src.name))
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return Result(src, dest, True, "; ".join(notes))
