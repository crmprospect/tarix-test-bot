"""Tuzish jarayoni: tekshiruvchi bilan mos kelmagan savol testga tushmaydi, faktlar tugasa ochiq aytiladi."""
import json
import random

from tests.conftest import run
from tests.mockai import MockAI
from core.generate import engine, templates, variants
from llm.base import LLM, BudgetExceeded


def test_verifier_mismatch_never_in_test(db, cfg, textbook):
    ai = MockAI(wrong_verifier={"single"})

    async def nosleep(s):
        return None
    llm = LLM(cfg, db, ai.provider(), sleep=nosleep)
    tids = [t["id"] for t in db.topics(textbook)]
    spec = templates.custom_spec(6, {"single": 50, "short_answer": 50})
    b = engine.Builder(db, llm, cfg, textbook, tids, spec, rng=random.Random(0))
    res = run(b.run())
    assert all(s.question is None for s in b.slots if s.orig_type == "single")
    assert len(res["missing"]) == 3
    assert any("tekshiruvchi javobi" in r for r in res["stats"].reasons)
    rej = db.q("SELECT reject_reason FROM questions WHERE status='rejected'")
    assert rej and all(r[0] for r in rej)          # rad etilganlar sababi bilan saqlanadi


def test_outside_terms_rejected(db, cfg, textbook):
    ai = MockAI(outside_word="Ruminiya")

    async def nosleep(s):
        return None
    llm = LLM(cfg, db, ai.provider(), sleep=nosleep)
    tids = [t["id"] for t in db.topics(textbook)]
    b = engine.Builder(db, llm, cfg, textbook, tids, templates.custom_spec(4, {"single": 100}), rng=random.Random(0))
    res = run(b.run())
    assert any("darslikda yo‘q" in r and "Ruminiya" in r for r in res["stats"].reasons)
    assert all("Ruminiya" not in (s.question or {}).get("stem", "") for s in b.slots)


def test_shortage_reported(db, cfg, llm, textbook):
    tid = [db.topics(textbook)[0]["id"]]
    nf = len(db.facts(tid[0]))
    b = engine.Builder(db, llm, cfg, textbook, tid, templates.custom_spec(60, {"single": 100}), rng=random.Random(0))
    res = run(b.run())
    have = sum(1 for s in b.slots if s.question)
    assert have <= nf and res["missing"]
    assert any(s.failed_reason == "ishlatilmagan fakt qolmadi" for s in res["missing"])
    assert b.topics_short(res["missing"])


def test_milliy_full(db, cfg, llm, textbook):
    tids = [t["id"] for t in db.topics(textbook)]
    b = engine.Builder(db, llm, cfg, textbook, tids, templates.MILLIY_DEFAULT, rng=random.Random(2))
    res = run(b.run())
    test_id = b.save_draft({"textbook_id": textbook, "topic_ids": tids})
    rows = db.test_questions(test_id)
    positions = [r["position"] for r in rows]
    assert positions == sorted(positions)
    filled = sum(3 if r["type"] == "list_block" else 1 for r in rows)
    assert filled + sum(templates.POSITIONS.get(s.type, 1) for s in res["missing"]) == 45
    # har savolda sahifa raqami bor
    assert all(json.loads(r["source_pages"]) for r in rows)
    # bitta test ichida fakt bir marta
    fids = [f for r in rows for f in db.question_facts(r["id"])]
    assert len(fids) == len(set(fids))


def test_budget_stops(db, cfg, llm, textbook):
    db.set_setting("daily_budget", 0.0)
    tids = [t["id"] for t in db.topics(textbook)]
    b = engine.Builder(db, llm, cfg, textbook, tids, templates.custom_spec(5, {"single": 100}))
    try:
        run(b.run())
        assert False, "limit ishlamadi"
    except BudgetExceeded:
        pass


def test_mixed_copy(db, cfg, llm, textbook):
    tids = [t["id"] for t in db.topics(textbook)]
    b = engine.Builder(db, llm, cfg, textbook, tids, templates.custom_spec(10, {"single": 80, "short_answer": 20}),
                       rng=random.Random(1))
    run(b.run())
    t1 = b.save_draft({"textbook_id": textbook, "topic_ids": tids})
    variants.approve(db, t1)
    t2 = variants.mixed_copy(db, t1, random.Random(5))
    a = {r["id"]: r for r in db.test_questions(t1)}
    c = db.test_questions(t2)
    assert sorted(a) == sorted(r["id"] for r in c)
    for r in c:
        if r["options_override"]:
            o = json.loads(r["options_override"])
            orig = json.loads(a[r["id"]]["options_json"])
            assert o[r["answer_override"]] == orig[a[r["id"]]["answer"]]


def test_no_credits_is_fatal_and_clear():
    from llm.base import _is_fatal, _human_error

    class RateLimitError(Exception):
        pass
    e = RateLimitError("Error code: 429 - You have no credits remaining. Add credits to continue.")
    assert _is_fatal(e)
    assert "mablag‘ tugagan" in _human_error(e)
