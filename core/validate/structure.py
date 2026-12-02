"""1-qatlam: tuzilish tekshiruvi (kod bilan, AI siz)."""
import re

from core.textutil import norm, quote_in_text

L4 = ["A", "B", "C", "D"]
L6 = ["A", "B", "C", "D", "E", "F"]
FORBIDDEN = ["barcha javoblar", "hammasi to‘g‘ri", "hammasi to'g'ri", "barchasi to‘g‘ri", "barchasi to'g'ri",
             "hech biri", "hech qaysi", "a va b", "b va c", "a va c", "c va d", "b va d", "a va d",
             "to‘g‘ri javob yo‘q", "to'g'ri javob yo'q", "barcha variantlar"]
NEG = re.compile(r"(?<![\*\w])(noto‘g‘ri|noto'g'ri|emas|xato|mos\s+kelmaydi|mos\s+emas|tegishli\s+emas|"
                 r"uchramaydi|aloqador\s+emas|yo‘q|yo'q)(?![\*\w])", re.I)


def emphasize_negation(stem: str) -> str:
    """Inkor so‘zini **qalin** qilish (avtomatik tuzatish)."""
    return NEG.sub(lambda m: f"**{m.group(1)}**", stem)


def _closed_checks(q: dict) -> list[str]:
    errs = []
    o = q.get("options") or {}
    if sorted(o) != L4:
        return ["aynan 4 ta variant (A–D) bo‘lishi kerak"]
    vals = [str(v).strip() for v in o.values()]
    if any(not v for v in vals):
        errs.append("bo‘sh variant bor")
    if len({norm(v) for v in vals}) < 4:
        errs.append("variantlar takrorlangan")
    if q.get("answer") not in L4:
        errs.append("javob A–D dan biri emas")
    for v in vals:
        nv = norm(v)
        if any(nv == norm(f) or nv.startswith(norm(f) + " ") for f in FORBIDDEN):
            errs.append(f"taqiqlangan variant: «{v}»")
    lens = sorted(len(v) for v in vals)
    if lens[-1] > 18 and lens[-1] > 2 * max(1, lens[-2]):
        errs.append("eng uzun variant boshqalaridan 2 baravardan uzun")
    # savol matnida to‘g‘ri javob
    if q.get("answer") in o and q["type"] in ("single", "identify", "cause_effect", "source_based"):
        a = norm(o[q["answer"]])
        stem = norm(q.get("stem", "") + " " + (q.get("extra") or {}).get("description", ""))
        if len(a) >= 4 and re.search(r"\b" + re.escape(a) + r"\b", stem):
            errs.append("to‘g‘ri javob savol matnida yozilgan")
    return errs


def _combo_options(q, pattern) -> list[str]:
    errs = []
    for k, v in (q.get("options") or {}).items():
        if not re.search(pattern, v):
            errs.append(f"{k} variant shakli noto‘g‘ri: «{v}»")
            break
    return errs


def check(q: dict, fact_rows: dict[int, dict] | None = None, book_text: str | None = None) -> list[str]:
    """Xatolar ro‘yxati (bo‘sh — o‘tdi). fact_rows: {fact_id: {content, quote, page_no}}."""
    t = q["type"]
    ex = q.get("extra") or {}
    errs = []
    if not str(q.get("stem", "")).strip() and t not in ("list_block", "open_ab"):
        errs.append("savol matni bo‘sh")
    if not q.get("fact_ids"):
        errs.append("fact_ids yo‘q")
    if fact_rows is not None:
        bad = [f for f in q.get("fact_ids", []) if f not in fact_rows]
        if bad:
            errs.append(f"berilmagan faktlarga tayangan: {bad}")
    if t not in ("list_block", "open_ab", "short_answer"):
        errs += _closed_checks(q)
    if t == "identify" and len(str(ex.get("description", ""))) < 30:
        errs.append("tavsif (extra.description) yo‘q")
    if t == "multi_statement":
        st = ex.get("statements") or []
        if not 3 <= len(st) <= 6:
            errs.append("fikrlar soni 3–6 bo‘lishi kerak")
        errs += _combo_options(q, r"^\s*\d(\s*[,;]\s*\d)+\s*$|^\s*\d\s*$")
    if t == "matching":
        left, right, pairs = ex.get("left") or [], ex.get("right") or [], ex.get("pairs") or {}
        if not (3 <= len(left) <= 5):
            errs.append("moslashtirish: chapda 3–5 element bo‘lsin")
        if len(right) <= len(left):
            errs.append("moslashtirish: o‘ng ustunda chapdan kamida bitta ortiq element bo‘lsin")
        if sorted(map(str, pairs)) != [str(i) for i in range(1, len(left) + 1)]:
            errs.append("moslashtirish: har bir chap element uchun juftlik yo‘q")
        elif len(set(pairs.values())) != len(pairs):
            errs.append("moslashtirish: bir o‘ng element ikki marta ishlatilgan")
        errs += _combo_options(q, r"\d\s*[-–]\s*[a-z]")
    if t in ("chronology", "earliest_latest"):
        items, dates = ex.get("sequence_items") or [], [str(d) for d in ex.get("dates") or []]
        need = (4, 5) if t == "chronology" else (4, 5)
        if not need[0] <= len(items) <= need[1]:
            errs.append("ketma-ketlik: 4–5 voqea bo‘lishi kerak")
        if len(dates) != len(items):
            errs.append("ketma-ketlik: har bir voqea sanasi (extra.dates) berilmagan")
        elif len({norm(d) for d in dates}) != len(dates):
            errs.append("ketma-ketlik: bir xil sanali voqealar bor")
        elif fact_rows is not None:
            fact_txt = " ".join(f"{fact_rows[f]['content']} {fact_rows[f]['quote']}"
                                for f in q.get("fact_ids", []) if f in fact_rows)
            for d in dates:
                yrs = re.findall(r"\d{3,4}", d)
                if not yrs or any(y not in fact_txt for y in yrs):
                    errs.append(f"ketma-ketlik: «{d}» sanasi faktlarda yo‘q")
                    break
        if t == "chronology":
            co = ex.get("correct_order") or []
            if sorted(int(x) for x in co if str(x).isdigit()) != list(range(1, len(items) + 1)):
                errs.append("ketma-ketlik: correct_order noto‘g‘ri")
            errs += _combo_options(q, r"^\s*\d(\s*[,;\-–]\s*\d){2,}\s*$")
    if t == "source_based":
        exc = str(ex.get("source_excerpt", ""))
        if len(norm(exc).split()) < 6:
            errs.append("manba parchasi (extra.source_excerpt) yo‘q")
        elif book_text is not None and not quote_in_text(exc, book_text, fuzzy=0.93):
            errs.append("manba parchasi darslikdan aynan olinmagan")
    if t == "venn":
        v = ex.get("venn") or {}
        if not (v.get("left") and v.get("right") and 4 <= len(v.get("items") or []) <= 6):
            errs.append("Venn: chap/o‘ng nomi va 4–6 ma’lumot kerak")
    if t == "table_match":
        rows = (ex.get("table") or {}).get("rows") or []
        if not 3 <= len(rows) <= 5:
            errs.append("jadval: 3–5 qator bo‘lsin")
    if t == "list_block":
        items, sub = ex.get("list_items") or {}, ex.get("sub") or []
        items = {str(k).upper(): v for k, v in items.items()}
        ex["list_items"] = items
        if sorted(items) != L6 or any(not str(v).strip() for v in items.values()):
            errs.append("A–F ro‘yxat to‘liq emas")
        elif len({norm(str(v)) for v in items.values()}) < 6:
            errs.append("A–F ro‘yxatda takror bor")
        if len(sub) != 3 or any(not s.get("stem") for s in sub):
            errs.append("3 ta savol bo‘lishi kerak")
        else:
            ans = [str(s.get("answer", "")).strip().upper() for s in sub]
            for s, a in zip(sub, ans):
                s["answer"] = a
            if any(a not in L6 for a in ans) or len(set(ans)) != 3:
                errs.append("33–35 javoblari A–F dan va har xil bo‘lishi kerak")
    if t == "open_ab":
        for k in ("a", "b", "answer_a", "answer_b"):
            if not str(ex.get(k, "")).strip():
                errs.append(f"ochiq savol: {k} yo‘q")
        for k in ("answer_a", "answer_b"):
            if len(str(ex.get(k, "")).split()) > 6:
                errs.append("ochiq savol javobi juda uzun (≤ 6 so‘z)")
        if norm(str(ex.get("answer_a", ""))) and norm(str(ex.get("answer_a", ""))) == norm(str(ex.get("answer_b", ""))):
            errs.append("a) va b) javoblari bir xil")
    if t == "short_answer":
        if not q.get("answer") or len(q["answer"].split()) > 6:
            errs.append("qisqa javob 1–6 so‘z bo‘lishi kerak")
    return errs
