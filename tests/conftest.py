import asyncio
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot import config  # noqa: E402
from db.database import DB  # noqa: E402
from llm.base import LLM  # noqa: E402
from tests.mockai import MockAI  # noqa: E402

NAMES = ["Alibek", "Bahodir", "Davron", "Farhod", "G‘ayrat", "Hamid", "Jasur", "Komil", "Laziz", "Murod", "Nodir",
         "Otabek", "Pulat", "Rustam", "Sardor", "Tohir", "Umid", "Vohid", "Xurshid", "Yusuf", "Zafar", "Shavkat",
         "Ilhom", "Erkin", "Anvar", "Botir", "Dilshod", "Elyor", "Fozil", "Gulom", "Husan", "Ikrom"]
PLACES = ["Samarqand", "Buxoro", "Xiva", "Termiz", "Qarshi", "Navoiy", "Jizzax", "Guliston", "Andijon", "Namangan",
          "Farg‘ona", "Qo‘qon", "Marg‘ilon", "Urganch", "Nukus", "Denov"]
VERBS = ["qal’a qurdirdi", "shartnoma imzoladi", "islohot o‘tkazdi", "madrasa barpo etdi", "qo‘shin to‘pladi",
         "soliqlarni kamaytirdi", "kitob yozdi", "elchilar yubordi", "bozor ochdi", "kanal qazdirdi"]


def synthetic_pages(n_topics=4, per_topic=2, sentences=14, seed=0):
    rng = random.Random(seed)
    pages = ["Mundarija\n" + "\n".join(f"{i}-mavzu. Sinov mavzusi {i}" for i in range(1, 4))]
    year = 1400
    for t in range(1, n_topics + 1):
        for k in range(per_topic):
            lines = []
            if k == 0:
                lines.append(f"{t}-mavzu. Sinov mavzusi {t}")
            for s in range(sentences):
                year += rng.randint(1, 3)
                who = f"{rng.choice(NAMES)}bek {rng.choice(NAMES)}ov"
                lines.append(f"{year}-yilda {who} {rng.choice(PLACES)} shahrida {rng.choice(VERBS)} va bu voqea "
                             f"o‘lkada muhim ahamiyatga ega bo‘ldi.")
            pages.append(" ".join(lines[:1]) + "\n" + " ".join(lines[1:]))
    return pages


@pytest.fixture
def cfg(tmp_path):
    c = config.load(env_file=Path("/nonexistent"), require=False)
    c.data_dir = tmp_path
    c.admin_ids = {42}
    c.max_retries = 4
    c.daily_budget = 100.0
    c.monthly_budget = 1000.0
    return c


@pytest.fixture
def db(cfg):
    return DB(cfg.db_path)


@pytest.fixture
def ai():
    return MockAI()


@pytest.fixture
def llm(cfg, db, ai):
    async def nosleep(s):
        return None
    return LLM(cfg, db, ai.provider(), sleep=nosleep)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def textbook(db, llm):
    """Sintetik darslik: 4 mavzu, faktlar ajratilgan, tayyor."""
    from core.ingest import service, versioning
    from db.database import now
    return make_textbook(db, llm, synthetic_pages())


def make_textbook(db, llm, pages, grade=9, subject="Jahon tarixi", year=2024):
    from core.ingest import service
    from core.ingest.topics import detect_topics
    from db.database import now
    tb_id = db.insert("textbooks", grade=grade, subject=subject, edition_year=year, title="sinov",
                      file_hash=str(random.random()), pages_count=len(pages), version=1, is_active=0,
                      status="pending", uploaded_at=now())
    for i, t in enumerate(pages, 1):
        db.insert("pages", textbook_id=tb_id, page_no=i, text=t, ocr_used=0)
    topics, _ = detect_topics(pages)
    service.save_topics(db, tb_id, topics)
    service.confirm(db, tb_id)
    run(service.build_facts(db, llm, tb_id))
    return tb_id
