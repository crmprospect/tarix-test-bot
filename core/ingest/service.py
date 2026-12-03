"""Darslikni bazaga kiritish: PDF -> sahifalar -> mavzular (tasdiqlashgacha) -> faktlar."""
import hashlib
import logging
from pathlib import Path

from db.database import now
from core.ingest.pdf_reader import read_pdf
from core.ingest.topics import detect_topics, detect_topics_ai, topic_text
from core.ingest.facts import extract_facts
from core.ingest import versioning

log = logging.getLogger("ingest")


class AlreadyUploaded(Exception):
    def __init__(self, tb_id):
        super().__init__("Bu PDF avval yuklangan")
        self.tb_id = tb_id


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def facts_cost_tokens(db, tb_id) -> tuple[int, int]:
    """Faktlarni ajratish uchun taxminiy tokenlar (kirish, chiqish)."""
    tin = tout = 0
    for t in db.topics(tb_id):
        if t["facts_done"]:
            continue
        chunks = max(1, -(-(t["page_end"] - t["page_start"] + 1) // 6))
        tin += len(t["text"] or "") // 3 + 1500 * chunks
        tout += 4500 * chunks
    return tin, tout


def subject_line(tb) -> str:
    return f"{tb['grade']}-sinf {tb['subject']}"


async def import_pdf(db, llm, pdf: Path, grade: int, subject: str, year: int, progress=None) -> int:
    fh = file_hash(pdf)
    dup = db.one("SELECT id FROM textbooks WHERE file_hash=?", (fh,))
    if dup:
        raise AlreadyUploaded(dup["id"])
    import asyncio
    r = await asyncio.to_thread(read_pdf, pdf, True, None)
    pages = r["pages"]
    if sum(len(p.strip()) for p in pages) < 2000:
        raise ValueError("PDF dan matn olinmadi (OCR ham yordam bermadi). Boshqa faylni sinab ko‘ring.")
    prev = db.val("SELECT MAX(version) FROM textbooks WHERE grade=? AND subject=?", (grade, subject), 0)
    tb_id = db.insert("textbooks", grade=grade, subject=subject, edition_year=year,
                      title=f"{grade}-sinf {subject} ({year})", file_hash=fh, file_path=str(pdf),
                      page_offset=r["offset"], pages_count=len(pages), ocr_pages=sum(r["ocr"]),
                      version=prev + 1, is_active=0, status="pending", uploaded_at=now())
    with db.lock:
        db.conn.executemany("INSERT INTO pages(textbook_id,page_no,text,ocr_used) VALUES(?,?,?,?)",
                            [(tb_id, i + 1, t, int(o)) for i, (t, o) in enumerate(zip(pages, r["ocr"]))])
        db.conn.commit()
    topics, conf = detect_topics(pages)
    if conf != "yuqori" and llm is not None:
        try:
            from core.ingest.topics import confident
            ai = await detect_topics_ai(llm, pages)
            log.info("mavzular: qoidalar %d ta, AI %d ta", len(topics), len(ai))
            if ai and (confident(ai, len(pages)) or len(ai) > len(topics)):
                topics = ai
        except Exception as e:
            log.warning("AI mavzu ajratish ishlamadi: %s", e)
    save_topics(db, tb_id, topics)
    return tb_id


async def redetect(db, llm, tb_id: int) -> int:
    """Tasdiqlanmagan darslik mavzularini qaytadan aniqlash (saqlangan sahifa matnidan)."""
    pages = pages_of(db, tb_id)
    topics, conf = detect_topics(pages)
    if conf != "yuqori" and llm is not None:
        from core.ingest.topics import confident
        ai = await detect_topics_ai(llm, pages)
        log.info("qayta aniqlash: qoidalar %d ta, AI %d ta", len(topics), len(ai))
        if ai and (confident(ai, len(pages)) or len(ai) > len(topics)):
            topics = ai
    save_topics(db, tb_id, topics)
    return len(topics)


def pages_of(db, tb_id) -> list[str]:
    return [r["text"] for r in db.q("SELECT text FROM pages WHERE textbook_id=? ORDER BY page_no", (tb_id,))]


def save_topics(db, tb_id: int, topics: list[dict]):
    """Mavzular ro‘yxatini (qayta) yozish — tasdiqlanmagan darslik uchun."""
    pages = pages_of(db, tb_id)
    topics = sorted(topics, key=lambda t: t["page_start"])
    for j, t in enumerate(topics):
        t["page_end"] = max(t["page_start"], (topics[j + 1]["page_start"] - 1) if j + 1 < len(topics) else len(pages))
    db.x("DELETE FROM topics WHERE textbook_id=?", (tb_id,))
    for k, t in enumerate(topics, 1):
        txt = topic_text(pages, t["page_start"], t["page_end"])
        db.insert("topics", textbook_id=tb_id, number=t.get("number") or k, title=t["title"],
                  page_start=t["page_start"], page_end=t["page_end"], text=txt,
                  text_hash=versioning.text_hash(txt), status="active", version=1)


def edit_topic(db, tb_id: int, number: int, title: str | None = None, page_start: int | None = None):
    ts = [dict(number=r["number"], title=r["title"], page_start=r["page_start"]) for r in db.topics(tb_id)]
    found = False
    for t in ts:
        if t["number"] == number:
            found = True
            if title:
                t["title"] = title.strip()[:120]
            if page_start:
                t["page_start"] = int(page_start)
    if not found:
        ts.append({"number": number, "title": title or f"{number}-mavzu", "page_start": int(page_start or 1)})
    ts.sort(key=lambda t: t["number"])
    save_topics(db, tb_id, ts)


def delete_topic(db, tb_id: int, number: int):
    ts = [dict(number=r["number"], title=r["title"], page_start=r["page_start"])
          for r in db.topics(tb_id) if r["number"] != number]
    save_topics(db, tb_id, ts)


def confirm(db, tb_id: int) -> dict | None:
    """O‘qituvchi «Tasdiqlash» bosdi. Oldingi nashr bo‘lsa — versiyalash natijasini qaytaradi."""
    tb = db.textbook(tb_id)
    old = db.one("SELECT id FROM textbooks WHERE grade=? AND subject=? AND id!=? AND is_active=1 "
                 "ORDER BY version DESC LIMIT 1", (tb["grade"], tb["subject"], tb_id))
    res = None
    if old:
        res = versioning.apply(db, old["id"], tb_id)
    db.x("UPDATE textbooks SET status='confirmed', is_active=1 WHERE id=?", (tb_id,))
    return res


async def build_facts(db, llm, tb_id: int, progress=None, concurrency: int | None = None) -> dict:
    """Faktlari hali ajratilmagan mavzular uchun faktlar (bir vaqtda bir nechta mavzu).
    Qayta ishga tushsa, qolgan joyidan davom etadi."""
    import asyncio
    import os
    tb = db.textbook(tb_id)
    pages = pages_of(db, tb_id)
    todo = [r for r in db.topics(tb_id) if not r["facts_done"]]
    total = len(db.topics(tb_id))
    conc = concurrency or int(os.getenv("FACTS_CONCURRENCY", "5") or 5)
    sem = asyncio.Semaphore(max(1, conc))
    state = {"done": 0, "rejected": 0}
    errors = []

    async def one(t):
        async with sem:
            if errors:
                return
            try:
                facts, rej = await extract_facts(llm, pages, dict(t), subject_line(tb))
            except Exception as e:
                errors.append(e)
                return
            with db.lock:
                db.conn.execute("DELETE FROM facts WHERE topic_id=? AND status='active'", (t["id"],))
                db.conn.executemany(
                    "INSERT INTO facts(topic_id,kind,sphere,content,quote,page_no,status,created_at) VALUES(?,?,?,?,?,?, 'active', ?)",
                    [(t["id"], f["kind"], f["sphere"], f["content"], f["quote"], f["page_no"], now()) for f in facts])
                db.conn.execute("UPDATE topics SET facts_done=1 WHERE id=?", (t["id"],))
                db.conn.commit()
            state["done"] += 1
            state["rejected"] += rej
            if progress:
                await progress(t, state["done"], len(todo))

    await asyncio.gather(*(one(t) for t in todo))
    if errors:
        raise errors[0]
    rejected_total = state["rejected"]
    db.x("UPDATE textbooks SET status='ready' WHERE id=?", (tb_id,))
    nf = db.val("SELECT COUNT(*) FROM facts f JOIN topics t ON t.id=f.topic_id WHERE t.textbook_id=? "
                "AND t.status='active' AND f.status='active'", (tb_id,), 0)
    return {"topics": total, "facts": nf, "ocr_pages": tb["ocr_pages"], "rejected": rejected_total}
