"""Test andozalari. Andoza — bo‘limlar ro‘yxati; har bo‘limda o‘rinlar (slot): savol turi + soha.
Andozalar bazada JSON ko‘rinishida saqlanadi — yangi format qo‘shish uchun kod o‘zgartirilmaydi."""
import json

from db.database import now

# Savol turlari: kod -> (nomi, nechta fakt kerak (min, max), qaysi fakt turlari afzal)
TYPES = {
    "single":          ("Bir javobli yopiq",             (1, 1), None),
    "identify":        ("Shaxs/davlat/voqeani aniqlash", (2, 3), ("shaxs", "voqea", "joy", "hujjat")),
    "multi_statement": ("Fikrlar tahlili",               (3, 4), None),
    "matching":        ("Moslashtirish",                 (3, 4), ("shaxs", "atama", "hujjat", "joy", "voqea")),
    "chronology":      ("Xronologik tartib",             (4, 5), ("sana",)),
    "earliest_latest": ("Eng avval / eng keyin",         (4, 4), ("sana",)),
    "cause_effect":    ("Sabab-oqibat",                  (1, 2), ("sabab-oqibat", "voqea")),
    "source_based":    ("Manba bilan ishlash",           (1, 1), ("hujjat",)),
    "venn":            ("Eyler-Venn diagrammasi",        (4, 5), None),
    "table_match":     ("Voqea — natija jadvali",        (3, 4), ("voqea", "sabab-oqibat")),
    "list_block":      ("Umumiy ro‘yxatdan tanlash (A–F)", (3, 3), None),
    "open_ab":         ("Ochiq savol (a, b)",            (2, 2), None),
    "short_answer":    ("Ochiq (qisqa javob)",           (1, 1), None),
}
CLOSED = {k for k in TYPES if k not in ("list_block", "open_ab", "short_answer")}
OPEN = {"open_ab", "short_answer"}
# bitta yozuv nechta raqamni egallaydi
POSITIONS = {"list_block": 3}


def _s(t, sphere, n=1):
    return [{"type": t, "sphere": sphere}] * n


MILLIY_DEFAULT = {
    "name": "Milliy sertifikat (45 ta)",
    "kind": "milliy",
    "sections": [
        {"title": "1–32-topshiriqlar. To‘g‘ri javobni tanlang", "columns": 2,
         "slots": (_s("single", "siyosiy", 8) + _s("identify", "siyosiy", 2) + _s("multi_statement", "siyosiy", 2)
                   + _s("matching", "siyosiy", 2) + _s("chronology", "siyosiy", 2) + _s("venn", "siyosiy")
                   + _s("earliest_latest", "siyosiy") + _s("cause_effect", "siyosiy") + _s("source_based", "siyosiy")
                   # 21–26 ijtimoiy-iqtisodiy
                   + _s("single", "ijtimoiy-iqtisodiy", 3) + _s("multi_statement", "ijtimoiy-iqtisodiy")
                   + _s("table_match", "ijtimoiy-iqtisodiy") + _s("cause_effect", "ijtimoiy-iqtisodiy")
                   # 27–32 madaniyat
                   + _s("single", "madaniyat", 3) + _s("identify", "madaniyat") + _s("matching", "madaniyat")
                   + _s("multi_statement", "madaniyat"))},
        {"title": "33–35-topshiriqlar. Mos javobni A–F ro‘yxatidan tanlang", "columns": 1,
         "slots": _s("list_block", "siyosiy")},
        {"title": "36–45-topshiriqlar. Ochiq savollar — javobni yozing", "columns": 1,
         "slots": _s("open_ab", "siyosiy", 9) + _s("open_ab", "ijtimoiy-iqtisodiy")},
    ],
}


def slot_count(spec) -> int:
    return sum(POSITIONS.get(s["type"], 1) for sec in spec["sections"] for s in sec["slots"])


def custom_spec(n: int, mix: dict[str, int], difficulty: str = "aralash") -> dict:
    """Qo‘lda: n ta savol, mix — turlar ulushi foizda ({'single': 70, 'matching': 10, ...})."""
    mix = {k: v for k, v in mix.items() if k in TYPES and v > 0 and k != "list_block"} or {"single": 100}
    tot = sum(mix.values())
    counts = {k: int(n * v / tot) for k, v in mix.items()}
    rest = n - sum(counts.values())
    for k in sorted(mix, key=lambda k: -(n * mix[k] / tot - counts[k]))[:rest]:
        counts[k] += 1
    closed, opened = [], []
    spheres = ["siyosiy", "siyosiy", "siyosiy", "ijtimoiy-iqtisodiy", "madaniyat"]
    i = 0
    # turlarni aralashtirib joylash
    order = []
    while any(counts.values()):
        for k in list(counts):
            if counts[k]:
                order.append(k)
                counts[k] -= 1
    for k in order:
        slot = {"type": k, "sphere": spheres[i % 5]}
        i += 1
        (opened if k in OPEN else closed).append(slot)
    secs = []
    if closed:
        secs.append({"title": "To‘g‘ri javobni tanlang", "columns": 2, "slots": closed})
    if opened:
        secs.append({"title": "Ochiq savollar — javobni yozing", "columns": 1, "slots": opened})
    return {"name": f"{n} ta savol", "kind": "custom", "difficulty": difficulty, "sections": secs}


def ensure_default(db):
    if not db.one("SELECT id FROM templates WHERE name=?", (MILLIY_DEFAULT["name"],)):
        db.insert("templates", name=MILLIY_DEFAULT["name"], spec_json=json.dumps(MILLIY_DEFAULT, ensure_ascii=False),
                  is_default=1, approved=0, created_at=now())


def milliy_template(db) -> dict | None:
    """Tasdiqlangan Milliy andoza (bo‘lmasa None — to‘liq variant rejimi yopiq)."""
    r = db.one("SELECT spec_json FROM templates WHERE approved=1 ORDER BY is_default DESC, id DESC LIMIT 1")
    return json.loads(r[0]) if r else None


def describe(spec) -> str:
    lines = [f"<b>{spec.get('name', 'Andoza')}</b> — jami {slot_count(spec)} ta topshiriq"]
    pos = 1
    for sec in spec["sections"]:
        n = sum(POSITIONS.get(s["type"], 1) for s in sec["slots"])
        cnt = {}
        for s in sec["slots"]:
            cnt[s["type"]] = cnt.get(s["type"], 0) + 1
        kinds = ", ".join(f"{TYPES[k][0].lower()} — {v}" for k, v in cnt.items())
        lines.append(f"• {pos}–{pos + n - 1}: {kinds} ({sec.get('columns', 1)} ustun)")
        pos += n
    return "\n".join(lines)
