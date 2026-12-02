"""Word (.docx) eksport: o‘quvchi nusxasi va o‘qituvchi uchun javoblar kaliti."""
import json
import re
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from core.export.venn import draw_venn

ASSETS = Path(__file__).parent / "assets"
FONT = "Times New Roman"
SIZE = 11
NAVY = RGBColor(0x0F, 0x2A, 0x5C)
CLOSED_SKIP = ("list_block", "open_ab", "short_answer")


# ------------------------------------------------------------------ yordamchi
def _font(run, size=SIZE, bold=None, italic=None, color=None):
    run.font.name = FONT
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), FONT)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color


def _rich(par, text, size=SIZE, bold=False, italic=False):
    """**qalin** belgilarini hisobga olib yozish."""
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", str(text))):
        if part:
            _font(par.add_run(part), size, bold=bold or (i % 2 == 1), italic=italic)


def _para(doc_or_cell, text="", size=SIZE, bold=False, italic=False, align=None, keep=True,
          space_after=1, indent=None):
    p = doc_or_cell.add_paragraph()
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(0)
    pf.line_spacing = 1.0
    pf.keep_with_next = keep
    pf.keep_together = True
    if indent is not None:
        pf.left_indent = Cm(indent)
    if align:
        p.alignment = align
    if text:
        _rich(p, text, size, bold, italic)
    return p


def _border(par, side="bottom", sz=8, color="1F63D6"):
    ppr = par._p.get_or_add_pPr()
    bdr = ppr.find(qn("w:pBdr"))
    if bdr is None:
        bdr = OxmlElement("w:pBdr")
        ppr.append(bdr)
    el = OxmlElement(f"w:{side}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(sz))
    el.set(qn("w:space"), "1")
    el.set(qn("w:color"), color)
    bdr.append(el)


def _field(par, instr):
    r = par.add_run()
    _font(r, 9, bold=True)
    for tag, attr in (("w:fldChar", "begin"), ("w:instrText", None), ("w:fldChar", "end")):
        el = OxmlElement(tag)
        if attr:
            el.set(qn("w:fldCharType"), attr)
        else:
            el.set(qn("xml:space"), "preserve")
            el.text = instr
        r._r.append(el)


def _cols(section, n):
    sp = section._sectPr
    cols = sp.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        sp.append(cols)
    cols.set(qn("w:num"), str(n))
    cols.set(qn("w:space"), "425")


def _no_split_table(table):
    for row in table.rows:
        trpr = row._tr.get_or_add_trPr()
        el = OxmlElement("w:cantSplit")
        trpr.append(el)
        for c in row.cells:
            for p in c.paragraphs:
                p.paragraph_format.keep_with_next = True


def _table(cell_parent, rows, widths=None, header=False, size=SIZE - 1, total=17.8):
    t = cell_parent.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False
    if not widths:
        widths = [total / len(rows[0])] * len(rows[0])
    for j, col in enumerate(t.columns):
        col.width = Cm(widths[j])
    for i, r in enumerate(rows):
        for j, val in enumerate(r):
            c = t.cell(i, j)
            c.paragraphs[0].paragraph_format.space_after = Pt(0)
            _rich(c.paragraphs[0], str(val), size, bold=(header and i == 0))
            if widths:
                c.width = Cm(widths[j])
    _no_split_table(t)
    return t


def _setup(doc, cfg, logo: Path | None):
    st = doc.styles["Normal"]
    st.font.name = FONT
    st.font.size = Pt(SIZE)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(1.6)
    s.top_margin, s.bottom_margin = Cm(1.7), Cm(1.5)
    s.header_distance, s.footer_distance = Cm(0.6), Cm(0.6)
    # yuqori kolontitul: chapda «Milliy sertifikat», o‘ngda «Prospect o‘quv markazi» + logo
    _bar(s.header, cfg.header_left, cfg.header_right, logo, "bottom", 10)
    # pastki kolontitul: tuzuvchi va o‘ngda sahifa raqami
    _bar(s.footer, cfg.author_line, None, None, "top", 9, page_field=True)


def _bar(part, left, right, logo, border, size, page_field=False):
    """Kolontitul: chegarasiz 2 katakli jadval (tab to‘xtashlariga bog‘liq bo‘lmasligi uchun)."""
    width = Cm(17.8)
    t = part.add_table(rows=1, cols=2, width=width)
    t.autofit = False
    tblpr = t._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single" if side == border else "nil")
        if side == border:
            el.set(qn("w:sz"), "8")
            el.set(qn("w:color"), "1F63D6")
        borders.append(el)
    tblpr.append(borders)
    lc, rc = t.cell(0, 0), t.cell(0, 1)
    lc.width, rc.width = Cm(11.3), Cm(6.5)
    from docx.enum.table import WD_ALIGN_VERTICAL
    lc.vertical_alignment = rc.vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM
    lp, rp = lc.paragraphs[0], rc.paragraphs[0]
    for p in (lp, rp):
        p.paragraph_format.space_after = Pt(0)
    rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _font(lp.add_run(left), size, bold=not page_field, color=NAVY)
    if right:
        _font(rp.add_run(right + "  "), size, bold=True, color=NAVY)
    if logo and Path(logo).exists():
        rp.add_run().add_picture(str(logo), height=Cm(0.75))
    if page_field:
        _field(rp, "PAGE")
    # bo‘sh standart paragrafni kichraytirish
    first = part.paragraphs[0]
    first.paragraph_format.space_after = Pt(0)
    for r in first.runs:
        r.font.size = Pt(1)
    first._p.getparent().remove(first._p)


def _rows(rows) -> list[dict]:
    out = []
    for r in rows:
        opts = json.loads(r["options_override"] or r["options_json"] or "{}")
        extra = json.loads(r["extra_json"] or "{}")
        ans = r["answer_override"] or r["answer"]
        if r["options_override"] is not None and r["type"] == "list_block":
            extra = json.loads(r["options_override"])
            opts = {}
        out.append({"id": r["id"], "type": r["type"], "stem": r["stem"], "options": opts, "answer": ans,
                    "extra": extra, "explanation": r["explanation"] or "",
                    "pages": json.loads(r["source_pages"] or "[]"), "pos": r["position"]})
    return out


def sections_of(qs: list[dict]) -> list[tuple[str, int, list[dict]]]:
    closed = [q for q in qs if q["type"] not in CLOSED_SKIP]
    lb = [q for q in qs if q["type"] == "list_block"]
    op = [q for q in qs if q["type"] in ("open_ab", "short_answer")]
    secs = []

    def rng(items, extra=0):
        a = items[0]["pos"]
        b = items[-1]["pos"] + extra
        return f"{a}–{b}" if b > a else f"{a}"
    if closed:
        secs.append((f"{rng(closed)}-topshiriqlar. To‘g‘ri javobni tanlang.", 2, closed))
    if lb:
        secs.append((f"{rng(lb, 2)}-topshiriqlar. Har bir savolga mos javobni A–F ro‘yxatidan tanlang.", 1, lb))
    if op:
        secs.append((f"{rng(op)}-topshiriqlar. Javobni yozing.", 1, op))
    return secs


# ------------------------------------------------------------------ savollar
def _closed(doc, q, tmp: Path):
    ex = q["extra"]
    n = q["pos"]
    p = _para(doc, "", space_after=1)
    _font(p.add_run(f"{n}. "), SIZE, bold=True)
    _rich(p, q["stem"], SIZE, bold=False)
    if ex.get("description"):
        _para(doc, ex["description"], SIZE - 0.5, italic=True, indent=0.3)
    if ex.get("source_excerpt"):
        _para(doc, "«" + ex["source_excerpt"].strip("«»\"") + "»", SIZE - 0.5, italic=True, indent=0.3)
    for i, s in enumerate(ex.get("statements") or [], 1):
        s = re.sub(r"^\s*\d+[.)]\s*", "", str(s))
        _para(doc, f"{i}) {s}", SIZE - 0.5, indent=0.3)
    if q["type"] == "matching" and ex.get("left"):
        left = [re.sub(r"^\s*(\d+|[IVX]+)[.)]\s*", "", str(x)) for x in ex["left"]]
        right = [re.sub(r"^\s*[a-z][.)]\s*", "", str(x)) for x in ex.get("right") or []]
        rows = []
        for i in range(max(len(left), len(right))):
            rows.append([f"{i + 1}) {left[i]}" if i < len(left) else "",
                         f"{'abcdefgh'[i]}) {right[i]}" if i < len(right) else ""])
        _table(doc, rows, total=8.2)
    if ex.get("sequence_items"):
        marks = "abcde" if q["type"] == "earliest_latest" else "12345"
        for m, s in zip(marks, ex["sequence_items"]):
            s = re.sub(r"^\s*([a-e]|\d)[.)]\s*", "", str(s))
            _para(doc, f"{m}) {s}", SIZE - 0.5, indent=0.3)
    if ex.get("venn"):
        v = ex["venn"]
        img = draw_venn(v.get("left", ""), v.get("right", ""), tmp / f"venn_{q['id']}.png")
        pp = _para(doc, "")
        pp.add_run().add_picture(str(img), width=Cm(6.5))
        for it in v.get("items") or []:
            _para(doc, str(it), SIZE - 0.5, indent=0.3)
    if ex.get("table"):
        tb = ex["table"]
        _table(doc, [tb.get("headers") or ["", ""]] + [list(map(str, r)) for r in tb.get("rows") or []], header=True,
               total=8.2)
    opts = q["options"]
    longv = any(len(str(v)) > 28 for v in opts.values())
    if longv:
        for k in "ABCD":
            _para(doc, f"{k}) {opts.get(k, '')}", SIZE, indent=0.3, keep=(k != "D"))
    else:
        _para(doc, f"A) {opts.get('A', '')}      B) {opts.get('B', '')}", SIZE, indent=0.3)
        _para(doc, f"C) {opts.get('C', '')}      D) {opts.get('D', '')}", SIZE, indent=0.3, keep=False)
    _para(doc, "", 4, keep=False, space_after=2)


def _list_block(doc, q):
    ex = q["extra"]
    for i, s in enumerate(ex.get("sub") or []):
        p = _para(doc, "")
        _font(p.add_run(f"{q['pos'] + i}. "), SIZE, bold=True)
        _rich(p, s.get("stem", ""))
    _para(doc, "Javob variantlari:", SIZE, bold=True)
    items = ex.get("list_items") or {}
    rows = [[f"{k}) {items.get(k, '')}", f"{k2}) {items.get(k2, '')}"] for k, k2 in (("A", "D"), ("B", "E"), ("C", "F"))]
    _table(doc, rows)
    _para(doc, "", 4, keep=False)


def _open(doc, q):
    ex = q["extra"]
    p = _para(doc, "")
    _font(p.add_run(f"{q['pos']}. "), SIZE, bold=True)
    if q["type"] == "open_ab":
        _rich(p, ex.get("intro", ""))
        for k in ("a", "b"):
            sub = re.sub(r"^[ab][).]\s*", "", str(ex.get(k, "")))
            _para(doc, f"{k}) {sub}", SIZE, indent=0.4)
            _para(doc, "Javob: " + "_" * 60, SIZE, indent=0.4, keep=(k == "a"))
    else:
        _rich(p, q["stem"])
        _para(doc, "Javob: " + "_" * 60, SIZE, indent=0.4, keep=False)
    _para(doc, "", 4, keep=False)


# ------------------------------------------------------------------ hujjatlar
def build_student(rows, meta: dict, cfg, out: Path, logo: Path | None = None) -> Path:
    qs = _rows(rows)
    doc = Document()
    _setup(doc, cfg, logo or ASSETS / "logo.png")
    t = _para(doc, "TARIX", 16, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, meta["title"], 12, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    if meta.get("subtitle"):
        _para(doc, meta["subtitle"], 10, italic=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, f"{meta.get('variant_no', 1)}-variant", 11, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    fp = _para(doc, "F.I.Sh.: " + "_" * 40 + "    Guruh: " + "_" * 12 + "    Sana: " + "_" * 14, 11,
               keep=False, space_after=6)
    _border(fp, "bottom", 6)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for title, ncols, items in sections_of(qs):
            sec = doc.add_section(WD_SECTION.CONTINUOUS)
            _cols(sec, ncols)
            h = _para(doc, title, SIZE, bold=True, space_after=4)
            h.paragraph_format.space_before = Pt(4)
            for q in items:
                if q["type"] == "list_block":
                    _list_block(doc, q)
                elif q["type"] in ("open_ab", "short_answer"):
                    _open(doc, q)
                else:
                    _closed(doc, q, tmp)
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out)
    return out


def _page_str(pages, offset):
    return ", ".join(str(p + offset) for p in pages) if pages else "—"


def build_key(rows, meta: dict, cfg, out: Path, logo: Path | None = None) -> Path:
    qs = _rows(rows)
    off = meta.get("page_offset", 0)
    doc = Document()
    _setup(doc, cfg, logo or ASSETS / "logo.png")
    _para(doc, "JAVOBLAR KALITI (o‘qituvchi uchun)", 14, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, f"{meta['title']} · {meta.get('variant_no', 1)}-variant", 11, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    if meta.get("subtitle"):
        _para(doc, meta["subtitle"], 10, italic=True, align=WD_ALIGN_PARAGRAPH.CENTER, keep=False)
    # 1) javoblar jadvali
    cells = []
    for q in qs:
        if q["type"] == "list_block":
            for i, s in enumerate(q["extra"].get("sub") or []):
                cells.append((q["pos"] + i, s.get("answer", "")))
        elif q["type"] not in ("open_ab", "short_answer"):
            cells.append((q["pos"], q["answer"]))
    if cells:
        per = 10
        grid = []
        for i in range(0, len(cells), per):
            chunk = cells[i:i + per]
            grid.append([str(n) for n, _ in chunk] + [""] * (per - len(chunk)))
            grid.append([a for _, a in chunk] + [""] * (per - len(chunk)))
        _para(doc, "Yopiq topshiriqlar javoblari", 11, bold=True, space_after=3)
        t = _table(doc, grid, size=10)
        for i, row in enumerate(t.rows):
            for c in row.cells:
                c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                if i % 2 == 0:
                    for r in c.paragraphs[0].runs:
                        r.bold = True
    opens = [q for q in qs if q["type"] in ("open_ab", "short_answer")]
    if opens:
        _para(doc, "", keep=False)
        _para(doc, "Ochiq topshiriqlar javoblari", 11, bold=True, space_after=3)
        rows = [["№", "Javob", "Qabul qilinadigan muqobil javoblar", "Sahifa"]]
        for q in opens:
            ex = q["extra"]
            if q["type"] == "open_ab":
                rows.append([str(q["pos"]), f"a) {ex.get('answer_a', '')}\nb) {ex.get('answer_b', '')}",
                             f"a) {', '.join(ex.get('alt_a') or []) or '—'}\nb) {', '.join(ex.get('alt_b') or []) or '—'}",
                             _page_str(q["pages"], off)])
            else:
                rows.append([str(q["pos"]), q["answer"], ", ".join(ex.get("alternatives") or []) or "—",
                             _page_str(q["pages"], off)])
        _table(doc, rows, header=True, size=10, widths=[1.3, 6.0, 8.7, 1.8])
    # 2) izohlar
    _para(doc, "", keep=False)
    _para(doc, "Izohlar va darslikdagi sahifa", 11, bold=True, space_after=3)
    rows = [["№", "Javob", "Izoh", "Sahifa"]]
    for q in qs:
        if q["type"] == "list_block":
            ans = ", ".join(f"{q['pos'] + i}–{s.get('answer')}" for i, s in enumerate(q["extra"].get("sub") or []))
        elif q["type"] == "open_ab":
            ans = f"a) {q['extra'].get('answer_a', '')}; b) {q['extra'].get('answer_b', '')}"
        else:
            ans = q["answer"]
        num = f"{q['pos']}–{q['pos'] + 2}" if q["type"] == "list_block" else str(q["pos"])
        rows.append([num, ans, q["explanation"], _page_str(q["pages"], off)])
    t = _table(doc, rows, header=True, size=9.5, widths=[1.3, 3.4, 11.3, 1.8])
    if off == 0:
        _para(doc, "Sahifa raqamlari — PDF fayl sahifasi bo‘yicha.", 9, italic=True, keep=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out
