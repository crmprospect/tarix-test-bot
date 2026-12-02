"""10-bo‘lim: takrorlanmaslik qoidalari."""
import json
import random

from tests.conftest import run, make_textbook, synthetic_pages
from core.generate import engine, templates, variants
from core.validate.dedup import DedupIndex, fact_allowed, q_hash, used_types
from db.database import now


def store(db, q, status="approved", grade=9, subject="Jahon tarixi", facts=()):
    qid = db.insert("questions", topic_id=None, grade=grade, subject=subject, type=q["type"], difficulty="o‘rta",
                    stem=q["stem"], options_json=json.dumps(q["options"]), answer=q["answer"],
                    extra_json=json.dumps(q.get("extra", {})), explanation="", source_pages="[]",
                    norm_hash=q_hash(q), status=status, created_at=now())
    for f in facts:
        db.insert("question_facts", question_id=qid, fact_id=f)
    return qid


Q = {"type": "single", "stem": "Fransiyada General shtatlar birinchi marta qachon chaqirildi?",
     "options": {"A": "1302-yilda", "B": "1328-yilda", "C": "1337-yilda", "D": "1358-yilda"}, "answer": "A", "extra": {}}


def test_exact_duplicate(db, cfg):
    store(db, Q)
    q2 = dict(Q, options={"A": "1358-yilda", "B": "1302-yilda", "C": "1337-yilda", "D": "1328-yilda"}, answer="B")
    q2["stem"] = "Fransiyada  General shtatlar birinchi marta qachon chaqirildi"   # tinish/bo‘shliq farqi
    verdict, why, _ = DedupIndex(db, 9, "Jahon tarixi", cfg).check(q2)
    assert verdict == "reject" and "aynan" in why


def test_semantic_duplicate(db, cfg):
    store(db, Q)
    q2 = dict(Q, stem="Fransiyada General shtatlar ilk bor qachon chaqirilgan edi?")
    verdict, _, _ = DedupIndex(db, 9, "Jahon tarixi", cfg).check(q2)
    assert verdict in ("reject", "review")
    other = dict(Q, stem="Yuz yillik urush qaysi yili boshlangan?", options={"A": "1337", "B": "1302", "C": "1453", "D": "1358"})
    assert DedupIndex(db, 9, "Jahon tarixi", cfg).check(other)[0] == "ok"


def test_embedding_thresholds(db, cfg):
    store(db, Q)
    idx = DedupIndex(db, 9, "Jahon tarixi", cfg)
    idx.items[0]["emb"] = [1.0, 0.0, 0.0]
    q2 = dict(Q, stem="Boshqa so‘zlar bilan yozilgan savol")
    assert idx.check(q2, emb=[0.99, 0.05, 0.0])[0] == "reject"
    assert idx.check(q2, emb=[0.86, 0.5, 0.0])[0] == "review"
    assert idx.check(q2, emb=[0.2, 0.9, 0.3])[0] == "ok"


def test_fact_rules():
    assert fact_allowed([], "single", False, False)
    assert not fact_allowed([], "single", True, True)                 # bitta testda bir marta
    assert not fact_allowed(["single"], "matching", False, False)     # ruxsatsiz qayta ishlatish yo‘q
    assert fact_allowed(["single"], "matching", False, True)          # ruxsat bilan boshqa turda
    assert not fact_allowed(["single"], "single", False, True)        # bir turda faqat bir marta
    assert not fact_allowed(["single", "matching"], "chronology", False, True)   # ko‘pi bilan 2 tur


def test_within_test_pool(db, cfg):
    idx = DedupIndex(db, 9, "Jahon tarixi", cfg)
    pool = [{"hash": q_hash(Q), "ng": None, "emb": None, "text": "", "id": -1}]
    assert idx.check(Q, extra_pool=pool)[0] == "reject"


def test_cancelled_draft_not_repeated(db, cfg):
    qid = store(db, Q, status="draft", facts=[5])
    tid = db.insert("tests", title="t", params_json="{}", status="draft", created_at=now())
    db.insert("test_questions", test_id=tid, question_id=qid, position=1)
    assert used_types(db, 5) == ["single"]
    variants.cancel(db, tid)
    assert used_types(db, 5) == []                                   # fakt bo‘shadi
    assert DedupIndex(db, 9, "Jahon tarixi", cfg).check(Q)[0] == "reject"   # lekin savol matni qayta chiqmaydi


def test_generation_rejects_not_blocking(db, cfg):
    store(db, Q, status="rejected")    # tekshiruvdan o‘tmagan savol bloklamaydi
    db.x("UPDATE questions SET reject_reason='faktga moslik: ...'")
    assert DedupIndex(db, 9, "Jahon tarixi", cfg).check(Q)[0] == "ok"


def test_across_editions(db, cfg, llm):
    tb1 = make_textbook(db, llm, synthetic_pages(seed=1), year=2020)
    store(db, Q)                                       # 1-nashr davridagi savol
    tb2 = make_textbook(db, llm, synthetic_pages(seed=1), year=2024)
    assert db.textbook(tb1)["is_active"] == 0
    assert DedupIndex(db, 9, "Jahon tarixi", cfg).check(Q)[0] == "reject"


def test_five_tests_no_repeat(db, cfg, llm, textbook):
    """Bir mavzudan ketma-ket 5 marta: birorta savol aynan/ma’no jihatdan takrorlanmaydi, fakt qayta ishlatilmaydi."""
    tids = [t["id"] for t in db.topics(textbook)]
    spec = templates.custom_spec(8, {"single": 60, "chronology": 20, "short_answer": 20})
    for k in range(5):
        b = engine.Builder(db, llm, cfg, textbook, tids, spec, rng=random.Random(k))
        run(b.run())
        test_id = b.save_draft({"textbook_id": textbook, "topic_ids": tids})
        variants.approve(db, test_id)
    rows = db.q("SELECT * FROM questions WHERE status='approved'")
    assert len(rows) >= 36
    hashes = [r["norm_hash"] for r in rows]
    assert len(hashes) == len(set(hashes))
    used = db.q("SELECT fact_id, COUNT(*) c FROM fact_usage GROUP BY fact_id HAVING c>1")
    assert not used
    # ma’no takrori: yangi savollar bir-biriga juda o‘xshamasin
    from core.textutil import text_similarity
    from core.generate.schema import stem_text
    texts = [stem_text({"type": r["type"], "stem": r["stem"], "options": json.loads(r["options_json"]), "answer": r["answer"],
                        "extra": json.loads(r["extra_json"])}) for r in rows]
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            assert text_similarity(texts[i], texts[j]) < 0.88
