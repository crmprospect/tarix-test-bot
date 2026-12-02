import random
from collections import Counter

from core.validate import balance as bal


def make(n):
    return [{"type": "single", "options": {"A": f"to‘g‘ri {i}", "B": f"x{i}", "C": f"y{i}", "D": f"z{i}"},
             "answer": "A", "extra": {}} for i in range(n)]


def test_distribution_and_runs():
    for seed in range(20):
        qs = make(32)
        bal.balance(qs, random.Random(seed))
        letters = bal.answer_letters(qs)
        c = Counter(letters)
        assert all(0.2 <= c[k] / 32 <= 0.3 for k in "ABCD"), c
        assert bal.max_run(letters) <= 3


def test_answer_recomputed_after_shuffle():
    qs = make(30)
    bal.balance(qs, random.Random(1))
    for i, q in enumerate(qs):
        assert q["options"][q["answer"]] == f"to‘g‘ri {i}"
        assert len(set(q["options"].values())) == 4


def test_list_block_remap():
    q = {"type": "list_block", "options": {}, "answer": "",
         "extra": {"list_items": {k: f"band {k}" for k in "ABCDEF"},
                   "sub": [{"stem": "1", "answer": "A"}, {"stem": "2", "answer": "B"}, {"stem": "3", "answer": "C"}]}}
    before = [q["extra"]["list_items"][s["answer"]] for s in q["extra"]["sub"]]
    bal.remap_list_block(q, random.Random(3))
    after = [q["extra"]["list_items"][s["answer"]] for s in q["extra"]["sub"]]
    assert before == after


def test_leak_detection():
    a = {"type": "single", "stem": "Yuz yillik urushda kim g‘alaba qozondi?",
         "options": {"A": "Janna d’Ark", "B": "Eduard III", "C": "Filipp VI", "D": "Karl V"}, "answer": "A", "extra": {}}
    b = {"type": "single", "stem": "Orlean shahrini Janna d’Ark ozod qilgan yil?",
         "options": {"A": "1429", "B": "1430", "C": "1431", "D": "1453"}, "answer": "A", "extra": {}}
    assert bal.leaks([a, b]) == [1]
