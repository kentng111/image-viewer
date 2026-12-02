"""PDF 書き出しのテスト(オフスクリーン)。 python tests/test_pdf.py [プレビュー画像の出力先]"""
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from imgviewer.ops import EditParams
from imgviewer.pdfexport import (Item, PdfOptions, Renderer, Section, build_document, document_title, expand,
                                 export_pdf, make_loader, page_context, toc_rows_per_page,
                                 page_size_mm, paginate, render_preview)


def make(d: Path, n: int, prefix: str):
    out = []
    for i in range(n):
        w, h = ((640, 480), (480, 640), (500, 500))[i % 3]
        im = Image.new("RGBA" if i % 4 == 3 else "RGB", (w, h), (60 + i * 20 % 180, 120, 200))
        ImageDraw.Draw(im).ellipse((40, 40, w - 40, h - 40), fill=(240, 200, 40))
        p = d / f"{prefix}_{i + 1:02d}.png"
        im.save(p)
        out.append(p)
    return out


def test_pdf(out_dir: Path | None = None):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        a, b = make(d, 7, "a"), make(d, 3, "b")
        secs = [Section("風景", a, group="風景", color="#57ab5a"), Section("人物", b, group="人物", color="#e5534b")]

        # ---- ページ分割
        o = PdfOptions(cols=2, rows=2)
        pages = paginate(secs, o)
        assert [len(p.items) for p in pages] == [4, 3, 3], [len(p.items) for p in pages]
        assert [p.show_heading for p in pages] == [True, False, True]
        assert pages[2].items[0].index == 8 and pages[2].items[0].gindex == 1
        o2 = replace(o, group_break=False)
        assert [len(p.items) for p in paginate(secs, o2)] == [4, 4, 2]
        assert not any(p.show_heading for p in paginate(secs, o2))
        assert all(p.show_heading for p in paginate(secs, replace(o, heading_every_page=True)))
        assert paginate([Section("空", [])], o) == []

        # ---- 用紙の向き
        assert page_size_mm(PdfOptions(page_size="A4")) == (210, 297)
        w, h = page_size_mm(PdfOptions(page_size="A4", landscape=True))
        assert round(w) == 297 and round(h) == 210

        # ---- 書式トークン
        ctx = page_context(pages[2], len(pages), o, 10)
        assert expand("{section} {page}/{pages} {count}/{total}", ctx) == "人物 3/3 3/10"
        it = pages[2].items[1]
        assert expand("{n:3}-{gn} {name}.{ext} {group} {w}x{h} {unknown}", ctx, it) == \
            "009-2 b_02.png 人物 480x640 {unknown}"
        assert expand("{today:%Y}", ctx).isdigit()
        it2 = Item(a[0], Section("x", a, group_of=lambda p: "G1"), 1, 1)
        assert expand("{group}", ctx, it2) == "G1"

        # ---- 領域: ヘッダー・見出し・セルが重ならず用紙内に収まる
        rd = Renderer(o, 72)
        reg = rd.regions(pages[0], page_context(pages[0], 3, o, 10))
        assert "header" in reg and "footer" in reg and "heading" in reg and len(reg["cells"]) == 4
        hy = reg["heading"][1] + reg["heading"][3]
        for x, y, cw, ch in reg["cells"]:
            assert y >= hy and x >= o.margin_mm - 0.01
            assert x + cw <= 210 - o.margin_mm + 0.01 and y + ch <= reg["footer"][1] + 0.01
        reg = rd.regions(pages[0], page_context(pages[0], 3, replace(o, header_l="", header_r=""), 10))
        assert "header" in Renderer(o, 72).regions(pages[0], page_context(pages[0], 3, o, 10))
        assert "header" not in Renderer(replace(o, header_l="", header_r=""), 72).regions(
            pages[0], page_context(pages[0], 3, o, 10))

        # ---- プレビュー描画
        for i, (opt, pg) in enumerate(((o, pages[0]),
                                       (replace(o, landscape=True, cols=3, rows=1, fit="fill", border=True,
                                                caption="{n}. {name}\\n{w}×{h}", heading_align="center"), pages[0]),
                                       (replace(o, cols=1, rows=1, auto_rotate=True, landscape=True), pages[2]))):
            img = render_preview(pg, len(pages), opt, 10, dpi=60)
            assert not img.isNull()
            assert (img.width() > img.height()) == opt.landscape
            if out_dir:
                img.save(str(out_dir / f"pdf_preview_{i}.png"))

        # ---- 書き出し
        pdf = d / "out.pdf"
        n = export_pdf(pdf, secs, replace(o, dpi=100, title="テスト"))
        assert n == 3
        data = pdf.read_bytes()
        assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page\r") + \
            data.count(b"/Type /Page ") + data.count(b"/Type/Page") >= 1
        # キャンセルするとファイルは残らない
        pdf2 = d / "cancel.pdf"
        assert export_pdf(pdf2, secs, o, progress=lambda i, n: i < 1) == 0
        assert not pdf2.exists()
        # 設定の保存・復元
        o3 = PdfOptions.from_dict({**replace(o, cols=4, landscape=True, caption="x").to_dict(), "bogus": 1, "dpi": "300"})
        assert o3.cols == 4 and o3.landscape and o3.caption == "x" and o3.dpi == 300
        if out_dir:
            import shutil
            shutil.copy(pdf, out_dir / "pdf_test.pdf")

        # ---- 表紙・目次・しおり
        of = replace(o, cover_on=True, toc_on=True, wm_text="社外秘", wm_tile=True, title="記録")
        doc = build_document(secs, of)
        assert [p.kind for p in doc] == ["cover", "toc", "body", "body", "body"], [p.kind for p in doc]
        assert [(e.title, e.page, e.count) for e in doc[1].toc] == [("風景", 3, 7), ("人物", 5, 3)]
        assert all(p.doc_title == "記録" for p in doc) and doc[2].number == 3
        assert page_context(doc[0], 5, of, 10)["title"] == "記録"
        assert page_context(doc[2], 5, replace(of, title=""), 10)["title"] == "風景"
        assert document_title(secs, PdfOptions()) == "画像一覧" and document_title(secs[:1], PdfOptions()) == "風景"
        # 目次が 1 ページに入りきらないときは複数ページ
        many = [Section(f"G{i}", a[:1], group=f"G{i}") for i in range(80)]
        docm = build_document(many, replace(of, cover_on=False, cols=1, rows=1))
        ntoc = sum(p.kind == "toc" for p in docm)
        assert ntoc >= 2 and sum(len(p.toc) for p in docm) == 80
        assert docm[ntoc].kind == "body" and docm[0].toc[0].page == ntoc + 1
        assert toc_rows_per_page(of) >= 10
        # 表紙にはヘッダー・フッターが付かない / 目次の行は用紙内
        rd = Renderer(of, 72)
        assert "header" not in rd.regions(doc[0], page_context(doc[0], 5, of, 10))
        treg = rd.regions(doc[1], page_context(doc[1], 5, of, 10))
        assert len(treg["toc"]) == 2 and all(y + h < 297 for _e, (x, y, w, h) in treg["toc"])
        for i, pg in enumerate(doc[:2]):
            img = render_preview(pg, len(doc), of, 10, dpi=60)
            assert not img.isNull()
            if out_dir:
                img.save(str(out_dir / f"pdf_front_{i}.png"))
        pdf3 = d / "front.pdf"
        assert export_pdf(pdf3, secs, of) == 5
        from pypdf import PdfReader
        r = PdfReader(str(pdf3))
        assert len(r.pages) == 5
        titles = [it.title for it in r.outline]
        assert titles == ["表紙", "目次", "風景", "人物"], titles
        assert [r.get_destination_page_number(it) for it in r.outline] == [0, 1, 2, 4]
        annots = [a.get_object() for a in r.pages[1].get("/Annots", [])]
        assert len(annots) == 2 and all(a["/Subtype"] == "/Link" for a in annots)
        assert r.metadata.title == "記録"
        if out_dir:
            import shutil
            shutil.copy(pdf3, out_dir / "pdf_front.pdf")

        # ---- 編集の反映・白黒(元ファイルは変わらない)
        before = a[0].read_bytes()
        img = make_loader(EditParams(rotate=90), False)(a[0], 200)
        assert (img.width(), img.height()) == (150, 200)
        g = make_loader(None, True)(a[0], 100)
        c = g.pixelColor(50, 37)
        assert c.red() == c.green() == c.blue()
        assert make_loader(EditParams(), False)(a[0], 100).width() == 100
        assert a[0].read_bytes() == before
        pdf4 = d / "edit.pdf"
        assert export_pdf(pdf4, secs[:1], replace(o, gray=True), loader=make_loader(EditParams(brightness=20), True)) == 2

        # ---- 両面(見開き): 奇数ページ開始の白紙・とじしろ・ヘッダーの左右入れ替え
        od = replace(o, duplex=True, gutter_mm=10, cover_on=True, toc_on=True, header_l="L", header_r="R")
        doc = build_document(secs, od)
        kinds = [p.kind for p in doc]
        assert kinds == ["cover", "blank", "toc", "blank", "body", "body", "body"], kinds
        assert [e.page for e in doc[2].toc] == [5, 7]
        assert all(p.number % 2 == 1 for p in doc if p.kind == "toc" or (p.items and p.items[0].gindex == 1))
        assert [p.kind for p in build_document(secs, replace(od, odd_start=False))].count("blank") == 0
        rd = Renderer(od, 72)
        r3 = rd.regions(doc[5], page_context(doc[5], 7, od, 10))   # 6 ページ目 = 左ページ
        r2 = rd.regions(doc[4], page_context(doc[4], 7, od, 10))   # 5 ページ目 = 右ページ
        assert r2["body"][0] == od.margin_mm + 10 and r3["body"][0] == od.margin_mm
        assert r2["body"][2] == r3["body"][2] == 210 - 2 * od.margin_mm - 10
        assert r2["header"][4] == ["L", "", "R"] and r3["header"][4] == ["R", "", "L"]
        assert "header" not in rd.regions(doc[3], page_context(doc[3], 7, od, 10))   # 白紙
        r1 = Renderer(replace(od, duplex=False), 72).regions(doc[5], page_context(doc[5], 7, od, 10))
        assert r1["body"][0] == od.margin_mm + 10 and r1["header"][4] == ["L", "", "R"]
        pdf5 = d / "duplex.pdf"
        assert export_pdf(pdf5, secs, od) == 7
        from pypdf import PdfReader
        r = PdfReader(str(pdf5))
        assert [r.get_destination_page_number(it) for it in r.outline] == [0, 2, 4, 6]

        # ---- トンボ: 用紙の外側に 15 mm ずつ足す。リンクもずれない
        oc = replace(o, crop_marks=True, toc_on=True)
        rd = Renderer(oc, 72)
        assert rd.sheet_mm == (240, 327)
        img = render_preview(build_document(secs, oc)[1], 4, oc, 10, dpi=50)
        assert abs(img.width() - 240 / 25.4 * 50) <= 1
        # 角の外側(トンボの線上)に黒い画素がある / 仕上がりの内側は白
        k = 50 / 25.4
        assert min(img.pixelColor(x, round(6 * k)).lightness() for x in range(round(14 * k), round(16 * k))) < 128
        assert img.pixelColor(round(20 * k), round(20 * k)).lightness() > 250
        if out_dir:
            img.save(str(out_dir / "pdf_cropmarks.png"))
        pdf6 = d / "crop.pdf"
        assert export_pdf(pdf6, secs, oc) == 4
        r = PdfReader(str(pdf6))
        box = r.pages[0].mediabox
        assert abs(float(box.width) - 240 * 72 / 25.4) < 1.5 and abs(float(box.height) - 327 * 72 / 25.4) < 1.5
        link = r.pages[0]["/Annots"][0].get_object()["/Rect"]
        assert float(link[0]) > 15 * 72 / 25.4      # 仕上がり位置ぶんずれている

        # ---- 比較: 横長の枠は左右、縦長の枠は上下に分ける
        rd = Renderer(replace(o, compare=True), 72)
        (i1, l1), (i2, l2) = rd.compare_rects(0, 0, 100, 50)
        assert i1[0] < i2[0] and i1[1] == i2[1] and i1[2] < 50
        (i1, _l1), (i2, _l2) = rd.compare_rects(0, 0, 50, 100)
        assert i1[1] < i2[1] and i1[0] == i2[0]
        ocmp = replace(o, compare=True, cols=1, rows=1, caption_on=False)
        pg = build_document(secs, ocmp)[0]
        img = render_preview(pg, 1, ocmp, 10, dpi=40, loader=make_loader(EditParams(invert=True)),
                             base_loader=make_loader())
        # 縦長の用紙・1 枚なので上下に並ぶ: 上半分が元、下半分が反転
        cx = img.width() // 2
        top = img.pixelColor(cx, int(img.height() * 0.30))
        bot = img.pixelColor(cx, int(img.height() * 0.70))
        assert top != bot, (top.name(), bot.name())
        if out_dir:
            img.save(str(out_dir / "pdf_compare.png"))
        pdf7 = d / "cmp.pdf"
        assert export_pdf(pdf7, secs[:1], ocmp, loader=make_loader(EditParams(invert=True)),
                          base_loader=make_loader()) == 7

        # ---- 直接印刷(PDF 出力のプリンターで代用)
        from PySide6.QtPrintSupport import QPrinter
        from imgviewer.pdfexport import print_document, setup_printer
        pr = QPrinter(QPrinter.PrinterMode.HighResolution)
        pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        pr.setOutputFileName(str(d / "printed.pdf"))
        setup_printer(pr, replace(oc, landscape=True))
        assert pr.pageLayout().orientation().name == "Landscape"
        pr.setPrintRange(QPrinter.PrintRange.PageRange)
        pr.setFromTo(2, 3)
        assert print_document(pr, secs, replace(oc, landscape=True)) == 2
        r = PdfReader(str(d / "printed.pdf"))
        assert len(r.pages) == 2
        box = r.pages[0].mediabox                 # トンボは付けず、A4 横
        assert abs(float(box.width) - 297 * 72 / 25.4) < 2 and abs(float(box.height) - 210 * 72 / 25.4) < 2
    print("PDF OK")


if __name__ == "__main__":
    test_pdf(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
