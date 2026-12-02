"""Darslikni mavzularga ajratish: qoidalar (sarlavha naqshlari, mundarija), kerak bo‘lsa AI yordamida."""
import re

PATTERNS = [
    re.compile(r"^\s*(\d{1,2})\s*[-–—]\s*(?:mavzu|МАВЗУ|мавзу)\b", re.I),       # 12-mavzu
    re.compile(r"^\s*§\s*(\d{1,2})\b\.?"),                                        # § 12.
    re.compile(r"^\s*(\d{1,2})\s*[-–—]\s*§"),                                     # 12-§
    re.compile(r"^\s*(\d{1,2})\s*[-–—]\s*(?:dars|дарс)\b", re.I),                # 12-dars
]


def _title_after(lines: list[str], idx: int, rest: str) -> str:
    rest = rest.strip(" .:-–—\t")
    if len(rest) >= 4:
        t = rest
    else:
        t = " ".join(x.strip() for x in lines[idx + 1: idx + 3] if x.strip())
    t = re.sub(r"[.\s…·]*\d{1,3}\s*$", "", t)      # mundarijadagi nuqtalar va sahifa raqami
    return re.sub(r"\s+", " ", t).strip()[:120]


def detect_topics(pages: list[str]) -> tuple[list[dict], str]:
    """Qaytaradi: (mavzular, ishonch) — ishonch: 'yuqori' / 'past'.
    Mavzu: {number, title, page_start, page_end} (PDF sahifalari, 1 dan)."""
    best: list[dict] = []
    for pat in PATTERNS:
        found, toc = {}, {}
        for i, text in enumerate(pages):
            lines = text.split("\n")
            hits = [(int(m.group(1)), j, ln[m.end():]) for j, ln in enumerate(lines) if (m := pat.match(ln))]
            if len(hits) >= 3:                     # mundarija sahifasi
                for n, j, rest in hits:
                    toc.setdefault(n, _title_after(lines, j, rest))
                continue
            for n, j, rest in hits:
                if n not in found:
                    found[n] = {"number": n, "page_start": i + 1, "title": _title_after(lines, j, rest)}
        seq = []
        for k in range(1, (max(found) if found else 0) + 1):
            if k not in found:
                break
            if seq and found[k]["page_start"] < seq[-1]["page_start"]:
                break
            seq.append(found[k])
        for t in seq:
            if toc.get(t["number"]) and len(toc[t["number"]]) >= 4:
                t["title"] = toc[t["number"]]
        if len(seq) > len(best):
            best = seq
    for j, t in enumerate(best):
        t["page_end"] = (best[j + 1]["page_start"] - 1) if j + 1 < len(best) else len(pages)
        t["page_end"] = max(t["page_end"], t["page_start"])
    conf = "yuqori" if len(best) >= 5 else "past"
    return best, conf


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
    heads = []
    for i, p in enumerate(pages, 1):
        lines = [l.strip() for l in p.splitlines() if l.strip()][:4]
        heads.append(f"[p{i}] " + " | ".join(lines)[:200])
    user = ("Quyida darslikning har bir sahifasidagi birinchi qatorlar berilgan ([pN] — PDF sahifa raqami). "
            "Darslikdagi mavzular (paragraflar) ro‘yxatini aniqlang: tartib raqami, nomi (darslikdagidek) va "
            "boshlanish sahifasi. Kirish, mundarija, lug‘at, savol-topshiriqlar sahifalarini mavzu deb olmang.\n\n"
            + "\n".join(heads))
    data = await llm.json("mavzularni ajratish", system="Siz darslik tuzilishini aniqlovchi yordamchisiz.",
                          user=user, tool_name="save_topics", schema=TOPICS_SCHEMA, max_tokens=6000)
    ts = sorted((t for t in data.get("topics", []) if 1 <= int(t.get("page_start", 0)) <= len(pages)),
                key=lambda t: int(t["page_start"]))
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
