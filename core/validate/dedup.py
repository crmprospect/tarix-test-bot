"""3-qatlam: takrorlanmaslik (10-bo‘lim qoidalari)."""
import json

from core.textutil import norm_hash, ngram_vector, cosine
from core.generate.schema import stem_text, JUDGE_SCHEMA
from core.generate.prompts import JUDGE_SYSTEM

# Embedding bo‘lmaganda matn (3-gramm) o‘xshashligi ishlatiladi — uning chegaralari biroz pastroq
LEX_REJECT = 0.88
LEX_REVIEW = 0.72
ACTIVE = ("draft", "approved", "needs_review")


def q_hash(q: dict) -> str:
    return norm_hash(stem_text(q), q.get("options") or None)


def used_types(db, fact_id: int) -> list[str]:
    """Fakt qaysi savol turlarida ishlatilgan (tasdiqlangan + qoralamadagi + kutilayotgan)."""
    rows = db.q("SELECT q.type FROM question_facts qf JOIN questions q ON q.id=qf.question_id "
                "WHERE qf.fact_id=? AND q.status IN ('draft','approved','needs_review')", (fact_id,))
    types = [r[0] for r in rows] + db.fact_usage_types(fact_id)
    return list(dict.fromkeys(types))


def fact_allowed(types_used: list[str], qtype: str, in_this_test: bool, reuse_allowed: bool) -> bool:
    """3, 4, 5, 9-qoidalar."""
    if in_this_test:
        return False                    # bitta testda bir fakt faqat bir marta
    if not types_used:
        return True
    if not reuse_allowed:
        return False                    # qayta ishlatish faqat o‘qituvchi ruxsati bilan
    if qtype in types_used:
        return False                    # bitta turda faqat bir marta
    return len(set(types_used)) < 2     # jami ko‘pi bilan 2 xil turda


class DedupIndex:
    """Sinf + fan doirasidagi barcha savollar (barcha nashrlar; bekor qilingan qoralamalar ham)."""

    def __init__(self, db, grade: int, subject: str, cfg=None):
        self.db = db
        self.sim_reject = getattr(cfg, "sim_reject", 0.90)
        self.sim_review = getattr(cfg, "sim_review", 0.84)
        self.items = []         # (id, hash, ngram, embedding, text)
        for r in db.scope_questions(grade, subject):
            q = {"type": r["type"], "stem": r["stem"], "options": json.loads(r["options_json"] or "{}"),
                 "answer": r["answer"], "extra": json.loads(r["extra_json"] or "{}")}
            emb = json.loads(r["embedding"]) if r["embedding"] else None
            txt = stem_text(q)
            self.items.append({"id": r["id"], "hash": r["norm_hash"], "ng": ngram_vector(txt), "emb": emb, "text": txt})
        self.hashes = {i["hash"] for i in self.items}

    def add(self, qid, q: dict, emb=None):
        txt = stem_text(q)
        h = q_hash(q)
        self.items.append({"id": qid, "hash": h, "ng": ngram_vector(txt), "emb": emb, "text": txt})
        self.hashes.add(h)

    def check(self, q: dict, emb: list[float] | None = None, extra_pool: list[dict] = ()) -> tuple[str, str, dict | None]:
        """('ok'|'reject'|'review', sabab, eng o‘xshash yozuv)"""
        h = q_hash(q)
        if h in self.hashes or any(p.get("hash") == h for p in extra_pool):
            return "reject", "aynan takror (norm_hash)", None
        txt = stem_text(q)
        ng = ngram_vector(txt)
        best, best_s, mode = None, 0.0, "lex"
        for it in list(self.items) + list(extra_pool):
            if emb is not None and it.get("emb") is not None:
                s, m = cosine(emb, it["emb"]), "emb"
            else:
                s, m = cosine(ng, it["ng"]), "lex"
            if s > best_s:
                best, best_s, mode = it, s, m
        rej, rev = (self.sim_reject, self.sim_review) if mode == "emb" else (LEX_REJECT, LEX_REVIEW)
        if best_s >= rej:
            return "reject", f"ma’no takrori (o‘xshashlik {best_s:.2f})", best
        if best_s >= rev:
            return "review", f"o‘xshash savol bor ({best_s:.2f})", best
        return "ok", "", None


async def judge(llm, pairs: list[tuple[str, str]]) -> list[bool]:
    """AI-hakam: har juftlik bir xil bilimni tekshiradimi? Xato bo‘lsa — ehtiyot uchun «ha»."""
    if not pairs:
        return []
    user = "\n\n".join(f"#{i}\nYANGI: {a}\nESKI: {b}" for i, (a, b) in enumerate(pairs))
    try:
        data = await llm.json("takror hakami", system=JUDGE_SYSTEM, user=user, tool_name="save_judgement",
                              schema=JUDGE_SCHEMA, verify=True, max_tokens=2000)
        res = {int(p["id"]): bool(p["same"]) for p in data.get("pairs", [])}
        return [res.get(i, True) for i in range(len(pairs))]
    except Exception:
        return [True] * len(pairs)
