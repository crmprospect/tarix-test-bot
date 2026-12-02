"""5-qatlam: test darajasidagi muvozanat — javob harflari, ketma-ketlik, bir savol boshqasiga javob ochmasligi."""
import random
import re

from core.textutil import norm
from core.generate.schema import answer_text, full_text

L4 = "ABCD"
L6 = "ABCDEF"
MAX_RUN = 2          # bir xil harf ketma-ket 2 tadan ko‘p kelmaydi (talab: 3 tadan ko‘p emas)


def _targets(n: int, rng: random.Random) -> list[str]:
    base = list(L4 * (n // 4)) + rng.sample(L4, n % 4)
    for _ in range(500):
        rng.shuffle(base)
        if not any(len(set(base[i:i + MAX_RUN + 1])) == 1 for i in range(len(base) - MAX_RUN)):
            return base
    # juda kam ehtimol: ochko‘zlik bilan tuzish
    out = []
    pool = base[:]
    while pool:
        for c in pool:
            if len(out) < MAX_RUN or len(set(out[-MAX_RUN:] + [c])) > 1:
                out.append(c)
                pool.remove(c)
                break
        else:
            out.append(pool.pop())
    return out


def remap_closed(q: dict, target: str, rng: random.Random) -> dict:
    """Variantlarni aralashtirib, to‘g‘ri javobni target harfiga qo‘yish; answer qayta hisoblanadi."""
    o = q["options"]
    correct = o[q["answer"]]
    others = [o[k] for k in L4 if k != q["answer"]]
    rng.shuffle(others)
    it = iter(others)
    q["options"] = {k: (correct if k == target else next(it)) for k in L4}
    q["answer"] = target
    return q


def remap_list_block(q: dict, rng: random.Random) -> dict:
    ex = q["extra"]
    items = ex["list_items"]
    keys = list(L6)
    perm = keys[:]
    rng.shuffle(perm)
    new_items = {keys[i]: items[perm[i]] for i in range(6)}
    inv = {perm[i]: keys[i] for i in range(6)}
    ex["list_items"] = new_items
    for s in ex["sub"]:
        s["answer"] = inv[s["answer"]]
    return q


def balance(questions: list[dict], rng: random.Random | None = None) -> list[dict]:
    """Yopiq savollar javoblari A–D bo‘yicha teng (har biri 20–30%), ketma-ket takror yo‘q."""
    rng = rng or random.Random()
    closed = [q for q in questions if (q.get("options") and q["type"] not in ("list_block", "open_ab", "short_answer"))]
    for q, t in zip(closed, _targets(len(closed), rng)):
        remap_closed(q, t, rng)
    for q in questions:
        if q["type"] == "list_block":
            remap_list_block(q, rng)
    return questions


def answer_letters(questions: list[dict]) -> list[str]:
    return [q["answer"] for q in questions if q.get("options") and q["type"] not in ("list_block", "open_ab", "short_answer")]


def max_run(seq: list[str]) -> int:
    best = cur = 0
    prev = None
    for c in seq:
        cur = cur + 1 if c == prev else 1
        prev = c
        best = max(best, cur)
    return best


def leaks(questions: list[dict]) -> list[int]:
    """Bir savolning javobi boshqa savol matnida yozilgan bo‘lsa — keyingi savol indeksini qaytaradi."""
    bad = set()
    texts = [norm(full_text(q)) for q in questions]
    for i, q in enumerate(questions):
        ans = norm(answer_text(q))
        if len(ans) < 6 or re.fullmatch(r"[\d\s]+(yil\w*)?", ans):
            continue          # yillar va juda qisqa javoblar boshqa savollarda tabiiy uchraydi
        for j, t in enumerate(texts):
            if j != i and j not in bad and i not in bad and re.search(r"\b" + re.escape(ans) + r"\b", t):
                # agar boshqa savolda bu matn faqat chalg‘ituvchi variant sifatida bo‘lsa — ochilmaydi
                qj = questions[j]
                opts = [norm(v) for k, v in (qj.get("options") or {}).items() if k != qj.get("answer")]
                if any(ans == o or ans in o for o in opts) and ans not in norm(qj.get("stem", "")):
                    continue
                bad.add(max(i, j))
    return sorted(bad)
