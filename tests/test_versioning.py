from core.ingest.versioning import compare, text_hash


def t(i, title, text):
    return {"id": i, "title": title, "text": text, "text_hash": text_hash(text)}


def test_compare():
    old = [t(1, "Fransiyada markazlashgan davlat", "matn bir " * 50),
           t(2, "Yuz yillik urush", "urush matni " * 50),
           t(3, "Angliya parlamenti", "parlament " * 50)]
    new = [t(11, "Fransiyada markazlashgan davlat", "matn bir " * 50),
           t(12, "Yuz yillik urush: sabablari", "butunlay yangi matn yozildi " * 40),
           t(14, "Ispaniyada reconquista", "yangi mavzu " * 50)]
    r = compare(old, new)
    assert r["unchanged"] == [(1, 11)]
    assert r["changed"] == [(2, 12)]
    assert r["new"] == [14]
    assert r["removed"] == [3]
