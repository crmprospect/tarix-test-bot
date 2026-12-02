"""Bot uchun umumiy obyektlar (konfiguratsiya, baza, AI, navbatdagi ishlar)."""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from db.database import DB, now

log = logging.getLogger("app")


@dataclass
class App:
    cfg: object
    db: DB
    llm: object
    gen_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    builders: dict = field(default_factory=dict)        # job_id -> Builder (yetishmovchilik javobini kutayotgan)
    tasks: set = field(default_factory=set)

    @property
    def out_dir(self) -> Path:
        return self.cfg.data_dir / "tests"

    @property
    def inbox(self) -> Path:
        p = self.cfg.data_dir / "inbox"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    # ---------- ishlar (qayta ishga tushganda tiklash uchun)
    def job_start(self, kind: str, chat_id: int, params: dict) -> int:
        return self.db.insert("jobs", kind=kind, chat_id=chat_id, params_json=json.dumps(params, ensure_ascii=False),
                              state="running", created_at=now(), updated_at=now())

    def job_end(self, job_id: int, state: str = "done"):
        self.db.x("UPDATE jobs SET state=?, updated_at=? WHERE id=?", (state, now(), job_id))

    def setting(self, key, default=None):
        return self.db.get_setting(key, default)
