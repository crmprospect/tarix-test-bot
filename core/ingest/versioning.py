"""Darslikning yangi nashri: mavzularni eski nashr bilan solishtirish (7.5)."""
import hashlib

from core.textutil import norm, text_similarity

UNCHANGED_SIM = 0.97     # matn deyarli bir xil — o‘zgarmagan deb hisoblanadi
TITLE_SIM = 0.75


def text_hash(text: str) -> str:
    import re
    t = re.sub(r"\[\[p\d+\]\]", " ", text or "")
    return hashlib.sha256(norm(t).encode("utf-8")).hexdigest()


def compare(old: list[dict], new: list[dict]) -> dict:
    """old/new: [{id, number, title, text, text_hash}]
    Qaytaradi: {'unchanged': [(old_id,new_id)], 'changed': [(old_id,new_id)], 'new': [new_id], 'removed': [old_id]}"""
    res = {"unchanged": [], "changed": [], "new": [], "removed": []}
    used_old = set()
    for n in new:
        best, score = None, 0.0
        for o in old:
            if o["id"] in used_old:
                continue
            if o.get("text_hash") and o["text_hash"] == n.get("text_hash"):
                best, score = o, 2.0
                break
            ts = text_similarity(o["title"], n["title"])
            if ts > score:
                best, score = o, ts
        if best is None or score < TITLE_SIM:
            res["new"].append(n["id"])
            continue
        used_old.add(best["id"])
        same = score == 2.0 or text_similarity(best.get("text", ""), n.get("text", "")) >= UNCHANGED_SIM
        res["unchanged" if same else "changed"].append((best["id"], n["id"]))
    res["removed"] = [o["id"] for o in old if o["id"] not in used_old]
    return res


def apply(db, old_tb_id: int, new_tb_id: int) -> dict:
    """Natijani bazaga yozish. Takrorlanmaslik nashrlar bo‘ylab ishlaydi, chunki savollar sinf+fan bo‘yicha
    solishtiriladi va o‘chirilmaydi."""
    old = [dict(r) for r in db.topics(old_tb_id)]
    new = [dict(r) for r in db.topics(new_tb_id)]
    res = compare(old, new)
    review = 0
    for o, n in res["unchanged"]:
        # faktlar, savollar va «ishlatilgan» belgilari yangi mavzuga o‘tadi
        db.x("UPDATE facts SET topic_id=? WHERE topic_id=?", (n, o))
        db.x("UPDATE questions SET topic_id=? WHERE topic_id=?", (n, o))
        reuse = db.val("SELECT reuse_allowed FROM topics WHERE id=?", (o,), 0)
        db.x("UPDATE topics SET facts_done=1, prev_topic_id=?, reuse_allowed=? WHERE id=?", (o, reuse, n))
        db.x("UPDATE topics SET status='archived' WHERE id=?", (o,))
    for o, n in res["changed"]:
        db.x("UPDATE facts SET status='outdated' WHERE topic_id=? AND status='active'", (o,))
        cur = db.x("UPDATE questions SET status='needs_review', reject_reason='darslik yangilandi' "
                   "WHERE status='approved' AND id IN (SELECT qf.question_id FROM question_facts qf "
                   "JOIN facts f ON f.id=qf.fact_id WHERE f.topic_id=?)", (o,))
        review += cur.rowcount
        db.x("UPDATE topics SET prev_topic_id=? WHERE id=?", (o, n))
        db.x("UPDATE topics SET status='archived' WHERE id=?", (o,))
    for o in res["removed"]:
        db.x("UPDATE topics SET status='archived' WHERE id=?", (o,))
    db.x("UPDATE textbooks SET is_active=0 WHERE id=?", (old_tb_id,))
    res["needs_review"] = review
    return res
