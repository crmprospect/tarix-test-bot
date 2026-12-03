"""Darslikni mavzularga ajratish: qoidalar (sarlavha naqshlari, mundarija), kerak bo‘lsa AI yordamida."""
import re

NUM = r"(\d{1,2})(?:\s*[-–—]\s*(\d{1,2}))?"
PATTERNS = [
    re.compile(r"^\s*" + NUM + r"\s*[-–—]?\s*(?:mavzu|mavzular|МАВЗУ|мавзу)\b\s*[:.]?", re.I),   # 12-mavzu, 2–3-mavzular
    re.compile(r"^\s*§\s*" + NUM + r"\b\.?"),                                                   # § 12.
    re.compile(r"^\s*" + NUM + r"\s*[-–—]\s*§\.?"),                                             # 12-§.
    re.compile(r"^\s*" + NUM + r"\s*[-–—]\s*(?:dars|дарс)\b\.?", re.I),                         # 12-dars
]
MARKERS = re.compile(r"BUGUN\s*DARSDA|^DARSDA$|SIZ BILIB OLASIZ|DARS MAQSADI", re.I)
SKIP_TITLES = re.compile(r"^(kirish|mundarija|mustaqil|takrorlash|lug‘at|lug'at|savol|ijodiy|ma’lumot|bilasizmi|mulohaza)", re.I)


def _clean_title(t: str) -> str:
    t = re.sub(r"[.\s…·\t]*\d{1,3}\s*$", "", t)      # mundarijadagi nuqtalar va sahifa raqami
    t = re.sub(r"\s+", " ", t).strip(" .:-–—|")
    if t.isupper() and len(t) > 6:
        t = t[:1] + t[1:].lower()
    return t[:120]


def _title_after(lines: list[str], idx: int, rest: str) -> str:
    rest = rest.strip(" .:-–—\t")
    if len(re.sub(r"[\d\s.…]", "", rest)) >= 4:
        t = rest
    else:
        t = " ".join(x.strip() for x in lines[idx + 1: idx + 3] if x.strip())
    return _clean_title(t)


_SPLIT = re.compile(r"(?m)^(\s*\d{1,2}\s*(?:[-–—]\s*\d{1,2}\s*)?[-–—]?)\s*\n(?:\s*\n)*\s*((?:mavzu|МАВЗУ|мавзу|§|dars|дарс)\w*)", re.I)
_SPLIT2 = re.compile(r"(?m)^(\s*§)\s*\n(?:\s*\n)*\s*(\d{1,2}\b)")


def _join_split_headings(text: str) -> str:
    """«1-\n\nmavzu» -> «1-mavzu» (PDF da raqam va so‘z alohida qatorga tushib qoladi)."""
    text = _SPLIT.sub(lambda m: m.group(1).strip() + m.group(2), text)
    return _SPLIT2.sub(lambda m: m.group(1).strip() + " " + m.group(2), text)


def _squash(s: str) -> str:
    from core.textutil import norm
    return norm(s).replace(" ", "")


def _chain(cands: list[dict]) -> list[dict]:
    """1 dan boshlanadigan, sahifasi o‘sib boradigan ketma-ketlik (1 ta raqam tushib qolishiga ruxsat)."""
    by = {}
    for c in cands:
        by.setdefault(c["number"], c)
    out, exp, last = [], 1, 0
    while True:
        c = by.get(exp)
        if c is None or c["page_start"] < last:
            c2 = by.get(exp + 1)
            if out and c2 is not None and c2["page_start"] >= last:
                c = c2
            else:
                break
        out.append(c)
        last = c["page_start"]
        exp = c.get("end", c["number"]) + 1
    return out


def _by_patterns(pages):
    best, best_toc = [], {}
    for pat in PATTERNS:
        found, toc, toc_pages = [], {}, set()
        for i, text in enumerate(pages):
            lines = text.split("\n")
            hits = []
            for j, ln in enumerate(lines):
                m = pat.match(ln)
                if m:
                    a = int(m.group(1))
                    b = int(m.group(2)) if m.group(2) else a
                    if b < a or b - a > 3:
                        b = a
                    hits.append((a, b, j, ln[m.end():]))
            if len(hits) >= 3:                     # mundarija sahifasi
                toc_pages.add(i)
                for a, b, j, rest in hits:
                    toc.setdefault(a, (b, _title_after(lines, j, rest)))
                continue
            for a, b, j, rest in hits:
                found.append({"number": a, "end": b, "page_start": i + 1, "title": _title_after(lines, j, rest)})
        seq = _chain(found)
        toc = {k: v for k, v in toc.items() if not re.search(r"\d\s*[-–—]?\s*(mavzu|§)", v[1], re.I)}
        for t in seq:
            if toc.get(t["number"]) and len(toc[t["number"]][1]) >= 4:
                t["title"] = toc[t["number"]][1]
        # mundarija bor, matnda sarlavha topilmasa — nomni matndan qidirish
        if len(seq) < len(toc) * 0.6 and toc:
            seq2, last = [], max(toc_pages) + 1 if min(toc_pages, default=0) < len(pages) / 2 else 0
            for a in sorted(toc):
                b, title = toc[a]
                key = _squash(title)[:22]
                if len(key) < 8:
                    continue
                for i in range(max(last, 0), len(pages)):
                    if i in toc_pages:
                        continue
                    if key in _squash(pages[i][:1500]):
                        seq2.append({"number": a, "end": b, "page_start": i + 1, "title": title})
                        last = i
                        break
            seq2 = _chain(seq2)
            if len(seq2) > len(seq):
                seq = seq2
        if len(seq) > len(best):
            best = seq
    return best


def _by_markers(pages):
    """Raqamsiz darsliklar: sahifa boshida katta harfli sarlavha va «BUGUN DARSDA» kabi belgi."""
    out = []
    for i, text in enumerate(pages):
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        head = lines[:30]
        k = next((j for j, l in enumerate(head) if MARKERS.search(l)), None)
        if k is None or k == 0:
            continue
        title_lines = []
        for l in head[:k]:
            letters = [c for c in l if c.isalpha()]
            if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
                title_lines.append(l)
            elif title_lines:
                break
        title = _clean_title(" ".join(title_lines))
        if len(title) < 8 or SKIP_TITLES.match(title):
            continue
        out.append({"number": len(out) + 1, "end": len(out) + 1, "page_start": i + 1, "title": title})
    return out


def detect_topics(pages: list[str]) -> tuple[list[dict], str]:
    """Qaytaradi: (mavzular, ishonch) — ishonch: 'yuqori' / 'past'.
    Mavzu: {number, title, page_start, page_end} (PDF sahifalari, 1 dan)."""
    pages = [_join_split_headings(p) for p in pages]
    best = _by_patterns(pages)
    if len(best) < 5:
        mk = _by_markers(pages)
        if len(mk) > len(best):
            best = mk
    for j, t in enumerate(best):
        if t.get("end", t["number"]) != t["number"]:
            t["title"] = f"{t['title']} ({t['number']}–{t['end']})"
        t.pop("end", None)
        t["page_end"] = (best[j + 1]["page_start"] - 1) if j + 1 < len(best) else len(pages)
        t["page_end"] = max(t["page_end"], t["page_start"])
    conf = "yuqori" if confident(best, len(pages)) else "past"
    return best, conf


def confident(topics: list[dict], n_pages: int) -> bool:
    """Natija ishonchlimi: kamida 5 mavzu, kitobning oxirigacha yetib boradi, bitta mavzu juda uzun emas."""
    if len(topics) < 5 or n_pages == 0:
        return False
    if topics[-1]["page_start"] < 0.6 * n_pages:
        return False
    longest = max(t["page_end"] - t["page_start"] + 1 for t in topics[:-1]) if len(topics) > 1 else 0
    return longest <= max(25, 0.2 * n_pages)


TOPICS_SCHEMA = {
    "type": "object",
    "properties": {"topics": {"type": "array", "items": {
        "type": "object",
        "properties": {"number": {"type": "integer"}, "title": {"type": "string"},
                       "page_start": {"type": "integer"}},
        "required": ["number", "title", "page_start"]}}},
    "required": ["topics"],
}


async def detect_topics_ai(llm, pages: list[str]) -> list[dict]:
    """Qoidalar ishlamasa: har sahifaning birinchi qatorlari AI ga beriladi."""
    heads, toc = [], []
    for i, p in enumerate(pages, 1):
        lines = [l.strip() for l in p.splitlines() if l.strip()]
        heads.append(f"[p{i}] " + " | ".join(lines[:5])[:220])
        if re.search(r"MUNDARIJA|ОГЛАВЛЕНИЕ|MUNDARIJA", p, re.I) or len(re.findall(r"\d\s*[-–—]\s*(mavzu|§)", p, re.I)) >= 3:
            toc.append(f"[p{i}]\n{p[:3500]}")
    user = ("Quyida darslikning har bir sahifasidagi birinchi qatorlar berilgan ([pN] — PDF sahifa raqami), "
            "oxirida esa mundarija sahifalari. Darslikdagi BARCHA mavzular (paragraflar, darslar) ro‘yxatini aniqlang: "
            "tartib raqami, nomi (darslikdagidek) va boshlanish sahifasi (PDF sahifa raqami, [pN] dagi N). "
            "Mundarijadagi bosma sahifa raqami PDF sahifasidan farq qilishi mumkin — boshlanish sahifasini sahifa "
            "boshidagi sarlavhaga qarab aniqlang. Kirish, mundarija, lug‘at, savol-topshiriqlar sahifalarini mavzu deb "
            "olmang. Mavzular ketma-ket va sahifalari o‘sib boradi.\n\n"
            + "\n".join(heads) + ("\n\nMUNDARIJA:\n" + "\n\n".join(toc[:3]) if toc else ""))
    data = await llm.json("mavzularni ajratish", system="Siz darslik tuzilishini aniqlovchi yordamchisiz.",
                          user=user, tool_name="save_topics", schema=TOPICS_SCHEMA, max_tokens=16000, model=llm.cfg.facts_model, effort=llm.cfg.facts_effort)
    raw = data.get("topics")
    if not isinstance(raw, list):
        raw = next((v for v in data.values() if isinstance(v, list)), []) if isinstance(data, dict) else []
    ts = []
    for t in raw:
        try:
            ps = int(t.get("page_start") or t.get("page") or 0)
            if 1 <= ps <= len(pages) and (t.get("title") or t.get("name")):
                ts.append({"title": t.get("title") or t.get("name"), "page_start": ps})
        except (TypeError, ValueError, AttributeError):
            continue
    ts.sort(key=lambda t: t["page_start"])
    out = []
    for k, t in enumerate(ts, 1):
        out.append({"number": k, "title": str(t["title"]).strip()[:120], "page_start": int(t["page_start"])})
    for j, t in enumerate(out):
        t["page_end"] = max(t["page_start"], (out[j + 1]["page_start"] - 1) if j + 1 < len(out) else len(pages))
    return out


def topic_text(pages: list[str], start: int, end: int) -> str:
    """[[pN]] belgilari bilan mavzu matni."""
    return "".join(f"[[p{p}]]\n{pages[p - 1].strip()}\n" for p in range(start, end + 1) if 1 <= p <= len(pages))


def page_of(text_with_marks: str, pos: int) -> int | None:
    m = None
    for m in re.finditer(r"\[\[p(\d+)\]\]", text_with_marks[:pos]):
        pass
    return int(m.group(1)) if m else None


def make_blocks(topics: list, size: int = 4) -> list[list]:
    """4 tadan guruh. Qoldiq 1 ta bo‘lsa oxirgi guruhga qo‘shiladi (25 -> …, 21–25),
    qoldiq 2–3 ta bo‘lsa alohida guruh (31 -> …, 29–31)."""
    n = len(topics)
    if n == 0:
        return []
    bounds = [(i, min(i + size, n)) for i in range(0, n, size)]
    if len(bounds) > 1 and bounds[-1][1] - bounds[-1][0] == 1:
        last = bounds.pop()
        bounds[-1] = (bounds[-1][0], last[1])
    return [list(topics[a:b]) for a, b in bounds]
