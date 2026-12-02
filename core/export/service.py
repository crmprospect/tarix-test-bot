"""Testni Word + PDF ga chiqarish va fayllarni ochib tekshirish."""
import json
import logging
import re
import shutil
import subprocess
from pathlib import Path

from docx import Document

from core.export.docx_export import build_student, build_key, _rows

log = logging.getLogger("export")


class ExportError(Exception):
    pass


def to_pdf(docx: Path) -> Path:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise ExportError("LibreOffice o‘rnatilmagan — PDF yasab bo‘lmadi")
    prof = docx.parent / ".lo_profile"
    subprocess.run([exe, f"-env:UserInstallation=file://{prof.resolve()}", "--headless", "--convert-to", "pdf",
                    "--outdir", str(docx.parent), str(docx)], capture_output=True, timeout=240)
    pdf = docx.with_suffix(".pdf")
    if not pdf.exists():
        raise ExportError("PDF yaratilmadi")
    return pdf


def expected_numbers(rows) -> list[int]:
    nums = []
    for q in _rows(rows):
        nums += [q["pos"] + i for i in range(3)] if q["type"] == "list_block" else [q["pos"]]
    return nums


def _doc_text(path: Path) -> str:
    d = Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                parts.append(c.text)
    return "\n".join(parts)


def verify(student: Path, key: Path, rows, pdfs: list[Path]) -> list[str]:
    """Talab: savollar soni = kalitdagi javoblar soni; o‘quvchi nusxasida javob/izoh yo‘q; PDF ochiladi."""
    errs = []
    want = expected_numbers(rows)
    st = _doc_text(student)
    found = sorted({int(m.group(1)) for m in re.finditer(r"^(\d{1,3})\. ", st, re.M)})
    if found != sorted(want):
        errs.append(f"o‘quvchi nusxasida savollar raqami mos emas ({len(found)} ≠ {len(want)})")
    kt = _doc_text(key)
    d = Document(str(key))
    # javoblar jadvali (yopiq) + ochiq javoblar jadvali + izohlar jadvali
    closed_n = sum(3 if q["type"] == "list_block" else (0 if q["type"] in ("open_ab", "short_answer") else 1)
                   for q in _rows(rows))
    if closed_n:
        grid = d.tables[0]
        answers = [c.text for i, r in enumerate(grid.rows) if i % 2 == 1 for c in r.cells if c.text.strip()]
        if len(answers) != closed_n:
            errs.append(f"kalitdagi yopiq javoblar soni {len(answers)} ≠ {closed_n}")
    expl_rows = len(d.tables[-1].rows) - 1
    if expl_rows != len(rows):
        errs.append(f"kalitda izohlar soni {expl_rows} ≠ {len(rows)}")
    for q in _rows(rows):
        e = (q["explanation"] or "").strip()
        if len(e) > 25 and e in st:
            errs.append("o‘quvchi nusxasida izoh matni bor")
            break
    if re.search(r"JAVOBLAR KALITI|Izohlar va darslikdagi sahifa", st):
        errs.append("o‘quvchi nusxasida kalit qismi bor")
    if "JAVOBLAR KALITI" not in kt:
        errs.append("kalit fayli noto‘g‘ri")
    for pdf in pdfs:
        try:
            from pypdf import PdfReader
            n = len(PdfReader(str(pdf)).pages)
        except Exception:
            n = 0
            try:
                out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
                n = int(re.search(r"Pages:\s+(\d+)", out).group(1))
            except Exception:
                pass
        if n < 1:
            errs.append(f"{pdf.name} ochilmadi")
    return errs


def export(db, cfg, test_id: int, out_dir: Path, draft: bool = False) -> dict:
    t = db.one("SELECT * FROM tests WHERE id=?", (test_id,))
    params = json.loads(t["params_json"])
    rows = db.test_questions(test_id)
    tb = db.textbook(params["textbook_id"])
    meta = {"title": t["title"], "subtitle": params.get("subtitle", ""), "variant_no": t["variant_no"],
            "page_offset": tb["page_offset"] or 0}
    safe = re.sub(r"[^\w\-]+", "_", t["title"]).strip("_")[:60]
    base = f"{safe}_v{t['variant_no']}_{test_id}" + ("_qoralama" if draft else "")
    out_dir.mkdir(parents=True, exist_ok=True)
    sd = build_student(rows, meta, cfg, out_dir / f"{base}.docx")
    kd = build_key(rows, meta, cfg, out_dir / f"{base}_javoblar.docx")
    pdfs = []
    try:
        pdfs = [to_pdf(sd), to_pdf(kd)]
    except ExportError as e:
        log.warning("PDF: %s", e)
    errs = verify(sd, kd, rows, pdfs)
    if errs:
        log.error("eksport tekshiruvi: %s", errs)
        raise ExportError("Fayl tekshiruvdan o‘tmadi: " + "; ".join(errs))
    res = {"docx": sd, "key_docx": kd, "pdf": pdfs[0] if pdfs else None, "key_pdf": pdfs[1] if pdfs else None}
    if not draft:
        db.x("UPDATE tests SET docx_path=?, pdf_path=?, key_path=?, key_docx_path=? WHERE id=?",
             (str(sd), str(res["pdf"] or ""), str(res["key_pdf"] or ""), str(kd), test_id))
    return res
