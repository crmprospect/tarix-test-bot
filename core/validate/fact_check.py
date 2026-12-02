"""2-qatlam: faktga moslik. Alohida AI («tekshiruvchi») savolni JAVOBSIZ yechadi; kalit bilan mos kelmasa — rad."""
import copy
import json
import re

from core.textutil import norm, text_similarity
from core.generate.schema import VERIFY_SCHEMA
from core.generate.prompts import VERIFY_SYSTEM

HIDE = {"pairs", "correct_order", "dates", "answer_a", "answer_b", "alt_a", "alt_b", "alternatives"}
OK_WORD = norm("to‘g‘ri")
DISPUTED = norm("bahsli")
NOT_IN_TEXT = norm("matnda yo‘q")


def verifier_view(q: dict, qid: int) -> dict:
    v = {"id": qid, "type": q["type"], "stem": q.get("stem", "")}
    if q.get("options"):
        v["options"] = q["options"]
    ex = copy.deepcopy(q.get("extra") or {})
    for k in HIDE:
        ex.pop(k, None)
    for s in ex.get("sub") or []:
        s.pop("answer", None)
    if ex:
        v["extra"] = ex
    return v


def match_open(given: str, accepted: list[str]) -> bool:
    g = norm(given)
    if not g:
        return False
    for a in accepted:
        a = norm(a)
        if not a:
            continue
        if g == a:
            return True
        yg, ya = re.findall(r"\d{3,4}", g), re.findall(r"\d{3,4}", a)
        if ya and yg and ya == yg and len(a.split()) <= 3:
            return True
        if (len(a) >= 4 and a in g) or (len(g) >= 4 and g in a and len(g) >= len(a) * 0.5):
            return True
        if text_similarity(g, a) >= 0.8:
            return True
    return False


def judge_result(q: dict, r: dict) -> str:
    """'' — o‘tdi, aks holda rad etish sababi."""
    if r is None:
        return "tekshiruvchi javob bermadi"
    if r.get("outside_info"):
        return "darslikda yo‘q ma’lumotga tayanadi (tekshiruvchi)"
    if r.get("ambiguous"):
        return "noaniq yoki g‘aliz: " + str(r.get("comment", ""))[:120]
    t = q["type"]
    ex = q.get("extra") or {}
    if t == "list_block":
        got = [x.strip().upper() for x in re.split(r"[,;\s]+", str(r.get("answer", ""))) if x.strip()]
        want = [s["answer"] for s in ex.get("sub", [])]
        return "" if got == want else f"tekshiruvchi javobi {got} ≠ kalit {want}"
    if t == "open_ab":
        oa = list(r.get("open_answers") or []) + ["", ""]
        if not match_open(oa[0], [ex.get("answer_a", "")] + list(ex.get("alt_a") or [])):
            return f"a) javob mos emas: tekshiruvchi «{oa[0]}», kalit «{ex.get('answer_a')}»"
        if not match_open(oa[1], [ex.get("answer_b", "")] + list(ex.get("alt_b") or [])):
            return f"b) javob mos emas: tekshiruvchi «{oa[1]}», kalit «{ex.get('answer_b')}»"
        return ""
    if t == "short_answer":
        oa = list(r.get("open_answers") or []) + [r.get("answer", "")]
        return "" if match_open(oa[0], [q["answer"]] + list(ex.get("alternatives") or [])) else \
            f"javob mos emas: tekshiruvchi «{oa[0]}», kalit «{q['answer']}»"
    ans = str(r.get("answer", "")).strip().upper()[:1]
    if ans != q["answer"]:
        return f"tekshiruvchi javobi {ans or '—'} ≠ kalit {q['answer']}"
    verdicts = {str(k).strip().upper()[:1]: norm(str(v)) for k, v in (r.get("verdicts") or {}).items()}
    if verdicts:
        good = [k for k, v in verdicts.items() if v == OK_WORD]
        if len(good) > 1:
            return "birdan ortiq to‘g‘ri variant: " + ", ".join(good)
        if verdicts.get(q["answer"]) and verdicts[q["answer"]] != OK_WORD:
            return "to‘g‘ri javob darslikda tasdiqlanmadi"
        disputed = [k for k, v in verdicts.items() if v == DISPUTED]
        if disputed:
            return "bahsli variant: " + ", ".join(disputed)
    return ""


async def verify_batch(llm, items: list[tuple[int, dict]], excerpt: str) -> dict[int, str]:
    """items: [(id, savol)] -> {id: '' yoki sabab}"""
    if not items:
        return {}
    user = ("Quyidagi savollarni darslik parchasi asosida yeching (javoblar berilmagan):\n\n"
            + json.dumps([verifier_view(q, i) for i, q in items], ensure_ascii=False, indent=1))
    data = await llm.json("tekshirish", system=VERIFY_SYSTEM,
                          context="DARSLIK PARCHASI ([[pN]] — sahifa):\n\n" + excerpt,
                          user=user, tool_name="save_verification", schema=VERIFY_SCHEMA,
                          verify=True, max_tokens=6000)
    res = {}
    for r in data.get("results", []):
        try:
            res[int(r.get("id"))] = r
        except (TypeError, ValueError):
            pass
    return {i: judge_result(q, res.get(i)) for i, q in items}
