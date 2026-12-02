"""一括リネーム(GUI 非依存)。"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .ops import get_date_taken

INVALID_CHARS = '<>:"/\\|?*'
_TOKEN = re.compile(r"\{(\w+)(?::([^{}]*))?\}")

TOKEN_HELP = (
    "{name} 元のファイル名(拡張子なし)\n"
    "{n} / {n:3} 連番(桁数指定可)\n"
    "{date} / {date:%Y%m%d} 撮影日(EXIF、無ければ更新日時)\n"
    "{mdate:%Y-%m-%d} ファイル更新日\n"
    "{w} {h} 幅・高さ(px)\n"
    "{parent} フォルダ名  {group} グループ名  {ext} 拡張子"
)


@dataclass
class RenameOptions:
    pattern: str = "{name}"
    start: int = 1
    step: int = 1
    padding: int = 3                 # {n} の既定桁数
    reset_per_group: bool = False
    # --- ナンバリング(接頭辞・接尾辞・置換とは独立に付けられる)
    num_enabled: bool = False
    num_pos: str = "suffix"          # suffix(名前の後ろ) / prefix(名前の前) / replace(名前を番号に置き換え)
    num_sep: str = "_"
    num_style: str = "digits"        # NUM_STYLES のキー
    num_pattern: str = ""            # digits 用: "#"=桁そろえなし / "0#"=2桁 / "0##"=3桁(空なら padding を使う)
    range_from: int = 1              # 番号を付ける範囲: 対象の何番目から
    range_to: int = 0                # 何番目まで(0 = 最後まで)
    find: str = ""
    replace: str = ""
    use_regex: bool = False
    case_sensitive: bool = True
    remove_first: int = 0
    remove_last: int = 0
    case: str = "keep"               # keep / lower / upper / title
    spaces_to: str | None = None     # 空白を置換する文字(None で何もしない)
    prefix: str = ""
    suffix: str = ""
    ext_case: str = "keep"           # keep / lower / upper


@dataclass
class Plan:
    src: Path
    new_name: str
    status: str = "ok"   # ok / unchanged / conflict / invalid
    note: str = ""

    @property
    def dst(self) -> Path:
        return self.src.with_name(self.new_name)


_cache: dict = {}


def _cached(kind: str, path: Path, fn):
    """プレビューの再計算で毎回ファイルを開かないための簡易キャッシュ。"""
    try:
        key = (kind, str(path), path.stat().st_mtime_ns)
    except OSError:
        return fn(path)
    if key not in _cache:
        if len(_cache) > 5000:
            _cache.clear()
        _cache[key] = fn(path)
    return _cache[key]


def _image_size(path: Path) -> tuple[int, int]:
    def read(p):
        try:
            from PIL import Image

            with Image.open(p) as im:
                return im.size
        except Exception:
            return (0, 0)

    return _cached("size", path, read)


NUM_STYLES = [
    ("数字  (1, 2, 3 …)", "digits"),
    ("全角数字  (１, ２, ３ …)", "fullwidth"),
    ("ひらがな  (あ, い, う …)", "hira"),
    ("カタカナ  (ア, イ, ウ …)", "kata"),
    ("アルファベット小文字  (a, b, c …)", "alpha_l"),
    ("アルファベット大文字  (A, B, C …)", "alpha_u"),
    ("丸数字  (①, ②, ③ …)", "circled"),
    ("ローマ数字  (I, II, III …)", "roman"),
    ("漢数字  (一, 二, 三 …)", "kanji"),
]
NUM_PATTERNS = ["#", "0#", "0##", "0###", "0####"]

_HIRA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
_KATA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン"
_ALPHA_L = "abcdefghijklmnopqrstuvwxyz"
_ALPHA_U = _ALPHA_L.upper()


def _bijective(n: int, chars: str) -> str:
    """1→あ … 46→ん, 47→ああ(表計算の列名と同じ方式)。"""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, len(chars))
        s = chars[r] + s
    return s


def _roman(n: int) -> str:
    out = ""
    for v, t in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                 (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out += t
            n -= v
    return out


def _kanji(n: int) -> str:
    d = "〇一二三四五六七八九"
    if n == 0:
        return d[0]
    out = ""
    for unit, ch in ((1000, "千"), (100, "百"), (10, "十")):
        q, n = divmod(n, unit)
        if q:
            out += (d[q] if q > 1 else "") + ch
    return out + (d[n] if n else "")


def _circled(n: int) -> str:
    if n == 0:
        return "⓪"
    if 1 <= n <= 20:
        return chr(0x2460 + n - 1)
    if 21 <= n <= 35:
        return chr(0x3251 + n - 21)
    if 36 <= n <= 50:
        return chr(0x32B1 + n - 36)
    return f"({n})"        # 丸数字の範囲を超えたら (51) の形


def format_number(n: int, style: str = "digits", pattern: str = "", padding: int = 3,
                  width: int | None = None) -> str:
    """連番の表示文字列。style は NUM_STYLES のキー、pattern は '#' / '0#' / '0##' など。"""
    if style in ("digits", "fullwidth"):
        if width is not None:
            s = str(n).zfill(width)
        elif pattern:
            s = str(n).zfill(len(pattern)) if pattern.startswith("0") else str(n)
        else:
            s = str(n).zfill(padding)
        if style == "fullwidth":
            s = s.translate({ord(str(i)): ord("０") + i for i in range(10)})
        return s
    if n < 1 and style not in ("circled", "kanji"):
        return str(n)
    if style == "hira":
        return _bijective(n, _HIRA)
    if style == "kata":
        return _bijective(n, _KATA)
    if style == "alpha_l":
        return _bijective(n, _ALPHA_L)
    if style == "alpha_u":
        return _bijective(n, _ALPHA_U)
    if style == "circled":
        return _circled(n)
    if style == "roman":
        return _roman(n) if 1 <= n < 4000 else str(n)
    if style == "kanji":
        return _kanji(n) if 0 <= n < 10000 else str(n)
    return str(n)


def _expand(pattern: str, path: Path, n: int | None, group: str, opt: RenameOptions) -> str:
    cache: dict = {}

    def size():
        if "size" not in cache:
            cache["size"] = _image_size(path)
        return cache["size"]

    def repl(m: re.Match) -> str:
        key, spec = m.group(1).lower(), m.group(2)
        if key == "name":
            return path.stem
        if key == "n":
            if n is None:        # 番号を付ける範囲の外
                return ""
            w = int(spec) if spec and spec.isdigit() else None
            return format_number(n, opt.num_style, opt.num_pattern, opt.padding, w)
        if key in ("date", "mdate"):
            fmt = spec or "%Y%m%d_%H%M%S"
            if key == "date":
                dt = _cached("date", path, get_date_taken) or datetime.fromtimestamp(path.stat().st_mtime)
            else:
                dt = datetime.fromtimestamp(path.stat().st_mtime)
            try:
                return dt.strftime(fmt)
            except ValueError:
                return ""
        if key == "w":
            return str(size()[0])
        if key == "h":
            return str(size()[1])
        if key == "parent":
            return path.parent.name
        if key == "group":
            return group
        if key == "ext":
            return path.suffix.lstrip(".")
        return m.group(0)

    return _TOKEN.sub(repl, pattern)


def _sanitize(s: str) -> str:
    s = "".join("_" if c in INVALID_CHARS or ord(c) < 32 else c for c in s)
    return s.strip(" .")


def build_plans(files: list[Path], opt: RenameOptions,
                groups: dict[Path, str] | None = None) -> list[Plan]:
    groups = groups or {}
    plans: list[Plan] = []
    counters: dict[str, int] = {}
    seq = opt.start
    flags = 0 if opt.case_sensitive else re.IGNORECASE
    rx = None
    if opt.find and opt.use_regex:
        try:
            rx = re.compile(opt.find, flags)
        except re.error as e:
            rx = e

    for idx, p in enumerate(files, start=1):
        g = groups.get(p, "")
        in_range = idx >= max(1, opt.range_from) and (opt.range_to <= 0 or idx <= opt.range_to)
        n: int | None = None
        if in_range:                   # 範囲外のファイルは番号を消費しない
            if opt.reset_per_group:
                n = counters.get(g, opt.start)
                counters[g] = n + opt.step
            else:
                n = seq
                seq += opt.step

        note = ""
        stem = _expand(opt.pattern or "{name}", p, n, g, opt)
        if opt.remove_first:
            stem = stem[opt.remove_first:]
        if opt.remove_last:
            stem = stem[:-opt.remove_last] if opt.remove_last < len(stem) else ""
        if opt.find:
            if isinstance(rx, re.error):
                note = f"正規表現エラー: {rx}"
            elif rx is not None:
                try:
                    stem = rx.sub(opt.replace, stem)
                except (re.error, IndexError) as e:
                    note = f"置換エラー: {e}"
            else:
                if opt.case_sensitive:
                    stem = stem.replace(opt.find, opt.replace)
                else:
                    stem = re.sub(re.escape(opt.find), lambda _m: opt.replace, stem, flags=re.IGNORECASE)
        if opt.case == "lower":
            stem = stem.lower()
        elif opt.case == "upper":
            stem = stem.upper()
        elif opt.case == "title":
            stem = stem.title()
        if opt.spaces_to is not None:
            stem = re.sub(r"\s+", opt.spaces_to, stem)
        label = ""
        if opt.num_enabled and n is not None:
            label = format_number(n, opt.num_style, opt.num_pattern, opt.padding)
            if opt.num_pos == "replace":
                stem = label
        stem = opt.prefix + stem + opt.suffix
        if label and opt.num_pos == "suffix":
            stem = stem + opt.num_sep + label
        elif label and opt.num_pos == "prefix":
            stem = label + opt.num_sep + stem
        stem = _sanitize(stem)

        ext = p.suffix
        if opt.ext_case == "lower":
            ext = ext.lower()
        elif opt.ext_case == "upper":
            ext = ext.upper()

        new = stem + ext
        plan = Plan(p, new, "ok", note)
        if not stem:
            plan.status, plan.note = "invalid", note or "名前が空になります"
        elif note:
            plan.status = "invalid"
        elif new == p.name:
            plan.status = "unchanged"
        plans.append(plan)

    _mark_conflicts(plans)
    return plans


def _mark_conflicts(plans: list[Plan]) -> None:
    moving = {p.src.name.lower() for p in plans if p.status != "unchanged"}
    seen: dict[str, int] = {}
    for pl in plans:
        if pl.status in ("invalid",):
            continue
        key = pl.new_name.lower()
        seen[key] = seen.get(key, 0) + 1
    for pl in plans:
        if pl.status in ("invalid", "unchanged"):
            continue
        key = pl.new_name.lower()
        if seen.get(key, 0) > 1:
            pl.status, pl.note = "conflict", "新しい名前が重複しています"
        elif pl.dst.exists() and key not in moving:
            pl.status, pl.note = "conflict", "同名のファイルが既に存在します"


def apply_plans(plans: list[Plan]) -> list[tuple[Path, Path]]:
    """名前変更を実行。入れ替え・連番ずらしでも衝突しないよう 2 段階で行う。
    失敗時は元に戻して例外を送出。戻り値は [(元パス, 新パス)]。"""
    todo = [p for p in plans if p.status == "ok"]
    staged: list[tuple[Path, Path, Path]] = []  # (src, tmp, dst)
    try:
        for p in todo:
            tmp = p.src.with_name(f".__ren_{uuid.uuid4().hex}{p.src.suffix}")
            p.src.rename(tmp)
            staged.append((p.src, tmp, p.dst))
        done = []
        for src, tmp, dst in staged:
            tmp.rename(dst)
            done.append((src, dst))
        return done
    except Exception:
        # ロールバック
        for src, tmp, dst in staged:
            if tmp.exists():
                tmp.rename(src)
            elif dst.exists() and not src.exists():
                dst.rename(src)
        raise


def undo_renames(done: list[tuple[Path, Path]]) -> None:
    """apply_plans の結果を取り消す。"""
    plans = [Plan(dst, src.name, "ok") for src, dst in done]
    apply_plans(plans)
