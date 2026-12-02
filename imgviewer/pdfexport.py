"""PDF 書き出し(レイアウト計算・描画)。

ページの配置は mm で計算し、描画時に dpi で px に換算する。同じ描画処理を
プレビュー(QImage)と書き出し(QPdfWriter)の両方で使う。
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter,
                           QPen, QTransform)

from .ops import get_date_taken
from .qtutil import load_qimage
from .rename import _cached, _image_size

# 表示名, QPageSize の ID
PAGE_SIZES = [
    ("A4", QPageSize.PageSizeId.A4),
    ("A3", QPageSize.PageSizeId.A3),
    ("A5", QPageSize.PageSizeId.A5),
    ("B4 (JIS)", QPageSize.PageSizeId.JisB4),
    ("B5 (JIS)", QPageSize.PageSizeId.JisB5),
    ("レター", QPageSize.PageSizeId.Letter),
    ("リーガル", QPageSize.PageSizeId.Legal),
]

TOKEN_HELP = (
    "ページ全体: {title} 文書タイトル  {section} 見出し(グループ名/フォルダ名)\n"
    "  {page} ページ番号  {pages} 総ページ数  {count} そのグループの枚数  {total} 全枚数  {groups} グループ数\n"
    "  {today} / {today:%Y年%m月%d日} 今日の日付  {folder} フォルダ名  {path} フォルダのパス\n"
    "画像ごと(キャプション): {name} ファイル名(拡張子なし)  {file} ファイル名  {ext} 拡張子\n"
    "  {n} 通し番号  {gn} グループ内の番号  {group} グループ名  {parent} フォルダ名\n"
    "  {date} / {date:%Y/%m/%d} 撮影日(EXIF、無ければ更新日)  {mdate} 更新日\n"
    "  {w} {h} 幅・高さ(px)  {size} ファイルサイズ  {camera} カメラ機種\n"
    "キャプションに \\n と書くと改行します。"
)

_TOKEN = re.compile(r"\{(\w+)(?::([^{}]*))?\}")
MM_PER_PT = 25.4 / 72
MARK_AREA_MM = 15.0      # トンボありのとき仕上がりの外側に足す幅
BLEED_MM = 3.0           # 塗り足し


@dataclass
class PdfOptions:
    # 用紙
    page_size: str = "A4"
    landscape: bool = False
    margin_mm: float = 12.0
    # 配置
    cols: int = 2
    rows: int = 3
    gap_mm: float = 5.0
    fit: str = "fit"                 # fit = 全体を収める / fill = 枠いっぱいに切り抜く
    auto_rotate: bool = False        # 枠と向きが違う画像を 90° 回す
    border: bool = False
    # グループの区切りと見出し
    group_break: bool = True         # グループごとに改ページ
    heading_on: bool = True
    heading: str = "{section}"
    heading_sub: str = "{count} 枚    {path}"
    heading_align: str = "left"      # left / center / right
    heading_pt: float = 14.0
    heading_every_page: bool = False
    heading_color: bool = True       # グループ色の帯
    # キャプション
    caption_on: bool = True
    caption: str = "{name}"
    caption_pos: str = "below"       # below / above
    caption_align: str = "center"
    caption_pt: float = 8.0
    # ヘッダー・フッター(左・中央・右)
    header_l: str = "{title}"
    header_c: str = ""
    header_r: str = "{today}"
    footer_l: str = ""
    footer_c: str = "{page} / {pages}"
    footer_r: str = ""
    hf_pt: float = 8.0
    hf_line: bool = True
    # 表紙・目次・しおり
    cover_on: bool = False
    cover_title: str = "{title}"
    cover_sub: str = ""
    cover_note: str = "{total} 枚\\n{today:%Y年%m月%d日}"
    cover_image: bool = True         # 1 枚目の画像を表紙に載せる
    toc_on: bool = False
    toc_title: str = "目次"
    toc_pt: float = 11.0
    bookmarks: bool = True           # PDF のしおり(グループごと)と目次のリンク
    # 画像
    dpi: int = 200                   # 画像を埋め込む解像度
    gray: bool = False               # 画像をグレースケールにする
    edit: str = ""                   # "" = 反映しない / "@current" = 編集タブの設定 / それ以外 = 編集プリセット名
    # 透かし
    wm_text: str = ""
    wm_pt: float = 60.0
    wm_opacity: int = 12             # %
    wm_angle: int = 35               # 度(反時計回り)
    wm_color: str = "#808080"
    wm_tile: bool = False            # 敷き詰める
    wm_cover: bool = True            # 表紙・目次にも入れる
    # 製本・印刷
    duplex: bool = False             # 両面(見開き): 偶数ページはとじしろ・ヘッダー/フッターの左右を入れ替える
    gutter_mm: float = 0.0           # とじしろ(とじる側に足す余白)
    odd_start: bool = True           # 両面のとき、目次・各グループを奇数(右)ページから始める
    crop_marks: bool = False         # トンボを付ける(用紙の外側に印刷用の余白を足す)
    # 比較
    compare: bool = False            # 編集前と編集後を並べる
    compare_before: str = "編集前"
    compare_after: str = "編集後"
    # 文書
    title: str = ""
    font: str = ""
    open_after: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "PdfOptions":
        o = cls()
        if not isinstance(d, dict):
            return o
        for f in fields(cls):
            if f.name in d:
                v = d[f.name]
                try:
                    cur = getattr(o, f.name)
                    v = type(cur)(v) if not isinstance(cur, bool) else (v in (True, "true", "1", 1))
                    setattr(o, f.name, v)
                except (TypeError, ValueError):
                    pass
        return o


@dataclass
class Section:
    """PDF 内の 1 まとまり(グループ、または選択画像・フォルダ)。"""
    title: str
    paths: list[Path]
    group: str = ""
    color: str = ""
    group_of: object = None      # 画像ごとのグループ名を返す関数(選択・フォルダ出力用)


@dataclass
class Item:
    path: Path
    section: Section
    index: int          # 通し番号(1〜)
    gindex: int         # セクション内の番号(1〜)


@dataclass
class TocEntry:
    title: str
    color: str
    count: int
    page: int           # 開始ページ(1〜)


@dataclass
class Page:
    section: Section
    items: list[Item]
    show_heading: bool = False
    number: int = 0
    kind: str = "body"                  # body / cover / toc
    toc: list[TocEntry] = field(default_factory=list)
    doc_title: str = ""
    nsec: int = 0                       # グループ(セクション)の数


# ====================================================================== ページ分割
def page_size_mm(o: PdfOptions) -> tuple[float, float]:
    pid = dict(PAGE_SIZES).get(o.page_size, QPageSize.PageSizeId.A4)
    s = QPageSize(pid).size(QPageSize.Unit.Millimeter)
    w, h = s.width(), s.height()
    return (max(w, h), min(w, h)) if o.landscape else (min(w, h), max(w, h))


def paginate(sections: list[Section], o: PdfOptions) -> list[Page]:
    per = max(1, o.cols) * max(1, o.rows)
    secs = [s for s in sections if s.paths]
    pages: list[Page] = []
    n = 0
    if o.group_break:
        for s in secs:
            items = []
            for i, p in enumerate(s.paths, start=1):
                n += 1
                items.append(Item(p, s, n, i))
            for i in range(0, len(items), per):
                pages.append(Page(s, items[i:i + per],
                                  show_heading=o.heading_on and (i == 0 or o.heading_every_page)))
    else:
        items = []
        for s in secs:
            for i, p in enumerate(s.paths, start=1):
                n += 1
                items.append(Item(p, s, n, i))
        for i in range(0, len(items), per):
            chunk = items[i:i + per]
            pages.append(Page(chunk[0].section, chunk, show_heading=False))
    for i, pg in enumerate(pages, start=1):
        pg.number = i
    return pages


def document_title(sections: list[Section], o: PdfOptions) -> str:
    secs = [s for s in sections if s.paths]
    if o.title:
        return o.title
    return secs[0].title if len(secs) == 1 else "画像一覧"


def _hf_present(o: PdfOptions) -> tuple[bool, bool]:
    return any((o.header_l, o.header_c, o.header_r)), any((o.footer_l, o.footer_c, o.footer_r))


def toc_rows_per_page(o: PdfOptions) -> int:
    _pw, ph = page_size_mm(o)
    h = ph - 2 * o.margin_mm
    lh = Renderer.line_mm(o.hf_pt) + 2.5
    head, foot = _hf_present(o)
    h -= (lh if head else 0) + (lh if foot else 0)
    h -= Renderer.line_mm(o.toc_pt * 1.6) + 5
    return max(1, int(h // Renderer.toc_row_mm(o)))


def build_document(sections: list[Section], o: PdfOptions) -> list[Page]:
    """表紙・目次・本文のページを並べる。ページ番号は表紙から数える(PDF ビューアの番号と一致)。"""
    body = paginate(sections, o)
    if not body:
        return []
    secs = [s for s in sections if s.paths]
    front: list[Page] = []
    if o.cover_on:
        front.append(Page(secs[0], [], kind="cover"))
    tocs: list[Page] = []
    if o.toc_on:
        per = toc_rows_per_page(o)
        tocs = [Page(secs[0], [], kind="toc") for _ in range(math.ceil(len(secs) / per))]
    pages: list[Page] = []

    def push(pg: Page, odd: bool = False):
        # 両面印刷で「奇数ページから始める」とき、偶数ページになりそうなら白紙を挟む
        if odd and o.duplex and o.odd_start and len(pages) % 2 == 1:
            pages.append(Page(secs[0], [], kind="blank"))
        pages.append(pg)

    for pg in front:
        push(pg)
    for j, pg in enumerate(tocs):
        push(pg, odd=j == 0)
    for pg in body:
        push(pg, odd=o.group_break and bool(pg.items) and pg.items[0].gindex == 1)
    starts: dict[int, int] = {}
    for i, pg in enumerate(pages):
        for it in pg.items:
            starts.setdefault(id(it.section), i + 1)
    entries = [TocEntry(s.title, s.color, len(s.paths), starts[id(s)]) for s in secs]
    if tocs:
        per = toc_rows_per_page(o)
        for i, tp in enumerate(tocs):
            tp.toc = entries[i * per:(i + 1) * per]
    title = document_title(sections, o)
    for i, pg in enumerate(pages, start=1):
        pg.number = i
        pg.doc_title = title
        pg.nsec = len(secs)
    return pages


def section_starts(pages: list[Page]) -> list[tuple[str, int]]:
    """しおり用: (グループ名, 開始ページの 0 始まり番号)。"""
    out, seen = [], set()
    for i, pg in enumerate(pages):
        for it in pg.items:
            if id(it.section) not in seen:
                seen.add(id(it.section))
                out.append((it.section.title, i))
    return out


# ====================================================================== 画像の読み込み
def make_loader(edit=None, gray: bool = False):
    """編集(EditParams)・グレースケールを反映して読み込む関数を返す。元ファイルは変更しない。"""
    if (edit is None or edit.is_identity()) and not gray:
        return lambda path, max_px: load_qimage(path, max_px)

    def load(path: Path, max_px: int) -> QImage:
        from PIL import Image, ImageOps
        from .ops import apply_edits
        from .qtutil import pil_to_qimage
        with Image.open(path) as im:
            if im.format == "JPEG":
                im.draft("RGB", (max_px * 2, max_px * 2))
            try:
                im = ImageOps.exif_transpose(im)
            except Exception:
                pass
            im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            im.load()
            if edit is not None and not edit.is_identity():
                im = apply_edits(im, edit, resize=False)
            if gray:
                im = im.convert("LA").convert("RGBA") if "A" in im.getbands() else im.convert("L").convert("RGB")
            return pil_to_qimage(im)
    return load


# ====================================================================== 書式トークン
def _camera(path: Path) -> str:
    def read(p):
        try:
            from PIL import Image
            with Image.open(p) as im:
                ex = im.getexif()
                make, model = str(ex.get(0x010F, "")).strip(), str(ex.get(0x0110, "")).strip()
                if make and model.lower().startswith(make.lower()):
                    return model
                return " ".join(x for x in (make, model) if x)
        except Exception:
            return ""
    return _cached("camera", path, read)


def _human_size(n: int) -> str:
    if n >= 1048576:
        return f"{n / 1048576:.1f} MB"
    return f"{max(1, round(n / 1024))} KB"


def _common_folder(paths: list[Path]) -> Path | None:
    parents = {p.parent for p in paths}
    return next(iter(parents)) if len(parents) == 1 else None


def expand(template: str, ctx: dict, item: Item | None = None) -> str:
    """書式トークンを展開する。未知のトークンはそのまま残す。"""
    if not template:
        return ""
    path = item.path if item else None

    def date_fmt(dt: datetime, spec: str | None, default: str) -> str:
        try:
            return dt.strftime(spec or default)
        except ValueError:
            return ""

    def repl(m: re.Match) -> str:
        key, spec = m.group(1).lower(), m.group(2)
        if key in ctx and key not in ("today",):
            return str(ctx[key])
        if key == "today":
            return date_fmt(ctx.get("_now") or datetime.now(), spec, "%Y/%m/%d")
        if path is None:
            return ""
        try:
            if key == "name":
                return path.stem
            if key == "file":
                return path.name
            if key == "ext":
                return path.suffix.lstrip(".")
            if key == "n":
                return str(item.index).zfill(int(spec)) if spec and spec.isdigit() else str(item.index)
            if key == "gn":
                return str(item.gindex).zfill(int(spec)) if spec and spec.isdigit() else str(item.gindex)
            if key == "group":
                if item.section.group:
                    return item.section.group
                return (item.section.group_of(path) or "") if item.section.group_of else ""
            if key == "parent":
                return path.parent.name
            if key == "date":
                dt = _cached("date", path, get_date_taken) or datetime.fromtimestamp(path.stat().st_mtime)
                return date_fmt(dt, spec, "%Y/%m/%d %H:%M")
            if key == "mdate":
                return date_fmt(datetime.fromtimestamp(path.stat().st_mtime), spec, "%Y/%m/%d %H:%M")
            if key == "w":
                return str(_image_size(path)[0])
            if key == "h":
                return str(_image_size(path)[1])
            if key == "size":
                return _human_size(path.stat().st_size)
            if key == "camera":
                return _camera(path)
        except OSError:
            return ""
        return m.group(0)

    return _TOKEN.sub(repl, template)


def page_context(page: Page, pages_total: int, o: PdfOptions, total: int, now: datetime | None = None) -> dict:
    s = page.section
    folder = _common_folder(s.paths)
    return {
        "title": (o.title or s.title) if page.kind == "body" else (page.doc_title or o.title or s.title),
        "groups": page.nsec,
        "section": s.title,
        "page": page.number,
        "pages": pages_total,
        "count": len(s.paths),
        "total": total,
        "folder": folder.name if folder else "",
        "path": str(folder) if folder else "",
        "_now": now or datetime.now(),
    }


# ====================================================================== 描画
class Renderer:
    """1 ページ分を QPainter に描く。単位は mm で、dpi に応じて px に換算する。"""

    TEXT = QColor("#222222")
    MUTED = QColor("#666666")
    LINE = QColor("#bbbbbb")

    def __init__(self, o: PdfOptions, dpi: float, loader=None, base_loader=None, img_dpi: float | None = None,
                 marks: bool | None = None):
        self.o = o
        self.dpi = dpi
        self.k = dpi / 25.4                     # px / mm
        self.loader = loader or (lambda path, max_px: load_qimage(path, max_px))
        self.base_loader = base_loader          # 比較表示の「編集前」用(None なら比較しない)
        self.img_scale = min(1.0, (img_dpi or dpi) / dpi)   # 画像は img_dpi を上限に読み込む
        self.pw, self.ph = page_size_mm(o)
        self.marks = o.crop_marks if marks is None else marks
        self.off = MARK_AREA_MM if self.marks else 0.0      # トンボ用に用紙の外側へ足す幅

    @property
    def sheet_mm(self) -> tuple[float, float]:
        """出力する用紙の大きさ(トンボありなら仕上がりより大きい)。"""
        return self.pw + 2 * self.off, self.ph + 2 * self.off

    def inner_left(self, page: Page) -> bool:
        """とじしろが左側に付くページか(両面なら奇数ページ=右ページ)。"""
        return not self.o.duplex or page.number % 2 == 1

    # --- 単位
    def r(self, x, y, w, h) -> QRectF:
        k = self.k
        return QRectF(x * k, y * k, w * k, h * k)

    def font(self, pt: float, bold: bool = False) -> QFont:
        f = QFont(self.o.font) if self.o.font else QFont()
        f.setPixelSize(max(1, round(pt * self.dpi / 72)))
        f.setBold(bold)
        return f

    @staticmethod
    def line_mm(pt: float) -> float:
        return pt * MM_PER_PT * 1.35

    @staticmethod
    def toc_row_mm(o: PdfOptions) -> float:
        return Renderer.line_mm(o.toc_pt) * 1.5

    @staticmethod
    def _align(a: str):
        return {"left": Qt.AlignmentFlag.AlignLeft, "right": Qt.AlignmentFlag.AlignRight}.get(
            a, Qt.AlignmentFlag.AlignHCenter)

    def text(self, p: QPainter, rect: QRectF, s: str, font: QFont, color: QColor, align: str,
             elide=Qt.TextElideMode.ElideRight):
        if not s:
            return
        p.setFont(font)
        p.setPen(color)
        s = QFontMetricsF(font).elidedText(s, elide, rect.width())
        p.drawText(rect, self._align(align) | Qt.AlignmentFlag.AlignVCenter, s)

    # --- 領域の計算(テストからも使う)
    def regions(self, page: Page, ctx: dict) -> dict:
        o = self.o
        m = o.margin_mm
        g = max(0.0, o.gutter_mm)
        x, y, w, h = m + (g if self.inner_left(page) else 0.0), m, self.pw - 2 * m - g, self.ph - 2 * m
        out = {"cells": []}
        if page.kind in ("cover", "blank"):    # 表紙・白紙にはヘッダー・フッターを付けない
            out["body"] = (x, y, w, h)
            return out
        head = [expand(t, ctx) for t in (o.header_l, o.header_c, o.header_r)]
        foot = [expand(t, ctx) for t in (o.footer_l, o.footer_c, o.footer_r)]
        if o.duplex and page.number % 2 == 0:  # 見開きの左ページは左右を入れ替えて外側にそろえる
            head.reverse()
            foot.reverse()
        lh = self.line_mm(o.hf_pt)
        if any(head):
            out["header"] = (x, y, w, lh, head)
            y += lh + 2.5
            h -= lh + 2.5
        if any(foot):
            out["footer"] = (x, y + h - lh, w, lh, foot)
            h -= lh + 2.5
        out["body"] = (x, y, w, h)
        if page.kind == "toc":
            th = self.line_mm(o.toc_pt * 1.6)
            out["toc_title"] = (x, y, w, th)
            ry, rh = y + th + 5, self.toc_row_mm(o)
            out["toc"] = [(e, (x, ry + i * rh, w, rh)) for i, e in enumerate(page.toc)]
            return out
        if page.show_heading:
            main = expand(o.heading, ctx)
            sub = expand(o.heading_sub, ctx)
            if main or sub:
                hh = (self.line_mm(o.heading_pt) if main else 0) + (self.line_mm(o.heading_pt * 0.6) if sub else 0)
                out["heading"] = (x, y, w, hh, main, sub)
                y += hh + 3
                h -= hh + 3
        cols, rows = max(1, o.cols), max(1, o.rows)
        cw = (w - (cols - 1) * o.gap_mm) / cols
        ch = (h - (rows - 1) * o.gap_mm) / rows
        cells = []
        for i in range(min(len(page.items), cols * rows)):
            r, c = divmod(i, cols)
            cells.append((x + c * (cw + o.gap_mm), y + r * (ch + o.gap_mm), max(1.0, cw), max(1.0, ch)))
        out["cells"] = cells
        return out

    def caption_lines(self) -> list[str]:
        return self.o.caption.split("\\n") if self.o.caption_on and self.o.caption else []

    # --- 描画
    def draw(self, p: QPainter, page: Page, ctx: dict):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if self.marks:
            self.draw_crop_marks(p)
        p.save()
        p.translate(self.off * self.k, self.off * self.k)
        if self.marks:
            p.setClipRect(self.r(0, 0, self.pw, self.ph))
        try:
            if page.kind != "blank":
                self._draw_page(p, page, ctx)
        finally:
            p.restore()

    def draw_crop_marks(self, p: QPainter):
        """日本式のトンボ(角トンボ=仕上がり線と塗り足し線の二重線、センタートンボ)。"""
        k, off, b = self.k, self.off, BLEED_MM
        pen = QPen(QColor("black"), max(1.0, 0.1 * k))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        L = QPointF

        def line(x1, y1, x2, y2):
            p.drawLine(L(x1 * k, y1 * k), L(x2 * k, y2 * k))

        x0, y0, x1, y1 = off, off, off + self.pw, off + self.ph
        for cx, sx in ((x0, -1), (x1, 1)):
            for cy, sy in ((y0, -1), (y1, 1)):
                # 横線(仕上がり位置と塗り足し位置)
                for yy in (cy, cy + sy * b):
                    line(cx + sx * b, yy, cx + sx * (off - 1), yy)
                # 縦線
                for xx in (cx, cx + sx * b):
                    line(xx, cy + sy * b, xx, cy + sy * (off - 1))
        mx, my = off + self.pw / 2, off + self.ph / 2
        c = 5.0
        for yy, s in ((y0, -1), (y1, 1)):              # 上下のセンタートンボ
            line(mx, yy + s * b, mx, yy + s * (off - 1))
            line(mx - c, yy + s * (b + 3), mx + c, yy + s * (b + 3))
        for xx, s in ((x0, -1), (x1, 1)):              # 左右のセンタートンボ
            line(xx + s * b, my, xx + s * (off - 1), my)
            line(xx + s * (b + 3), my - c, xx + s * (b + 3), my + c)

    def _draw_page(self, p: QPainter, page: Page, ctx: dict):
        o = self.o
        reg = self.regions(page, ctx)
        hf = self.font(o.hf_pt)
        k = self.k
        if page.kind == "cover":
            self.draw_cover(p, page, ctx, reg["body"])
        elif page.kind == "toc":
            self.draw_toc(p, reg)

        for key in ("header", "footer"):
            if key not in reg:
                continue
            x, y, w, h, texts = reg[key]
            for s, a in zip(texts, ("left", "center", "right")):
                self.text(p, self.r(x, y, w, h), s, hf, self.MUTED, a)
            if o.hf_line:
                ly = (y + h + 1.2) if key == "header" else (y - 1.2)
                p.setPen(QPen(self.LINE, max(1.0, 0.2 * k)))
                p.drawLine(QPointF(x * k, ly * k), QPointF((x + w) * k, ly * k))

        if "heading" in reg:
            x, y, w, h, main, sub = reg["heading"]
            col = page.section.color
            if o.heading_color and col:
                p.fillRect(self.r(x, y, 1.6, h), QColor(col))
                if o.heading_align == "left":
                    x, w = x + 3.5, w - 3.5
            lm = self.line_mm(o.heading_pt) if main else 0
            self.text(p, self.r(x, y, w, lm), main, self.font(o.heading_pt, True), self.TEXT, o.heading_align)
            if sub:
                self.text(p, self.r(x, y + lm, w, h - lm), sub, self.font(o.heading_pt * 0.6), self.MUTED,
                          o.heading_align, Qt.TextElideMode.ElideMiddle)

        lines = self.caption_lines()
        cap_font = self.font(o.caption_pt)
        cl = self.line_mm(o.caption_pt)
        cap_h = (len(lines) * cl + 1.0) if lines else 0.0
        for item, (x, y, w, h) in zip(page.items, reg["cells"]):
            iy = y + cap_h if (lines and o.caption_pos == "above") else y
            ih = max(1.0, h - cap_h)
            if o.compare and self.base_loader is not None:
                self.draw_compare(p, item.path, x, iy, w, ih)
            else:
                self.draw_image(p, item.path, self.r(x, iy, w, ih))
            if lines:
                cy = y if o.caption_pos == "above" else y + ih + 1.0
                for j, t in enumerate(lines):
                    self.text(p, self.r(x, cy + j * cl, w, cl), expand(t, ctx, item), cap_font, self.TEXT,
                              o.caption_align, Qt.TextElideMode.ElideMiddle)
        if o.wm_text and (page.kind == "body" or o.wm_cover):
            self.draw_watermark(p, expand(o.wm_text, ctx))

    def compare_rects(self, x, y, w, h) -> list[tuple]:
        """比較表示: セルを 2 つに分けた (画像の矩形, ラベルの矩形) mm。横長のセルは左右、縦長は上下。"""
        o = self.o
        lh = self.line_mm(o.caption_pt * 0.9) if (o.compare_before or o.compare_after) else 0.0
        gap = 2.0
        if w >= h:
            hw = (w - gap) / 2
            halves = [(x, y, hw, h), (x + hw + gap, y, hw, h)]
        else:
            hh = (h - gap) / 2
            halves = [(x, y, w, hh), (x, y + hh + gap, w, hh)]
        return [((hx, hy, hw, max(1.0, hh - lh)), (hx, hy + hh - lh, hw, lh)) for hx, hy, hw, hh in halves]

    def draw_compare(self, p: QPainter, path: Path, x, y, w, h):
        o = self.o
        f = self.font(o.caption_pt * 0.9)
        for (img_r, lab_r), loader, label in zip(self.compare_rects(x, y, w, h),
                                                (self.base_loader, self.loader),
                                                (o.compare_before, o.compare_after)):
            dst = self.draw_image(p, path, self.r(*img_r), rotate=True, loader=loader)
            if label and lab_r[3] > 0:            # ラベルは描いた画像のすぐ下に置く
                k = self.k
                self.text(p, QRectF(dst.x(), dst.bottom() + 0.3 * k, dst.width(), lab_r[3] * k), label, f,
                          self.MUTED, "center")

    def draw_cover(self, p: QPainter, page: Page, ctx: dict, body):
        o = self.o
        x, y, w, h = body
        title, sub = expand(o.cover_title, ctx), expand(o.cover_sub, ctx)
        notes = [expand(t, ctx) for t in o.cover_note.split("\\n")] if o.cover_note else []
        first = page.section.paths[0] if page.section.paths else None
        show_img = o.cover_image and first is not None
        tl, sl, nl = self.line_mm(28), self.line_mm(14), self.line_mm(10)
        ty = y + h * (0.10 if show_img else 0.34)
        col = page.section.color if page.nsec == 1 else ""
        if title:
            self.text(p, self.r(x, ty, w, tl), title, self.font(28, True), self.TEXT, "center")
            if col:
                p.fillRect(self.r(x + w / 2 - 15, ty + tl + 1.5, 30, 1.2), QColor(col))
            ty += tl + 5
        if sub:
            self.text(p, self.r(x, ty, w, sl), sub, self.font(14), self.MUTED, "center")
            ty += sl
        if show_img:
            ny = y + h - len(notes) * nl - h * 0.05
            top = ty + 10
            bw = w * 0.8
            self.draw_image(p, first, self.r(x + (w - bw) / 2, top, bw, max(10.0, ny - 10 - top)), rotate=False)
        else:
            ny = ty + 18
        for i, t in enumerate(notes):
            self.text(p, self.r(x, ny + i * nl, w, nl), t, self.font(10), self.MUTED, "center")

    def draw_toc(self, p: QPainter, reg: dict):
        o = self.o
        k = self.k
        x, y, w, h = reg["toc_title"]
        self.text(p, self.r(x, y, w, h), o.toc_title, self.font(o.toc_pt * 1.6, True), self.TEXT, "left")
        p.setPen(QPen(self.LINE, max(1.0, 0.2 * k)))
        p.drawLine(QPointF(x * k, (y + h + 2) * k), QPointF((x + w) * k, (y + h + 2) * k))
        f, small = self.font(o.toc_pt), self.font(o.toc_pt * 0.8)
        fm = QFontMetricsF(f)
        for e, (ex, ey, ew, eh) in reg["toc"]:
            tx = ex
            if e.color:
                d = self.line_mm(o.toc_pt) * 0.45
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(e.color))
                p.drawEllipse(self.r(ex, ey + (eh - d) / 2, d, d))
                p.setBrush(Qt.BrushStyle.NoBrush)
                tx += d + 2.5
            num_w = 14.0
            cnt = f"{e.count} 枚"
            cnt_w = QFontMetricsF(small).horizontalAdvance(cnt) / k + 4
            name_w = max(1.0, ex + ew - num_w - cnt_w - tx)
            title = fm.elidedText(e.title or "(無題)", Qt.TextElideMode.ElideRight, name_w * k)
            self.text(p, self.r(tx, ey, name_w, eh), title, f, self.TEXT, "left")
            lx0, lx1 = tx + fm.horizontalAdvance(title) / k + 2, ex + ew - num_w - cnt_w - 1
            if lx1 > lx0:                      # 点線のリーダー
                pen = QPen(self.LINE, max(1.0, 0.3 * k))
                pen.setStyle(Qt.PenStyle.DotLine)
                p.setPen(pen)
                ly = (ey + eh * 0.68) * k
                p.drawLine(QPointF(lx0 * k, ly), QPointF(lx1 * k, ly))
            self.text(p, self.r(ex + ew - num_w - cnt_w, ey, cnt_w, eh), cnt, small, self.MUTED, "right")
            self.text(p, self.r(ex + ew - num_w, ey, num_w, eh), str(e.page), f, self.TEXT, "right")

    def draw_watermark(self, p: QPainter, text: str):
        o = self.o
        if not text:
            return
        p.save()
        p.setOpacity(max(0.0, min(1.0, o.wm_opacity / 100)))
        f = self.font(o.wm_pt, True)
        p.setFont(f)
        p.setPen(QColor(o.wm_color or "#808080"))
        fm = QFontMetricsF(f)
        tw, th = fm.horizontalAdvance(text), fm.height()
        cx, cy = self.pw * self.k / 2, self.ph * self.k / 2
        p.translate(cx, cy)
        p.rotate(-o.wm_angle)
        if o.wm_tile:
            sx, sy = tw * 1.5 + th, th * 3.0
            reach = math.hypot(cx, cy) * 1.05
            ny, nx = int(reach // sy) + 1, int(reach // sx) + 1
            for j in range(-ny, ny + 1):
                off = sx / 2 if j % 2 else 0
                for i in range(-nx - 1, nx + 1):
                    p.drawText(QPointF(i * sx + off - tw / 2, j * sy + th / 3), text)
        else:
            p.drawText(QPointF(-tw / 2, th / 3), text)
        p.restore()

    def draw_image(self, p: QPainter, path: Path, rect: QRectF, rotate: bool = True, loader=None):
        o = self.o
        max_px = int(math.ceil(max(rect.width(), rect.height()) * self.img_scale))
        try:
            img = (loader or self.loader)(path, max(16, max_px))
        except Exception:
            img = QImage()
        if img.isNull():
            p.setPen(QPen(self.LINE, 1))
            p.drawRect(rect)
            self.text(p, rect, "読み込めません", self.font(self.o.caption_pt), self.MUTED, "center")
            return rect
        if img.hasAlphaChannel():             # 透過部分は白にして JPEG 圧縮できる形にする
            flat = QImage(img.size(), QImage.Format.Format_RGB32)
            flat.fill(QColor("white"))
            q = QPainter(flat)
            q.drawImage(0, 0, img)
            q.end()
            img = flat
        iw, ih = img.width(), img.height()
        if rotate and o.auto_rotate and iw != ih and (iw > ih) != (rect.width() > rect.height()):
            img = img.transformed(QTransform().rotate(90))
            iw, ih = ih, iw
        if o.fit == "fill":
            s = max(rect.width() / iw, rect.height() / ih)
            sw, sh = rect.width() / s, rect.height() / s
            src = QRectF((iw - sw) / 2, (ih - sh) / 2, sw, sh)
            dst = rect
        else:
            s = min(rect.width() / iw, rect.height() / ih)
            dw, dh = iw * s, ih * s
            dst = QRectF(rect.x() + (rect.width() - dw) / 2, rect.y() + (rect.height() - dh) / 2, dw, dh)
            src = QRectF(0, 0, iw, ih)
        p.drawImage(dst, img, src)
        if o.border:
            p.setPen(QPen(self.LINE, max(1.0, 0.15 * self.k)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(dst)
        return dst


def render_preview(page: Page, pages_total: int, o: PdfOptions, total: int, dpi: float = 60,
                   loader=None, base_loader=None) -> QImage:
    rd = Renderer(o, dpi, loader, base_loader)
    sw, sh = rd.sheet_mm
    img = QImage(max(1, round(sw * rd.k)), max(1, round(sh * rd.k)), QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    rd.draw(p, page, page_context(page, pages_total, o, total))
    p.end()
    return img


def _paint_pages(device, new_page, pages: list[Page], rd: Renderer, o: PdfOptions, total: int,
                 indices: list[int], progress=None):
    """pages のうち indices のページを device に描く。中断されたら None、終われば目次リンクの一覧を返す。"""
    now = datetime.now()
    links: list[tuple[int, tuple, int]] = []       # (目次のページ, 矩形 mm, 飛び先ページ 0 始まり)
    p = QPainter(device)
    if not p.isActive():
        raise RuntimeError("出力先を開けませんでした")
    try:
        for n, i in enumerate(indices):
            if progress and progress(n, len(indices)) is False:
                return None
            if n:
                new_page()
            pg = pages[i]
            ctx = page_context(pg, len(pages), o, total, now)
            rd.draw(p, pg, ctx)
            if pg.kind == "toc":
                links += [(i, (x + rd.off, y + rd.off, w, h), e.page - 1)
                          for e, (x, y, w, h) in rd.regions(pg, ctx)["toc"]]
    finally:
        p.end()
    return links


def export_pdf(path: Path, sections: list[Section], o: PdfOptions, progress=None, loader=None,
               base_loader=None) -> int:
    """PDF を書き出してページ数を返す。progress(i, n) が False を返すと中断(途中のファイルは削除)。"""
    pages = build_document(sections, o)
    if not pages:
        raise ValueError("書き出す画像がありません")
    path = Path(path)
    total = sum(len(s.paths) for s in sections)
    rd = Renderer(o, o.dpi, loader, base_loader)
    sw, sh = rd.sheet_mm
    w = QPdfWriter(str(path))
    w.setResolution(int(o.dpi))
    w.setCreator("Image Viewer")
    w.setTitle(pages[0].doc_title)
    w.setPageLayout(QPageLayout(QPageSize(QSizeF(sw, sh), QPageSize.Unit.Millimeter, "",
                                          QPageSize.SizeMatchPolicy.ExactMatch),
                                QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0)))
    links = _paint_pages(w, w.newPage, pages, rd, o, total, list(range(len(pages))), progress)
    del w                                          # ファイルを閉じる
    if links is None:
        try:
            path.unlink()
        except OSError:
            pass
        return 0
    if o.bookmarks:
        add_outline(path, pages, links, sh)
    if progress:
        progress(len(pages), len(pages))
    return len(pages)


def setup_printer(printer, o: PdfOptions) -> None:
    """プリンターに用紙・向き・両面を設定する(印刷ダイアログを開く前に呼ぶ)。"""
    from PySide6.QtPrintSupport import QPrinter
    pid = dict(PAGE_SIZES).get(o.page_size, QPageSize.PageSizeId.A4)
    printer.setFullPage(True)
    printer.setPageLayout(QPageLayout(QPageSize(pid),
                                      QPageLayout.Orientation.Landscape if o.landscape
                                      else QPageLayout.Orientation.Portrait,
                                      QMarginsF(0, 0, 0, 0)))
    printer.setDuplex(QPrinter.DuplexMode.DuplexLongSide if o.duplex else QPrinter.DuplexMode.DuplexNone)
    printer.setDocName(o.title or "Image Viewer")


def print_document(printer, sections: list[Section], o: PdfOptions, progress=None, loader=None,
                   base_loader=None) -> int:
    """プリンターへ直接印刷して印刷したページ数を返す(トンボは付けない)。中断なら 0。"""
    from PySide6.QtPrintSupport import QPrinter
    pages = build_document(sections, o)
    if not pages:
        raise ValueError("印刷する画像がありません")
    total = sum(len(s.paths) for s in sections)
    indices = list(range(len(pages)))
    if printer.printRange() == QPrinter.PrintRange.PageRange and printer.fromPage() > 0:
        lo, hi = printer.fromPage(), printer.toPage() or len(pages)
        indices = [i for i in indices if lo - 1 <= i <= hi - 1]
    if not indices:
        return 0
    dpi = printer.resolution()
    rd = Renderer(o, dpi, loader, base_loader, img_dpi=max(o.dpi, 150), marks=False)
    links = _paint_pages(printer, printer.newPage, pages, rd, o, total, indices, progress)
    if links is None:
        return 0
    if progress:
        progress(len(indices), len(indices))
    return len(indices)


def add_outline(path: Path, pages: list[Page], links, page_h_mm: float) -> bool:
    """pypdf でしおり(表紙・目次・グループ)と目次のリンクを付ける。pypdf が無ければ何もしない。"""
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.annotations import Link
    except ImportError:
        return False
    pt = 72 / 25.4
    tmp = path.with_name(path.name + ".tmp")
    try:
        wr = PdfWriter(clone_from=PdfReader(str(path)))
        kinds = [pg.kind for pg in pages]
        if "cover" in kinds:
            wr.add_outline_item("表紙", kinds.index("cover"))
        if "toc" in kinds:
            wr.add_outline_item("目次", kinds.index("toc"))
        for title, idx in section_starts(pages):
            wr.add_outline_item(title or "(無題)", idx)
        for page_i, (x, y, w, h), target in links:
            rect = (x * pt, (page_h_mm - y - h) * pt, (x + w) * pt, (page_h_mm - y) * pt)
            wr.add_annotation(page_number=page_i, annotation=Link(rect=rect, target_page_index=target))
        wr.page_mode = "/UseOutlines"
        with open(tmp, "wb") as f:
            wr.write(f)
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
