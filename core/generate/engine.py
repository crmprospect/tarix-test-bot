"""Test tuzish: rejalashtirish (planner) -> tuzish (generator, ≤5 savol) -> 5 qatlam tekshiruv -> qayta urinish."""
import json
import re
import logging
import random
from dataclasses import dataclass, field

from db.database import now
from core.textutil import BookVocab, to_latin, ngram_vector
from core.generate.templates import TYPES, POSITIONS, CLOSED
from core.generate.schema import GEN_SCHEMA, parse, stem_text
from core.generate.prompts import GEN_SYSTEM
from core.validate import structure, language, balance as bal, fact_check
from core.validate.dedup import DedupIndex, fact_allowed, used_types, judge, q_hash
from core.ingest.topics import topic_text

log = logging.getLogger("engine")
BATCH = 5


@dataclass
class Slot:
    idx: int
    type: str
    sphere: str
    difficulty: str
    orig_type: str = ""
    attempts: int = 0
    excluded: set = field(default_factory=set)
    question: dict | None = None
    failed_reason: str = ""


@dataclass
class Stats:
    total: int = 0
    passed: int = 0
    rejected: int = 0
    reasons: list = field(default_factory=list)


class Shortage(Exception):
    pass


def flatten(spec: dict, difficulty: str) -> list[Slot]:
    diffs = ["oson", "o‘rta", "o‘rta", "qiyin"] if difficulty == "aralash" else [difficulty]
    out = []
    for sec in spec["sections"]:
        for s in sec["slots"]:
            d = s.get("difficulty") or diffs[len(out) % len(diffs)]
            out.append(Slot(len(out), s["type"], s.get("sphere", "siyosiy"), d, s["type"]))
    return out


def estimate_calls(n_slots: int) -> tuple[int, int]:
    """Taxminiy token soni (kirish, chiqish) — narxni oldindan ko‘rsatish uchun."""
    batches = -(-n_slots // BATCH)
    batches = int(batches * 1.4) + 1                        # qayta urinishlar uchun zaxira
    tin = batches * (9000 + 5000)                           # tuzish + tekshirish
    tout = batches * (3500 + 1200)
    return tin, tout


class Builder:
    def __init__(self, db, llm, cfg, tb_id: int, topic_ids: list[int], spec: dict, difficulty: str = "aralash",
                 progress=None, reuse_topics: set[int] | None = None, rng: random.Random | None = None,
                 title: str = "", chat_id: int | None = None):
        self.db, self.llm, self.cfg = db, llm, cfg
        self.tb = db.textbook(tb_id)
        self.topic_ids = list(topic_ids)
        self.spec, self.difficulty = spec, difficulty
        self.progress = progress
        self.rng = rng or random.Random()
        self.title, self.chat_id = title, chat_id
        self.cancelled = False
        self.stats = Stats()
        topics = {t["id"]: t for t in db.topics(tb_id)}
        self.topics = {i: topics[i] for i in self.topic_ids if i in topics}
        self.reuse = {i for i in self.topics if self.topics[i]["reuse_allowed"]} | set(reuse_topics or ())
        self.facts = {}
        for tid in self.topics:
            for f in db.facts(tid):
                self.facts[f["id"]] = dict(f)
        self.types_used = {fid: used_types(db, fid) for fid in self.facts}
        self.pages = [r["text"] for r in db.q("SELECT text FROM pages WHERE textbook_id=? ORDER BY page_no", (tb_id,))]
        book = "\n".join(self.pages)
        self.vocab = BookVocab(to_latin(book) + "\n" + book)
        self.book_text = book
        self.dedup = DedupIndex(db, self.tb["grade"], self.tb["subject"], cfg)
        self.in_test: set[int] = set()       # bu testda ishlatilgan/band qilingan faktlar
        self.accepted_pool: list[dict] = []  # testdagi qabul qilingan savollar (5-qoida)
        self.slots: list[Slot] = []

    # ---------------------------------------------------------------- rejalashtirish
    def _available(self, qtype: str, exclude: set) -> list[dict]:
        out = []
        for fid, f in self.facts.items():
            if fid in exclude:
                continue
            if fact_allowed(self.types_used.get(fid, []), qtype, fid in self.in_test, f["topic_id"] in self.reuse):
                out.append(f)
        return out

    def _topic_load(self) -> dict:
        load = {t: 0 for t in self.topics}
        for s in self.slots:
            if s.question:
                for fid in s.question.get("fact_ids", [])[:1]:
                    if fid in self.facts:
                        load[self.facts[fid]["topic_id"]] += 1
        return load

    def plan(self, slot: Slot) -> list[int] | None:
        nmin, nmax = TYPES[slot.type][1]
        pref = TYPES[slot.type][2]
        avail = self._available(slot.type, slot.excluded)
        if not avail:
            return None
        if slot.type in ("chronology", "earliest_latest"):
            dated = [f for f in avail if f["kind"] == "sana"]
            by_year = {}
            for f in dated:
                y = re.findall(r"\d{3,4}", f["content"])
                if y and y[0] not in by_year:
                    by_year[y[0]] = f
            if len(by_year) < nmin:
                return None
            load = self._topic_load()
            items = sorted(by_year.values(), key=lambda f: (load.get(f["topic_id"], 0), self.rng.random()))
            return [f["id"] for f in items[:nmax]]
        load = self._topic_load()
        by_topic = {}
        for f in avail:
            by_topic.setdefault(f["topic_id"], []).append(f)
        # kam yuklangan mavzu; teng bo‘lsa — sohasi mos fakti ko‘p bo‘lgani
        def score(tid):
            fs = by_topic[tid]
            match = sum(1 for f in fs if f["sphere"] == slot.sphere)
            return (load.get(tid, 0), -min(match, 3), -len(fs), self.rng.random())
        cands = [t for t in by_topic if len(by_topic[t]) >= nmin] or ([] if nmin > 1 else list(by_topic))
        if not cands:
            # bir nechta faktli tur uchun mavzular aralash bo‘lishi mumkin
            if len(avail) < nmin:
                return None
            pool = avail
        else:
            pool = by_topic[min(cands, key=score)]

        def fscore(f):
            return (0 if f["sphere"] == slot.sphere else 1, 0 if (pref and f["kind"] in pref) else 1, self.rng.random())
        pool = sorted(pool, key=fscore)
        seed = pool[0]
        if nmax == 1:
            return [seed["id"]]
        # yaqin sahifadagi faktlar — savol bir mavzu atrofida bo‘lsin
        rest = sorted(pool[1:], key=lambda f: (abs((f["page_no"] or 0) - (seed["page_no"] or 0)), fscore(f)))
        return [seed["id"]] + [f["id"] for f in rest[:nmax - 1]]

    # ---------------------------------------------------------------- AI ga so‘rov
    def _pool_context(self) -> str:
        lines = []
        for tid, t in sorted(self.topics.items(), key=lambda x: x[1]["number"]):
            lines.append(f"\n## {t['number']}-mavzu. {t['title']}")
            for f in self.facts.values():
                if f["topic_id"] == tid:
                    lines.append(f"F{f['id']} [p{f['page_no']}] ({f['kind']}, {f['sphere']}) {f['content']}")
        return ("FAKTLAR HOVUZI — chalg‘ituvchi variantlar uchun nom, sana, atamalarni FAQAT shu yerdan oling. "
                "Savol esa faqat o‘ziga berilgan faktlar asosida tuziladi.\n" + "\n".join(lines))

    def _avoid_list(self) -> str:
        rows = self.db.q(f"SELECT stem FROM questions WHERE topic_id IN ({','.join('?' * len(self.topics))}) "
                         "AND status IN ('approved','draft') ORDER BY id DESC LIMIT 30", tuple(self.topics))
        stems = [r[0][:140] for r in rows if r[0]]
        stems += [q.get("stem", "")[:140] for q in self.accepted_pool[-15:]]
        return "\n".join(f"- {s}" for s in stems if s)

    def _excerpt(self, fact_ids: list[int], limit_pages: int = 12) -> str:
        pages = sorted({self.facts[f]["page_no"] for f in fact_ids if f in self.facts and self.facts[f]["page_no"]})
        pages = pages[:limit_pages]
        return "".join(topic_text(self.pages, p, p) for p in pages)

    def _slot_request(self, slot: Slot, fids: list[int]) -> str:
        fl = "\n".join(f"   F{f}: {self.facts[f]['content']}  — iqtibos (p{self.facts[f]['page_no']}): "
                       f"«{self.facts[f]['quote']}»" for f in fids)
        return (f"O‘rin {slot.idx}: tur = {slot.type} ({TYPES[slot.type][0]}), soha = {slot.sphere}, "
                f"qiyinlik = {slot.difficulty}\n   Shu o‘rin uchun faktlar:\n{fl}")

    async def _generate(self, batch: list[tuple[Slot, list[int]]]) -> dict[int, dict]:
        all_f = [f for _, fs in batch for f in fs]
        avoid = self._avoid_list()
        user = (f"{self.tb['grade']}-sinf {self.tb['subject']}. Quyidagi o‘rinlar uchun savol tuzing "
                f"(har o‘ringa bittadan, \"slot\" maydoniga o‘rin raqamini yozing):\n\n"
                + "\n\n".join(self._slot_request(s, f) for s, f in batch)
                + "\n\nDARSLIKDAN TEGISHLI SAHIFALAR:\n" + self._excerpt(all_f)
                + (f"\n\nQuyidagi savollarga o‘xshash savol tuzmang:\n{avoid}" if avoid else ""))
        data = await self.llm.json("savol tuzish", system=GEN_SYSTEM, context=self._pool_context(), user=user,
                                   tool_name="save_questions", schema=GEN_SCHEMA, max_tokens=16000,
                                   effort=getattr(self.cfg, "gen_effort", ""))
        raw_list = data.get("questions")
        if not isinstance(raw_list, list):
            raw_list = next((v for v in data.values() if isinstance(v, list)), []) if isinstance(data, dict) else []
        out = {}
        want = [s.idx for s, _ in batch]
        for raw in raw_list:
            try:
                k = int(raw.get("slot"))
            except (TypeError, ValueError, AttributeError):
                continue
            if k in want:
                out[k] = raw
        # model o‘rin raqamini boshqacha yozsa (1..5) — tartib bo‘yicha moslash
        if not out and len(raw_list) == len(batch):
            out = {s.idx: r for (s, _), r in zip(batch, raw_list) if isinstance(r, dict)}
        else:
            for (s, _), r in zip(batch, raw_list):
                if s.idx not in out and isinstance(r, dict) and r.get("type") == s.type and r not in out.values():
                    try:
                        if int(r.get("slot")) not in want:
                            out[s.idx] = r
                    except (TypeError, ValueError):
                        out[s.idx] = r
        return out

    # ---------------------------------------------------------------- tekshiruv
    def _local_checks(self, slot: Slot, raw: dict | None, assigned: list[int]) -> tuple[dict | None, str]:
        if raw is None:
            return None, "AI bu o‘rin uchun savol qaytarmadi"
        raw = dict(raw)
        raw["type"] = slot.type
        q, err = parse(raw)
        if q is None:
            return None, err
        q = q.model_dump()
        q["fact_ids"] = [f for f in q["fact_ids"] if f in assigned] or list(assigned)
        nmin = TYPES[slot.type][1][0]
        if len(q["fact_ids"]) < min(nmin, len(assigned)):
            q["fact_ids"] = list(assigned)
        if not q["source_pages"]:
            q["source_pages"] = sorted({self.facts[f]["page_no"] for f in q["fact_ids"] if self.facts[f]["page_no"]})
        q = language.normalize(q)
        if q.get("stem"):
            q["stem"] = structure.emphasize_negation(q["stem"])
        rows = {f: self.facts[f] for f in assigned}
        errs = structure.check(q, rows, self.book_text)
        if errs:
            return None, "tuzilish: " + "; ".join(errs[:2])
        errs = language.check(q, self.vocab)
        if errs:
            return None, "til/manba: " + "; ".join(errs[:2])
        # bitta test ichida: fakt va mazmun takrori (5-qoida)
        if any(f in self.in_test and f not in assigned for f in q["fact_ids"]):
            return None, "fakt bu testda allaqachon ishlatilgan"
        return q, ""

    async def _process(self, batch: list[tuple[Slot, list[int]]]):
        from llm.base import BudgetExceeded, LLMUnavailable
        try:
            raws = await self._generate(batch)
            self.ai_failures = 0
        except BudgetExceeded:
            raise
        except LLMUnavailable as e:
            self.ai_failures = getattr(self, "ai_failures", 0) + 1
            log.warning("to‘plam tuzilmadi (%d-marta ketma-ket): %s", self.ai_failures, e)
            if self.ai_failures >= 3:
                raise
            raws = {}
        except Exception as e:
            log.warning("generatsiya xato: %s", e)
            raws = {}
        cands = []
        for slot, fids in batch:
            q, why = self._local_checks(slot, raws.get(slot.idx), fids)
            if q is None:
                self._reject(slot, fids, why, raws.get(slot.idx))
                continue
            cands.append((slot, fids, q))
        # 3-qatlam: takrorlanmaslik
        embs = await self.llm.embed([stem_text(q) for _, _, q in cands]) if cands else None
        review, ok = [], []
        test_pool = [{"hash": q_hash(x), "ng": ngram_vector(stem_text(x)),
                      "emb": None, "text": stem_text(x), "id": -1} for x in self.accepted_pool]
        for k, (slot, fids, q) in enumerate(cands):
            emb = embs[k] if embs else None
            q["_emb"] = emb
            verdict, why, other = self.dedup.check(q, emb, extra_pool=test_pool)
            if verdict == "reject":
                self._reject(slot, fids, "takror: " + why, q)
            elif verdict == "review":
                review.append((slot, fids, q, other))
            else:
                ok.append((slot, fids, q))
        if review:
            same = await judge(self.llm, [(stem_text(q), o["text"]) for _, _, q, o in review])
            for (slot, fids, q, o), s in zip(review, same):
                if s:
                    self._reject(slot, fids, "takror (AI-hakam): bir xil bilimni tekshiradi", q)
                else:
                    ok.append((slot, fids, q))
        # 2-qatlam: faktga moslik — alohida tekshiruvchi
        if ok:
            items = [(slot.idx, q) for slot, _, q in ok]
            excerpt = self._excerpt([f for _, fids, _ in ok for f in fids], limit_pages=16)
            try:
                verdicts = await fact_check.verify_batch(self.llm, items, excerpt)
            except BudgetExceeded:
                raise
            except LLMUnavailable as e:
                self.ai_failures = getattr(self, "ai_failures", 0) + 1
                if self.ai_failures >= 3:
                    raise
                verdicts = {i: "tekshiruvchi javob bermadi (AI xizmati band)" for i, _ in items}
            except Exception:
                verdicts = {i: "tekshiruvchi xato berdi" for i, _ in items}
            for slot, fids, q in ok:
                why = verdicts.get(slot.idx, "tekshiruvchi javob bermadi")
                if why:
                    self._reject(slot, fids, "faktga moslik: " + why, q)
                else:
                    self._accept(slot, fids, q)

    def _reject(self, slot: Slot, fids: list[int], why: str, q: dict | None):
        slot.attempts += 1
        slot.failed_reason = why
        slot.excluded |= set(fids[:1])          # shu o‘rin uchun asosiy faktni almashtiramiz
        self.in_test -= set(fids)
        self.stats.rejected += 1
        self.stats.reasons.append(why)
        log.info("rad: o‘rin %s (%s): %s", slot.idx, slot.type, why)
        if q:
            self._store(q, "rejected", why[:300])
        # yarim urinishdan keyin tur almashadi (yopiq o‘rinlar uchun)
        if slot.attempts == max(2, self.cfg.max_retries // 2) and slot.type in CLOSED and slot.type != "single":
            slot.type = "single"

    def _accept(self, slot: Slot, fids: list[int], q: dict):
        self.in_test -= set(f for f in fids if f not in q["fact_ids"])
        self.in_test |= set(q["fact_ids"])
        slot.question = q
        self.accepted_pool.append(q)
        self.stats.passed += 1

    def _store(self, q: dict, status: str, reason: str = "") -> int:
        tid = None
        for f in q.get("fact_ids", []):
            if f in self.facts:
                tid = self.facts[f]["topic_id"]
                break
        emb = q.pop("_emb", None)
        qid = self.db.insert(
            "questions", topic_id=tid, grade=self.tb["grade"], subject=self.tb["subject"], type=q["type"],
            difficulty=q.get("difficulty"), stem=q.get("stem", ""),
            options_json=json.dumps(q.get("options") or {}, ensure_ascii=False), answer=q.get("answer", ""),
            extra_json=json.dumps(q.get("extra") or {}, ensure_ascii=False), explanation=q.get("explanation", ""),
            source_pages=json.dumps(q.get("source_pages") or []), norm_hash=q_hash(q),
            embedding=json.dumps(emb) if emb else None, status=status, reject_reason=reason or None, created_at=now())
        with self.db.lock:
            self.db.conn.executemany("INSERT INTO question_facts(question_id,fact_id) VALUES(?,?)",
                                     [(qid, f) for f in q.get("fact_ids", [])])
            self.db.conn.commit()
        if status != "rejected":
            self.dedup.add(qid, q, emb)
        q["_emb"] = emb
        return qid

    # ---------------------------------------------------------------- asosiy sikl
    async def _report(self):
        if self.progress:
            done = sum(1 for s in self.slots if s.question)
            try:
                await self.progress(done, len(self.slots), self.stats)
            except Exception:
                pass

    async def fill(self, slots: list[Slot]):
        """Bir vaqtda bir nechta to‘plam (har biri ≤5 savol) parallel tuziladi va tekshiriladi."""
        import asyncio
        import os
        par = max(1, int(os.getenv("GEN_CONCURRENCY", "3") or 3))
        while not self.cancelled:
            pending = [s for s in slots if s.question is None and s.attempts < self.cfg.max_retries]
            if not pending:
                break
            batches, batch = [], []
            for s in pending:
                if len(batches) >= par:
                    break
                fids = self.plan(s)
                if fids is None:
                    s.attempts = self.cfg.max_retries          # fakt qolmadi
                    s.failed_reason = "ishlatilmagan fakt qolmadi"
                    continue
                self.in_test |= set(fids)
                batch.append((s, fids))
                if len(batch) >= BATCH:
                    batches.append(batch)
                    batch = []
            if batch and len(batches) < par:
                batches.append(batch)
            elif batch:                                         # sig‘magan o‘rinlar keyingi aylanishga
                for s, fids in batch:
                    self.in_test -= set(fids)
            if not batches:
                break
            self.stats.total += sum(len(b) for b in batches)

            async def run_one(b):
                await self._process(b)
                await self._report()
            res = await asyncio.gather(*(run_one(b) for b in batches), return_exceptions=True)
            errs = [r for r in res if isinstance(r, BaseException)]
            if errs:
                raise errs[0]

    async def run(self) -> dict:
        self.slots = flatten(self.spec, self.difficulty)
        await self._report()
        await self.fill(self.slots)
        # 5-qatlam: javob bir-birini ochib qo‘ymasin
        for _ in range(2):
            filled = [s for s in self.slots if s.question]
            bad = bal.leaks([s.question for s in filled])
            if not bad:
                break
            for i in bad:
                s = filled[i]
                self._reject(s, s.question["fact_ids"], "boshqa savol javobini ochib qo‘yadi", None)
                s.question = None
            await self.fill(self.slots)
        missing = [s for s in self.slots if s.question is None]
        return {"missing": missing, "stats": self.stats}

    def topics_short(self, missing: list[Slot]) -> list[str]:
        """Qaysi mavzularda fakt tugagani — o‘qituvchiga ochiq aytish uchun."""
        names = []
        for tid, t in self.topics.items():
            free = [f for f in self.facts.values() if f["topic_id"] == tid
                    and fact_allowed(self.types_used.get(f["id"], []), "single", f["id"] in self.in_test, tid in self.reuse)]
            if len(free) < 3:
                names.append(f"{t['number']}-mavzu")
        return names

    def save_draft(self, params: dict) -> int:
        """Qabul qilingan savollarni qoralama test sifatida saqlash (5-qatlam muvozanati bilan)."""
        filled = [s for s in self.slots if s.question]
        qs = [s.question for s in filled]
        bal.balance(qs, self.rng)
        test_id = self.db.insert("tests", title=self.title, params_json=json.dumps(params, ensure_ascii=False),
                                 status="draft", variant_no=params.get("variant_no", 1), created_at=now(),
                                 chat_id=self.chat_id)
        pos = 1
        for s in filled:
            qid = self._store(s.question, "draft")
            s.question["id"] = qid
            self.db.insert("test_questions", test_id=test_id, question_id=qid, position=pos)
            pos += POSITIONS.get(s.question["type"], 1)
        return test_id


async def replace_question(db, llm, cfg, test_id: int, qid: int, rng=None) -> dict | None:
    """«Almashtirish»: shu o‘ringa yangi savol (barcha qatlamlar bilan); eski savol rad etiladi."""
    t = db.one("SELECT * FROM tests WHERE id=?", (test_id,))
    params = json.loads(t["params_json"])
    old = db.one("SELECT * FROM questions WHERE id=?", (qid,))
    b = Builder(db, llm, cfg, params["textbook_id"], params["topic_ids"], {"sections": []},
                params.get("difficulty", "aralash"), rng=rng)
    # testdagi boshqa savollar faktlari band
    for r in db.test_questions(test_id):
        if r["id"] != qid:
            b.in_test |= set(db.question_facts(r["id"]))
            b.accepted_pool.append({"type": r["type"], "stem": r["stem"], "options": json.loads(r["options_json"]),
                                    "answer": r["answer"], "extra": json.loads(r["extra_json"])})
    db.x("UPDATE questions SET status='rejected', reject_reason='qoralama: o‘qituvchi almashtirdi' WHERE id=?", (qid,))
    b.types_used = {fid: used_types(db, fid) for fid in b.facts}
    old_facts = set(db.question_facts(qid))
    slot = Slot(0, old["type"], "siyosiy", old["difficulty"] or "o‘rta", old["type"])
    slot.excluded |= old_facts
    if old_facts:
        f0 = next(iter(old_facts))
        if f0 in b.facts:
            slot.sphere = b.facts[f0]["sphere"]
    b.slots = [slot]
    await b.fill([slot])
    if not slot.question:
        db.x("UPDATE questions SET status='draft', reject_reason=NULL WHERE id=?", (qid,))
        return None
    q = slot.question
    pos = db.val("SELECT position FROM test_questions WHERE test_id=? AND question_id=?", (test_id, qid))
    # harf muvozanatini saqlash: eski savol javobi harfiga qo‘yamiz
    if q.get("options") and old["answer"] in "ABCD" and q["type"] not in ("list_block", "open_ab", "short_answer"):
        bal.remap_closed(q, old["answer"], rng or random.Random())
    if q["type"] == "list_block":
        bal.remap_list_block(q, rng or random.Random())
    new_id = b._store(q, "draft")
    db.x("UPDATE test_questions SET question_id=?, options_override=NULL, answer_override=NULL "
         "WHERE test_id=? AND question_id=?", (new_id, test_id, qid))
    q["id"] = new_id
    q["position"] = pos
    return q
