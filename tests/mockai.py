"""Soxta AI: testlar pulsiz ishlashi uchun. Darslik matnidan faktlar va to‘g‘ri tuzilgan savollar yasaydi."""
import json
import re

from llm.providers import MockProvider

SPHERES = ["siyosiy", "ijtimoiy-iqtisodiy", "madaniyat"]
L4 = "ABCD"


def _sentences(text):
    out = []
    for m in re.finditer(r"\[\[p(\d+)\]\]\n(.*?)(?=\[\[p\d+\]\]|\Z)", text, re.S):
        page = int(m.group(1))
        body = re.sub(r"\s+", " ", m.group(2))
        for s in re.split(r"(?<=[.!?])\s+", body):
            w = s.split()
            if 7 <= len(w) <= 40 and not re.search(r"[?]", s):
                out.append((page, s.strip()))
    return out


class MockAI:
    def __init__(self, wrong_verifier: set | None = None, outside_word: str | None = None):
        self.keys = {}               # stem -> savol (tekshiruvchi «o‘zi yechadi»)
        self.wrong = wrong_verifier or set()   # shu turdagi savollarda tekshiruvchi boshqa javob beradi
        self.outside_word = outside_word
        self.n = 0

    def provider(self):
        return MockProvider(self.handle)

    # ------------------------------------------------------------------
    def handle(self, tool, system, user, context):
        return getattr(self, "_" + tool)(user, context or "")

    def _save_topics(self, user, ctx):
        return {"topics": []}

    def _save_facts(self, user, ctx):
        facts = []
        for k, (p, s) in enumerate(_sentences(ctx)):
            yr = re.search(r"\b(1\d{3}|[2-9]\d{2})\b", s)
            facts.append({"kind": "sana" if yr else ["voqea", "shaxs", "atama", "joy"][k % 4],
                          "sphere": SPHERES[k % 3], "content": s[:160], "quote": s, "page": p})
        facts.append({"kind": "voqea", "sphere": "siyosiy", "content": "O‘ylab topilgan fakt",
                      "quote": "bu jumla darslikda umuman uchramaydi va rad etilishi kerak", "page": 1})
        return {"facts": facts}

    def _facts_of(self, user):
        out = {}
        for m in re.finditer(r"F(\d+): (.*?)  — iqtibos", user):
            out[int(m.group(1))] = m.group(2)
        return out

    def _save_questions(self, user, ctx):
        facts = self._facts_of(user)
        pool = [m.group(1) for m in re.finditer(r"^F\d+ \[p\d+\] \([^)]*\) (.*)$", ctx, re.M)]
        qs = []
        for m in re.finditer(r"O‘rin (\d+): tur = (\w+)[^\n]*\n   Shu o‘rin uchun faktlar:\n((?:   F\d+:[^\n]*\n?)+)", user):
            slot, typ, block = int(m.group(1)), m.group(2), m.group(3)
            fids = [int(x) for x in re.findall(r"F(\d+):", block)]
            self.n += 1
            q = self._make(typ, fids, facts, pool, slot)
            if q:
                qs.append(q)
        return {"questions": qs}

    def _distract(self, pool, avoid, n, salt):
        out = []
        for i in range(len(pool)):
            c = pool[(i * 7 + salt) % len(pool)][:70]
            if c not in avoid and c not in out:
                out.append(c)
            if len(out) == n:
                break
        return out

    def _make(self, typ, fids, facts, pool, slot):
        f0 = facts[fids[0]]
        base = {"slot": slot, "type": typ, "difficulty": "o‘rta", "fact_ids": fids, "source_pages": [],
                "explanation": "Darslikda shunday yozilgan."}
        stem = f"Qaysi ma’lumot darslikda keltirilgan (#{self.n})?"
        if self.outside_word and self.n == 2:
            stem = f"{self.outside_word} haqida qaysi ma’lumot to‘g‘ri?"
        if typ in ("list_block",):
            items = [facts[f][:70] for f in fids[:3]] + self._distract(pool, [facts[f][:70] for f in fids], 3, self.n)
            base.update(stem="", options={}, answer="",
                        extra={"list_items": dict(zip("ABCDEF", items)),
                               "sub": [{"stem": f"{i + 1}-band qaysi ma’lumotga mos (#{self.n})?", "answer": "ABC"[i]}
                                       for i in range(3)]})
        elif typ == "open_ab":
            a = re.findall(r"[A-ZO‘G‘][\w‘’]+", facts[fids[0]]) or facts[fids[0]].split()[:1]
            b = re.findall(r"[A-ZO‘G‘][\w‘’]+", facts[fids[-1]]) or facts[fids[-1]].split()[:1]
            base.update(stem="", options={}, answer="",
                        extra={"intro": f"Mavzu bo‘yicha savollar (#{self.n}).", "a": "Kim yoki nima tilga olingan?",
                               "b": "Yana qaysi nom tilga olingan?", "answer_a": a[0], "answer_b": b[-1] + "x" if a[0] == b[-1] else b[-1],
                               "alt_a": [], "alt_b": []})
            self.keys[base["extra"]["intro"]] = [base["extra"]["answer_a"], base["extra"]["answer_b"]]
        elif typ == "short_answer":
            a = facts[fids[0]].split()[0]
            base.update(stem=stem, options={}, answer=a, extra={"alternatives": []})
            self.keys[stem] = a
        else:
            correct = f0[:70]
            ds = self._distract(pool, [correct], 3, self.n)
            opts = dict(zip(L4, [correct] + ds))
            extra = {}
            if typ == "identify":
                extra["description"] = " ".join(facts[f] for f in fids)[:300]
                stem = f"Tavsif qaysi ma’lumotga mos (#{self.n})?"
            if typ == "multi_statement":
                extra["statements"] = [facts[f][:80] for f in fids]
                opts = {"A": "1, 2", "B": "2, 3", "C": "1, 3", "D": "3"}
            if typ == "matching":
                extra.update(left=[facts[f][:40] for f in fids[:3]], right=["a", "b", "c", "d"],
                             pairs={"1": "a", "2": "b", "3": "c"})
                opts = {"A": "1-a, 2-b, 3-c", "B": "1-b, 2-a, 3-c", "C": "1-c, 2-b, 3-a", "D": "1-a, 2-c, 3-b"}
            if typ in ("chronology", "earliest_latest"):
                dates = [re.search(r"\b(1\d{3}|[2-9]\d{2})\b", facts[f]).group(1) for f in fids]
                extra.update(sequence_items=[facts[f][:60] for f in fids], dates=dates,
                             correct_order=list(range(1, len(fids) + 1)))
                n = len(fids)
                if typ == "chronology":
                    seqs = ["1, 2, 3, 4", "4, 3, 2, 1", "2, 1, 4, 3", "3, 4, 1, 2"]
                    if n == 5:
                        seqs = [s + f", {5}" for s in seqs]
                    opts = dict(zip(L4, seqs))
                else:
                    opts = {"A": "1 – a; 2 – d", "B": "1 – b; 2 – c", "C": "1 – c; 2 – a", "D": "1 – d; 2 – b"}
            if typ == "source_based":
                extra["source_excerpt"] = facts[fids[0]]
            if typ == "venn":
                extra["venn"] = {"left": "Birinchi", "right": "Ikkinchi", "items": [f"{c}) {facts[f][:40]}" for c, f in zip("abcde", fids)]}
                opts = {"A": "1 – a; 2 – b; 3 – c", "B": "1 – b; 2 – a; 3 – c", "C": "1 – c; 2 – b; 3 – a", "D": "1 – a, b; 2 – c; 3 – d"}
            if typ == "table_match":
                extra["table"] = {"headers": ["Voqea", "Natija"], "rows": [[f"{i + 1}) {facts[f][:30]}", facts[f][30:60]] for i, f in enumerate(fids)]}
                opts = {"A": "1, 2", "B": "2, 3", "C": "1, 3", "D": "3"}
            base.update(stem=stem, options=opts, answer="A", extra=extra)
        return base

    def _save_verification(self, user, ctx):
        data = json.loads(user.split("\n\n", 1)[1])
        res = []
        for q in data:
            r = {"id": q["id"], "verdicts": {}, "outside_info": False, "ambiguous": False, "comment": ""}
            if q["type"] == "list_block":
                r["answer"] = ",".join(self._lb_answer(q))
            elif q["type"] == "open_ab":
                r["answer"] = ""
                r["open_answers"] = self._open_answer(q)
            elif q["type"] == "short_answer":
                r["answer"] = ""
                r["open_answers"] = [self._short(q)]
            else:
                key = self._closed_answer(q)
                if q["type"] in self.wrong:
                    key = "B" if key != "B" else "C"
                r["answer"] = key
                r["verdicts"] = {k: ("to‘g‘ri" if k == key else "noto‘g‘ri") for k in "ABCD"}
            res.append(r)
        return {"results": res}

    # mock tekshiruvchi «yechadi»: bazadagi saqlangan kalitdan (generator o‘zi qo‘ygan)
    def _closed_answer(self, q):
        return self.keyfn(q) if hasattr(self, "keyfn") else "A"

    def _lb_answer(self, q):
        return self.lbfn(q) if hasattr(self, "lbfn") else ["A", "B", "C"]

    def _open_answer(self, q):
        return self.keys.get((q.get("extra") or {}).get("intro"), ["", ""])

    def _short(self, q):
        return self.keys.get(q.get("stem"), "")

    def _save_judgement(self, user, ctx):
        n = len(re.findall(r"^#\d+$", user, re.M))
        return {"pairs": [{"id": i, "same": False} for i in range(n)]}
