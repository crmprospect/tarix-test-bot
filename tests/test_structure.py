from core.validate import structure


def q(**kw):
    base = {"type": "single", "stem": "Fransiyada General shtatlar qachon chaqirildi?",
            "options": {"A": "1302-yil", "B": "1328-yil", "C": "1337-yil", "D": "1358-yil"}, "answer": "A",
            "extra": {}, "fact_ids": [1]}
    base.update(kw)
    return base


def test_ok():
    assert structure.check(q()) == []


def test_four_options_required():
    assert structure.check(q(options={"A": "1", "B": "2", "C": "3"}))


def test_answer_letter():
    assert any("javob" in e for e in structure.check(q(answer="E")))


def test_duplicate_options():
    assert any("takror" in e for e in structure.check(q(options={"A": "1302-yil", "B": "1302-yil", "C": "x", "D": "y"})))


def test_forbidden_options():
    for bad in ("Barcha javoblar to‘g‘ri", "Hech biri", "A va B"):
        errs = structure.check(q(options={"A": "1302-yil", "B": "1328-yil", "C": "1337-yil", "D": bad}))
        assert any("taqiqlangan" in e for e in errs), bad


def test_length_balance():
    errs = structure.check(q(options={"A": "Filipp IV hukmronligi davrida General shtatlar chaqirildi", "B": "1328",
                                      "C": "1337", "D": "1358"}))
    assert any("uzun" in e for e in errs)


def test_answer_in_stem():
    errs = structure.check(q(stem="Filipp IV qaysi davlat qiroli edi?",
                             options={"A": "Filipp IV", "B": "Angliya", "C": "Ispaniya", "D": "Portugaliya"}))
    assert any("savol matnida" in e for e in errs)


def test_negation_bold():
    assert structure.emphasize_negation("Qaysi javob noto‘g‘ri?") == "Qaysi javob **noto‘g‘ri**?"
    assert structure.emphasize_negation("Qaysi biri **emas**?") == "Qaysi biri **emas**?"


def test_matching_rules():
    base = dict(type="matching", stem="Moslashtiring", options={"A": "1-a, 2-b, 3-c", "B": "1-b, 2-a, 3-c",
                                                                 "C": "1-c, 2-b, 3-a", "D": "1-a, 2-c, 3-b"})
    ok = q(**base, extra={"left": ["x", "y", "z"], "right": ["a", "b", "c", "d"], "pairs": {"1": "a", "2": "b", "3": "c"}})
    assert structure.check(ok) == []
    same_size = q(**base, extra={"left": ["x", "y", "z"], "right": ["a", "b", "c"], "pairs": {"1": "a", "2": "b", "3": "c"}})
    assert any("ortiq" in e for e in structure.check(same_size))
    not_unique = q(**base, extra={"left": ["x", "y", "z"], "right": ["a", "b", "c", "d"], "pairs": {"1": "a", "2": "a", "3": "c"}})
    assert any("ikki marta" in e for e in structure.check(not_unique))


def test_chronology_rules():
    facts = {1: {"content": "1302-yil General shtatlar", "quote": ""}, 2: {"content": "1337-yil urush", "quote": ""},
             3: {"content": "1358-yil Jakeriya", "quote": ""}, 4: {"content": "1453-yil urush tugadi", "quote": ""}}
    base = dict(type="chronology", stem="Ketma-ketlik", fact_ids=[1, 2, 3, 4],
                options={"A": "1, 2, 3, 4", "B": "2, 1, 3, 4", "C": "4, 3, 2, 1", "D": "3, 1, 2, 4"})
    ok = q(**base, extra={"sequence_items": ["a", "b", "c", "d"], "dates": ["1302", "1337", "1358", "1453"],
                          "correct_order": [1, 2, 3, 4]})
    assert structure.check(ok, facts) == []
    same = q(**base, extra={"sequence_items": ["a", "b", "c", "d"], "dates": ["1302", "1302", "1358", "1453"],
                            "correct_order": [1, 2, 3, 4]})
    assert any("bir xil sanali" in e for e in structure.check(same, facts))
    outside = q(**base, extra={"sequence_items": ["a", "b", "c", "d"], "dates": ["1302", "1337", "1358", "1500"],
                               "correct_order": [1, 2, 3, 4]})
    assert any("faktlarda yo‘q" in e for e in structure.check(outside, facts))


def test_facts_must_be_assigned():
    assert any("berilmagan" in e for e in structure.check(q(fact_ids=[7]), {1: {}}))


def test_source_excerpt_must_be_verbatim():
    book = "Qirol Ioann «Erkinlikning buyuk xartiyasi» ga imzo chekishga majbur bo‘ldi va bu hujjat muhim edi."
    good = q(type="source_based", extra={"source_excerpt": "Qirol Ioann «Erkinlikning buyuk xartiyasi» ga imzo chekishga majbur bo‘ldi"})
    bad = q(type="source_based", extra={"source_excerpt": "Qirol Genrix butun Yevropani bosib olib imperator bo‘ldi"})
    assert structure.check(good, None, book) == []
    assert any("aynan" in e for e in structure.check(bad, None, book))


def test_open_and_list_block():
    lb = {"type": "list_block", "stem": "", "options": {}, "answer": "", "fact_ids": [1],
          "extra": {"list_items": {k: f"band {k}" for k in "ABCDEF"},
                    "sub": [{"stem": "s1", "answer": "A"}, {"stem": "s2", "answer": "A"}, {"stem": "s3", "answer": "C"}]}}
    assert any("har xil" in e for e in structure.check(lb))
    op = {"type": "open_ab", "stem": "", "options": {}, "answer": "", "fact_ids": [1],
          "extra": {"intro": "x", "a": "Kim?", "b": "Qachon?", "answer_a": "Filipp IV", "answer_b": ""}}
    assert any("answer_b" in e for e in structure.check(op))
