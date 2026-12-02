from core.textutil import fix_apostrophes, has_cyrillic, BookVocab, norm_hash
from core.validate import language


def test_apostrophes():
    assert fix_apostrophes("O'zbekiston g`arbiy ma'no bog'") == "O‘zbekiston g‘arbiy ma’no bog‘"
    assert fix_apostrophes("Oʻzbek maʼrifat") == "O‘zbek ma’rifat"


def test_cyrillic_detected():
    q = {"type": "single", "stem": "Qaysi davlat Амир Темур asos solgan?", "options": {"A": "a", "B": "b", "C": "c", "D": "d"},
         "answer": "A", "extra": {}}
    assert any("kirill" in e for e in language.check(q))
    assert not has_cyrillic("O‘zbekiston")


def test_outside_terms():
    vocab = BookVocab("Napoleon Bonapart 1804-yilda Fransiya imperatori bo‘ldi. Avstriya va Prussiya qarshi chiqdi.")
    q = {"type": "single", "stem": "Napoleonning imperator bo‘lgan yili?", "options": {"A": "1804", "B": "1812",
         "C": "Avstriyada", "D": "Ruminiya"}, "answer": "A", "extra": {}}
    errs = language.check(q, vocab)
    assert errs and "1812" in errs[0] and "Ruminiya" in errs[0]


def test_normalize_and_hash():
    q = {"type": "single", "stem": "G'arb", "options": {"A": "o'g'il"}, "answer": "A", "extra": {"a": "ma'no"}, "explanation": ""}
    language.normalize(q)
    assert q["stem"] == "G‘arb" and q["options"]["A"] == "o‘g‘il" and q["extra"]["a"] == "ma’no"
    assert norm_hash("Kim  edi?", {"A": "x", "B": "y"}) == norm_hash("kim edi", {"B": "y", "A": "x"})
