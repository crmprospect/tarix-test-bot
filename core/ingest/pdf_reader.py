"""PDF dan sahifa matnini olish. Matn yomon bo‘lsa — OCR (tesseract, uzb / uzb_cyrl)."""
import logging
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from core.textutil import SOFT, cyrillic_ratio

log = logging.getLogger("pdf")

UZ_COMMON = {"va", "bilan", "uchun", "yil", "yilda", "edi", "bu", "ham", "bo‘ldi", "bo'ldi", "qilib", "esa",
             "keyin", "davlat", "mavzu", "hamda", "o‘z", "o'z", "bir", "lekin", "ular", "yilgi", "asr",
             "и", "в", "билан", "ва", "учун", "йил", "эди"}


def _raw_pages(pdf: Path) -> list[str]:
    try:
        import fitz  # PyMuPDF
        with fitz.open(str(pdf)) as doc:
            return [p.get_text("text") for p in doc]
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"],
                             capture_output=True, text=True, timeout=600).stdout
        pages = out.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        return pages
    from pypdf import PdfReader
    return [(p.extract_text() or "") for p in PdfReader(str(pdf)).pages]


def page_quality_ok(text: str) -> bool:
    """Sahifa matni yaroqlimi: yetarli uzunlik va o‘zbekcha so‘zlar uchraydi."""
    t = text.strip()
    if len(t) < 120:
        return False
    words = re.findall(r"[^\W\d_]+[‘’'ʻ]?[^\W\d_]*", t.lower())
    if len(words) < 20:
        return False
    common = sum(1 for w in words if w in UZ_COMMON)
    weird = sum(1 for c in t if not (c.isalnum() or c.isspace() or c in ".,;:!?()-–—«»\"'‘’ʻʼ`/%№§[]…*+="))
    return common / len(words) >= 0.02 and weird / len(t) < 0.05


def ocr_page(pdf: Path, page_no: int, dpi: int = 250) -> str:
    """Bitta sahifani rasmga aylantirib OCR qilish. page_no — 1 dan boshlanadi."""
    import pytesseract
    from PIL import Image
    langs = set(pytesseract.get_languages(config=""))
    lang = "+".join(x for x in ("uzb", "uzb_cyrl") if x in langs) or "eng"
    with tempfile.TemporaryDirectory() as td:
        img_path = None
        try:
            import fitz
            with fitz.open(str(pdf)) as doc:
                pix = doc[page_no - 1].get_pixmap(dpi=dpi)
                img_path = Path(td) / "p.png"
                pix.save(str(img_path))
        except ImportError:
            subprocess.run(["pdftoppm", "-r", str(dpi), "-f", str(page_no), "-l", str(page_no), "-png",
                            str(pdf), str(Path(td) / "p")], check=True, timeout=120)
            img_path = next(Path(td).glob("p*.png"))
        return pytesseract.image_to_string(Image.open(img_path), lang=lang)


def _clean(pages: list[str]) -> list[str]:
    """Kolontitullar (ko‘p sahifada takrorlanadigan yuqori/pastki qatorlar) va yakka sahifa raqamlarini olib tashlash."""
    def key(ln):
        return re.sub(r"\d+", "#", ln.strip().lower())
    edge = Counter()
    for p in pages:
        lines = [l for l in p.splitlines() if l.strip()]
        for ln in set(lines[:2] + lines[-2:]):
            edge[key(ln)] += 1
    limit = max(4, int(len(pages) * 0.3))
    rep = {k for k, c in edge.items() if c >= limit and len(k) < 80}
    out = []
    for p in pages:
        p = p.replace(SOFT, "").replace("\f", "")
        lines = p.splitlines()
        nz = [i for i, l in enumerate(lines) if l.strip()]
        drop = set()
        for i in nz[:2] + nz[-2:]:
            s = lines[i].strip()
            if key(s) in rep or re.fullmatch(r"\d{1,3}", s):
                drop.add(i)
        out.append("\n".join(l.rstrip() for i, l in enumerate(lines) if i not in drop))
    return out


def detect_page_offset(pages: list[str]) -> int:
    """Kitobdagi bosma sahifa raqami va PDF sahifasi orasidagi farq (ko‘p uchragani)."""
    diffs = Counter()
    for i, p in enumerate(pages, 1):
        lines = [l.strip() for l in p.splitlines() if l.strip()]
        for s in lines[:2] + lines[-2:]:
            if re.fullmatch(r"\d{1,3}", s):
                d = int(s) - i
                if -40 <= d <= 40:
                    diffs[d] += 1
    if not diffs:
        return 0
    d, c = diffs.most_common(1)[0]
    return d if c >= max(5, len(pages) // 10) else 0


def read_pdf(pdf: Path, ocr: bool = True, progress=None) -> dict:
    """{'pages': [str], 'ocr': [bool], 'offset': int, 'cyrillic': bool}"""
    raw = _raw_pages(pdf)
    offset = detect_page_offset(raw)
    used = [False] * len(raw)
    if ocr:
        bad = [i for i, t in enumerate(raw) if not page_quality_ok(t)]
        # deyarli bo‘sh sahifalar (muqova, rasm) ko‘p bo‘lishi tabiiy; OCR faqat matn kutilgan joylarga
        for k, i in enumerate(bad):
            if progress and k % 10 == 0:
                progress(k, len(bad))
            try:
                txt = ocr_page(pdf, i + 1)
            except Exception as e:      # tesseract yo‘q va h.k.
                log.warning("OCR ishlamadi: %s", type(e).__name__)
                break
            if len(txt.strip()) > len(raw[i].strip()) + 50 and page_quality_ok(txt):
                raw[i] = txt
                used[i] = True
    pages = _clean(raw)
    cyr = cyrillic_ratio(" ".join(pages[: min(60, len(pages))])) > 0.5
    return {"pages": pages, "ocr": used, "offset": offset, "cyrillic": cyr}
