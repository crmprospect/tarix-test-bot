"""4-qatlam: til. Kirill aralashmasi rad etiladi, apostroflar avtomatik bir xil qilinadi,
darslikda yo‘q atoqli ot va yillar topiladi."""
from core.textutil import fix_apostrophes, has_cyrillic, BookVocab
from core.generate.schema import full_text


def _walk(obj, fn):
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, list):
        return [_walk(x, fn) for x in obj]
    if isinstance(obj, dict):
        return {k: _walk(v, fn) for k, v in obj.items()}
    return obj


def normalize(q: dict) -> dict:
    """Barcha matnlarda o‘ g‘ va tutuq belgisini U+2018 / U+2019 ga keltirish."""
    for k in ("stem", "explanation"):
        q[k] = fix_apostrophes(q.get(k, ""))
    q["options"] = _walk(q.get("options") or {}, fix_apostrophes)
    q["extra"] = _walk(q.get("extra") or {}, fix_apostrophes)
    if isinstance(q.get("answer"), str) and q["type"] == "short_answer":
        q["answer"] = fix_apostrophes(q["answer"])
    return q


def check(q: dict, vocab: BookVocab | None = None) -> list[str]:
    txt = full_text(q)
    errs = []
    if has_cyrillic(txt):
        errs.append("kirill harflari aralashgan")
    if vocab is not None:
        bad = vocab.foreign_terms(txt)
        if bad:
            errs.append("darslikda yo‘q nom/yil: " + ", ".join(bad[:5]))
    return errs
