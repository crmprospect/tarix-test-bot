"""Qoralamani tasdiqlash/bekor qilish va «aralash nusxa» varianti."""
import json
import random

from db.database import now
from core.validate import balance as bal

OPEN = ("open_ab", "short_answer")


def approve(db, test_id: int):
    rows = db.test_questions(test_id)
    with db.lock:
        for r in rows:
            db.conn.execute("UPDATE questions SET status='approved', reject_reason=NULL WHERE id=?", (r["id"],))
            for fid in db.question_facts(r["id"]):
                db.conn.execute("INSERT INTO fact_usage(fact_id,question_type,question_id,test_id,used_at) VALUES(?,?,?,?,?)",
                                (fid, r["type"], r["id"], test_id, now()))
        db.conn.execute("UPDATE tests SET status='final' WHERE id=?", (test_id,))
        db.conn.commit()


def cancel(db, test_id: int, reason: str = "qoralama: bekor qilindi"):
    """10.6: savollar rejected, faktlar bo‘shaydi, lekin matnlar qoladi va keyin yana chiqmaydi."""
    with db.lock:
        db.conn.execute("UPDATE questions SET status='rejected', reject_reason=? WHERE id IN "
                        "(SELECT question_id FROM test_questions WHERE test_id=?) AND status='draft'", (reason, test_id))
        db.conn.execute("UPDATE tests SET status='cancelled' WHERE id=?", (test_id,))
        db.conn.commit()


def expire_drafts(db, days: int = 7) -> list[int]:
    from datetime import datetime, timedelta, timezone
    lim = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    ids = [r[0] for r in db.q("SELECT id FROM tests WHERE status='draft' AND created_at<?", (lim,))]
    for i in ids:
        cancel(db, i, "qoralama: 7 kun ichida tasdiqlanmadi")
    return ids


def mixed_copy(db, test_id: int, rng: random.Random | None = None) -> int:
    """Shu savollar, boshqa tartibda, variantlari aralashtirilgan holda (javob qayta hisoblanadi)."""
    rng = rng or random.Random()
    t = db.one("SELECT * FROM tests WHERE id=?", (test_id,))
    root = t["parent_test_id"] or test_id
    vno = db.val("SELECT MAX(variant_no) FROM tests WHERE id=? OR parent_test_id=?", (root, root), 1) + 1
    rows = db.test_questions(test_id)
    qs = []
    for r in rows:
        q = {"id": r["id"], "type": r["type"], "options": json.loads(r["options_json"] or "{}"),
             "answer": r["answer"], "extra": json.loads(r["extra_json"] or "{}")}
        qs.append(q)
    closed = [q for q in qs if q["type"] not in OPEN + ("list_block",)]
    lb = [q for q in qs if q["type"] == "list_block"]
    op = [q for q in qs if q["type"] in OPEN]
    rng.shuffle(closed)
    rng.shuffle(op)
    bal.balance(closed + lb, rng)
    new_id = db.insert("tests", title=t["title"], params_json=t["params_json"], status="final", variant_no=vno,
                       parent_test_id=root, created_at=now(), chat_id=t["chat_id"])
    pos = 1
    for q in closed + lb + op:
        ov = ans = None
        if q["type"] == "list_block":
            ov = json.dumps(q["extra"], ensure_ascii=False)
        elif q["type"] not in OPEN:
            ov, ans = json.dumps(q["options"], ensure_ascii=False), q["answer"]
        db.insert("test_questions", test_id=new_id, question_id=q["id"], position=pos,
                  options_override=ov, answer_override=ans)
        pos += 3 if q["type"] == "list_block" else 1
    return new_id
