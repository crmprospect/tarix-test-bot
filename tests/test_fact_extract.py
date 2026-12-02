from core.ingest.facts import verify_facts
from core.ingest.topics import topic_text

PAGES = ["", "1302-yilda Filipp IV birinchi marta General shtatlarni chaqirdi. Ular uch toifadan iborat edi.",
         "Yuz yillik urush 1337-yilda boshlandi va 1453-yilda tugadi."]


def test_quote_not_in_text_rejected():
    marked = topic_text(PAGES, 2, 3)
    raw = [
        {"kind": "sana", "sphere": "siyosiy", "content": "1302 — General shtatlar", "quote": "1302-yilda Filipp IV birinchi marta General shtatlarni chaqirdi", "page": 2},
        {"kind": "sana", "sphere": "siyosiy", "content": "1340 — Slyuys jangi", "quote": "1340-yilda Slyuys yonida dengiz jangi bo‘ldi", "page": 3},
        {"kind": "voqea", "sphere": "siyosiy", "content": "Urush tugadi", "quote": "Yuz yillik urush 1337-yilda boshlandi va 1453-yilda tugadi", "page": 2},
    ]
    ok, rej = verify_facts(raw, marked, PAGES)
    assert rej == 1
    assert [f["content"] for f in ok] == ["1302 — General shtatlar", "Urush tugadi"]
    assert ok[1]["page_no"] == 3          # sahifa iqtibos turgan joyga tuzatiladi


def test_ocr_spacing_tolerated():
    pages = ["", "Yuz yil lik urush 1337 - yilda bosh-\nlandi."]
    ok, rej = verify_facts([{"kind": "sana", "sphere": "siyosiy", "content": "1337 — urush",
                             "quote": "Yuz yillik urush 1337-yilda boshlandi", "page": 2}], topic_text(pages, 2, 2), pages)
    assert len(ok) == 1 and rej == 0


def test_bad_kind_rejected():
    ok, rej = verify_facts([{"kind": "fikr", "sphere": "siyosiy", "content": "x", "quote": PAGES[1][:60], "page": 2}],
                           topic_text(PAGES, 2, 2), PAGES)
    assert not ok and rej == 1
