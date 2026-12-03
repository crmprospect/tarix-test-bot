"""Mavzu matnidan atom faktlarni ajratish. Iqtibosi darslikda so‘zma-so‘z topilmagan fakt bazaga kirmaydi."""
import logging
import re

from core.textutil import norm, quote_in_text, fix_apostrophes, text_similarity
from core.ingest.topics import topic_text

log = logging.getLogger("facts")

KINDS = ("sana", "shaxs", "voqea", "joy", "atama", "sabab-oqibat", "hujjat", "raqam")
SPHERES = ("siyosiy", "ijtimoiy-iqtisodiy", "madaniyat")

FACTS_SCHEMA = {
    "type": "object",
    "properties": {"facts": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(KINDS)},
            "sphere": {"type": "string", "enum": list(SPHERES)},
            "content": {"type": "string", "description": "Qisqa fakt: «1868-yil — Buxoro amirligi Rossiya protektoratiga aylandi»"},
            "quote": {"type": "string", "description": "Darslikdan AYNAN ko‘chirilgan tasdiqlovchi jumla (8–40 so‘z)"},
            "page": {"type": "integer", "description": "[[pN]] dagi N"},
        },
        "required": ["kind", "sphere", "content", "quote", "page"]}}},
    "required": ["facts"],
}

SYSTEM = """Siz tarix darsligidan faktlar bazasini tuzuvchi mutaxassissiz.
Vazifa: berilgan mavzu matnidan ATOM faktlarni ajratish (bitta fakt — bitta tekshirsa bo‘ladigan ma’lumot).

QAT’IY QOIDALAR:
- Faqat berilgan matnda aniq yozilgan ma’lumot. O‘z bilimingizdan hech narsa qo‘shmang, «to‘g‘rilamang», to‘ldirmang.
- "quote" — matndan AYNAN ko‘chirilgan jumla yoki jumla qismi (so‘zlarni o‘zgartirmang, tartibini buzmang). Kod uni matn bilan solishtiradi; mos kelmasa fakt tashlab yuboriladi.
- "page" — iqtibos turgan sahifa ([[pN]] belgisidagi N).
- Rasm ostidagi izohlar, xarita yozuvlari, «Savol va topshiriqlar», «Mustaqil ish», lug‘at va qo‘shimcha o‘qish ramkalaridagi topshiriqlarni fakt qilmang.
- Matnda o‘zaro zid yoki bosma xatosi aniq ko‘rinib turgan joylardan fakt olmang.
- Asosiy narsalarni qamrang: sanalar va yillar, islohotlar (kim, qachon, mazmuni), shaxslar va faoliyati, davlatlar, janglar, shartnoma va hujjatlar, qo‘zg‘olonlar, atamalar ta’rifi, sabab va oqibatlar, raqamlar, madaniyat (asar, muallif, obida, olim).
- "sphere": siyosiy / ijtimoiy-iqtisodiy / madaniyat.
- "content" — o‘zbek lotin yozuvida, qisqa (bitta gap).
- Bir xil faktni ikki marta yozmang. Mavzu hajmiga qarab 25–90 ta fakt."""


def verify_facts(raw: list[dict], text_marked: str, pages: list[str]) -> tuple[list[dict], int]:
    """Iqtibosni tekshirish: avval ko‘rsatilgan sahifa ±1, keyin butun mavzu matni."""
    ok, rejected, seen = [], 0, []
    for f in raw:
        kind = f.get("kind") if f.get("kind") in KINDS else None
        sphere = f.get("sphere") if f.get("sphere") in SPHERES else "siyosiy"
        content = fix_apostrophes(str(f.get("content", "")).strip())
        quote = str(f.get("quote", "")).strip().strip("«»\"“”")
        try:
            page = int(f.get("page") or 0)
        except (TypeError, ValueError):
            page = 0
        if not kind or not content or len(norm(quote).split()) < 4:
            rejected += 1
            continue
        near = " ".join(pages[p - 1] for p in (page - 1, page, page + 1) if 1 <= p <= len(pages)) if page else ""
        if not (near and quote_in_text(quote, near)) and not quote_in_text(quote, text_marked):
            rejected += 1
            continue
        page = _find_page(quote, text_marked) or page
        if any(text_similarity(content, s) > 0.93 for s in seen):
            continue
        seen.append(content)
        ok.append({"kind": kind, "sphere": sphere, "content": content, "quote": quote, "page_no": page})
    return ok, rejected


def _find_page(quote: str, marked: str) -> int | None:
    chunks = re.split(r"\[\[p(\d+)\]\]", marked)
    for i in range(1, len(chunks), 2):
        if quote_in_text(quote, chunks[i + 1] if i + 1 < len(chunks) else ""):
            return int(chunks[i])
    return None


async def extract_facts(llm, pages: list[str], topic: dict, subject_line: str) -> tuple[list[dict], int]:
    """topic: {number, title, page_start, page_end}. Uzun mavzu bo‘laklarga bo‘linadi."""
    start, end = topic["page_start"], topic["page_end"]
    chunks = []
    p = start
    while p <= end:
        q = min(end, p + 5)                 # 6 sahifadan oshmasin
        chunks.append((p, q))
        p = q + 1
    all_ok, rej = [], 0
    for a, b in chunks:
        marked = topic_text(pages, a, b)
        user = (f"{subject_line}. {topic['number']}-mavzu: «{topic['title']}» (sahifalar {a}–{b}).\n"
                "Yuqoridagi mavzu matnidan faktlarni ajrating.")
        data = await llm.json("faktlarni ajratish", system=SYSTEM,
                              context="MAVZU MATNI ([[pN]] — PDF sahifa raqami):\n\n" + marked,
                              user=user, tool_name="save_facts", schema=FACTS_SCHEMA, max_tokens=16000, model=llm.cfg.facts_model, effort=llm.cfg.facts_effort)
        ok, r = verify_facts(data.get("facts", []), marked, pages)
        all_ok += [f for f in ok if not any(text_similarity(f["content"], g["content"]) > 0.93 for g in all_ok)]
        rej += r
    return all_ok, rej
