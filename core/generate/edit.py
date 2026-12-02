"""O‘qituvchi tahrirlagan savolni o‘qish va 1, 3, 4-qatlamlardan o‘tkazish."""
import json
import re

from core.textutil import BookVocab, to_latin
from core.validate import structure, language
from core.validate.dedup import DedupIndex, q_hash

CLOSED_FMT = ("Savol matni (bir yoki bir necha qator)\nA) …\nB) …\nC) …\nD) …\nJavob: B\nIzoh: … (ixtiyoriy)")
OPEN_FMT = ("Kirish: …\na) …\nJavob a: …\nb) …\nJavob b: …\nIzoh: … (ixtiyoriy)")
SHORT_FMT = "Savol matni\nJavob: …\nIzoh: … (ixtiyoriy)"


def edit_format(qtype: str) -> str | None:
    if qtype == "list_block":
        return None
    if qtype == "open_ab":
        return OPEN_FMT
    if qtype == "short_answer":
        return SHORT_FMT
    return CLOSED_FMT


def parse_edit(text: str, row) -> tuple[dict | None, str]:
    q = {"type": row["type"], "difficulty": row["difficulty"], "stem": row["stem"],
         "options": json.loads(row["options_override"] or row["options_json"] or "{}") if "options_override" in row.keys() else json.loads(row["options_json"] or "{}"),
         "answer": (row["answer_override"] if "answer_override" in row.keys() and row["answer_override"] else row["answer"]),
         "extra": json.loads(row["extra_json"] or "{}"), "explanation": row["explanation"] or "",
         "fact_ids": [], "source_pages": json.loads(row["source_pages"] or "[]")}
    lines = [l.rstrip() for l in text.strip().splitlines() if l.strip()]
    expl = [l for l in lines if re.match(r"^izoh\s*:", l, re.I)]
    if expl:
        q["explanation"] = re.sub(r"^izoh\s*:\s*", "", expl[0], flags=re.I)
        lines = [l for l in lines if l not in expl]
    t = row["type"]
    if t == "list_block":
        return None, "Bu turdagi savolni tahrirlab bo‘lmaydi — «Almashtirish» dan foydalaning."
    if t == "open_ab":
        ex = q["extra"]
        for l in lines:
            if m := re.match(r"^kirish\s*:\s*(.+)$", l, re.I):
                ex["intro"] = m.group(1)
            elif m := re.match(r"^javob\s*a\s*[:)]\s*(.+)$", l, re.I):
                ex["answer_a"], ex["alt_a"] = m.group(1).strip(), []
            elif m := re.match(r"^javob\s*b\s*[:)]\s*(.+)$", l, re.I):
                ex["answer_b"], ex["alt_b"] = m.group(1).strip(), []
            elif m := re.match(r"^a\)\s*(.+)$", l):
                ex["a"] = m.group(1)
            elif m := re.match(r"^b\)\s*(.+)$", l):
                ex["b"] = m.group(1)
            else:
                return None, f"Tushunilmadi: «{l}»"
        return q, ""
    stem, opts, ans = [], {}, None
    for l in lines:
        if m := re.match(r"^([A-Da-d])\s*[).]\s*(.+)$", l):
            opts[m.group(1).upper()] = m.group(2).strip()
        elif m := re.match(r"^javob\s*:\s*(.+)$", l, re.I):
            ans = m.group(1).strip()
        elif not opts:
            stem.append(l)
        else:
            return None, f"Tushunilmadi: «{l}»"
    if not stem or ans is None:
        return None, "Savol matni yoki «Javob:» qatori yo‘q."
    q["stem"] = " ".join(stem)
    if t == "short_answer":
        q["answer"] = ans
        q["extra"]["alternatives"] = []
        return q, ""
    if sorted(opts) != list("ABCD"):
        return None, "A, B, C, D variantlarining hammasi bo‘lishi kerak."
    q["options"], q["answer"] = opts, ans.upper()[:1]
    return q, ""


def check_edit(db, cfg, q: dict, row, tb_id: int, grade: int, subject: str) -> list[str]:
    q = language.normalize(q)
    if q.get("stem"):
        q["stem"] = structure.emphasize_negation(q["stem"])
    q["fact_ids"] = db.question_facts(row["id"]) or [0]
    errs = [e for e in structure.check(q) if not e.startswith("fact_ids")]
    pages = "\n".join(r[0] for r in db.q("SELECT text FROM pages WHERE textbook_id=?", (tb_id,)))
    errs += language.check(q, BookVocab(to_latin(pages) + "\n" + pages))
    idx = DedupIndex(db, grade, subject, cfg)
    idx.items = [i for i in idx.items if i["id"] != row["id"]]
    idx.hashes = {i["hash"] for i in idx.items}
    verdict, why, _ = idx.check(q)
    if verdict == "reject":
        errs.append("takror: " + why)
    return errs


def save_edit(db, row, test_id: int, q: dict):
    db.x("UPDATE questions SET stem=?, options_json=?, answer=?, extra_json=?, explanation=?, norm_hash=? WHERE id=?",
         (q["stem"], json.dumps(q["options"], ensure_ascii=False), q["answer"],
          json.dumps(q["extra"], ensure_ascii=False), q["explanation"], q_hash(q), row["id"]))
    db.x("UPDATE test_questions SET options_override=NULL, answer_override=NULL WHERE test_id=? AND question_id=?",
         (test_id, row["id"]))
