"""SQLite baza: sxema va asosiy amallar (standart sqlite3, qo‘shimcha kutubxonasiz)."""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS textbooks(
  id INTEGER PRIMARY KEY, grade INTEGER, subject TEXT, edition_year INTEGER, title TEXT,
  file_hash TEXT, file_path TEXT, page_offset INTEGER DEFAULT 0, pages_count INTEGER, ocr_pages INTEGER DEFAULT 0, version INTEGER DEFAULT 1, is_active INTEGER DEFAULT 1,
  status TEXT DEFAULT 'pending',            -- pending (mavzular tasdiqlanmagan) / confirmed / ready
  uploaded_at TEXT);
CREATE TABLE IF NOT EXISTS pages(
  id INTEGER PRIMARY KEY, textbook_id INTEGER REFERENCES textbooks(id) ON DELETE CASCADE,
  page_no INTEGER, text TEXT, ocr_used INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_pages_tb ON pages(textbook_id, page_no);
CREATE TABLE IF NOT EXISTS topics(
  id INTEGER PRIMARY KEY, textbook_id INTEGER REFERENCES textbooks(id) ON DELETE CASCADE,
  number INTEGER, title TEXT, page_start INTEGER, page_end INTEGER, text TEXT, text_hash TEXT,
  status TEXT DEFAULT 'active', version INTEGER DEFAULT 1, reuse_allowed INTEGER DEFAULT 0,
  facts_done INTEGER DEFAULT 0, prev_topic_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_topics_tb ON topics(textbook_id, number);
CREATE TABLE IF NOT EXISTS facts(
  id INTEGER PRIMARY KEY, topic_id INTEGER REFERENCES topics(id) ON DELETE CASCADE,
  kind TEXT, sphere TEXT, content TEXT, quote TEXT, page_no INTEGER, embedding TEXT,
  status TEXT DEFAULT 'active', created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_facts_topic ON facts(topic_id, status);
CREATE TABLE IF NOT EXISTS fact_usage(
  fact_id INTEGER, question_type TEXT, question_id INTEGER, test_id INTEGER, used_at TEXT);
CREATE INDEX IF NOT EXISTS ix_fu ON fact_usage(fact_id);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY, topic_id INTEGER, grade INTEGER, subject TEXT, type TEXT, difficulty TEXT,
  stem TEXT, options_json TEXT, answer TEXT, extra_json TEXT, explanation TEXT, source_pages TEXT,
  norm_hash TEXT, embedding TEXT, status TEXT DEFAULT 'draft', reject_reason TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_q_hash ON questions(norm_hash);
CREATE INDEX IF NOT EXISTS ix_q_scope ON questions(grade, subject, status);
CREATE TABLE IF NOT EXISTS question_facts(question_id INTEGER, fact_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_qf_q ON question_facts(question_id);
CREATE INDEX IF NOT EXISTS ix_qf_f ON question_facts(fact_id);
CREATE TABLE IF NOT EXISTS tests(
  id INTEGER PRIMARY KEY, title TEXT, params_json TEXT, status TEXT DEFAULT 'draft',
  variant_no INTEGER DEFAULT 1, parent_test_id INTEGER, created_at TEXT,
  docx_path TEXT, pdf_path TEXT, key_path TEXT, key_docx_path TEXT, chat_id INTEGER);
CREATE TABLE IF NOT EXISTS test_questions(test_id INTEGER, question_id INTEGER, position INTEGER,
  options_override TEXT, answer_override TEXT);
CREATE INDEX IF NOT EXISTS ix_tq ON test_questions(test_id, position);
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY, name TEXT, spec_json TEXT,
  is_default INTEGER DEFAULT 0, approved INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS usage_log(id INTEGER PRIMARY KEY, ts TEXT, provider TEXT, model TEXT,
  purpose TEXT, input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL);
CREATE TABLE IF NOT EXISTS users(telegram_id INTEGER PRIMARY KEY, name TEXT, role TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, kind TEXT, chat_id INTEGER, params_json TEXT,
  state TEXT DEFAULT 'running', progress_json TEXT, created_at TEXT, updated_at TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # --- umumiy ---
    def x(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def q(self, sql, args=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def val(self, sql, args=(), default=None):
        r = self.one(sql, args)
        return default if r is None or r[0] is None else r[0]

    def insert(self, table, **kw) -> int:
        cols = ",".join(kw)
        ph = ",".join("?" * len(kw))
        return self.x(f"INSERT INTO {table}({cols}) VALUES({ph})", tuple(kw.values())).lastrowid

    def backup_to(self, dest: Path):
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            b = sqlite3.connect(str(dest))
            self.conn.backup(b)
            b.close()

    # --- sozlamalar ---
    def get_setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        if r is None:
            return default
        try:
            return json.loads(r[0])
        except Exception:
            return r[0]

    def set_setting(self, key, value):
        self.x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(value, ensure_ascii=False)))

    # --- xarajat ---
    def log_usage(self, provider, model, purpose, tin, tout, cost):
        self.insert("usage_log", ts=now(), provider=provider, model=model, purpose=purpose,
                    input_tokens=int(tin), output_tokens=int(tout), cost_usd=float(cost))

    def spent(self, since_iso: str) -> float:
        return float(self.val("SELECT SUM(cost_usd) FROM usage_log WHERE ts>=?", (since_iso,), 0.0))

    # --- darsliklar ---
    def textbook(self, tb_id):
        return self.one("SELECT * FROM textbooks WHERE id=?", (tb_id,))

    def textbooks(self, active_only=False):
        sql = "SELECT * FROM textbooks" + (" WHERE is_active=1" if active_only else "") + " ORDER BY grade, subject, version"
        return self.q(sql)

    def topics(self, tb_id, active_only=True):
        sql = "SELECT * FROM topics WHERE textbook_id=?" + (" AND status='active'" if active_only else "") + " ORDER BY number"
        return self.q(sql, (tb_id,))

    def topic(self, topic_id):
        return self.one("SELECT * FROM topics WHERE id=?", (topic_id,))

    def facts(self, topic_id, status="active"):
        return self.q("SELECT * FROM facts WHERE topic_id=? AND status=? ORDER BY page_no, id", (topic_id, status))

    def fact_usage_types(self, fact_id) -> list[str]:
        return [r[0] for r in self.q("SELECT question_type FROM fact_usage WHERE fact_id=?", (fact_id,))]

    # --- savollar ---
    def scope_questions(self, grade, subject, exclude_ids=()):
        """Takrorlanmaslik uchun: shu sinf+fan bo‘yicha barcha savollar (rad etilgan qoralama ham, 10.6)."""
        rows = self.q("SELECT * FROM questions WHERE grade=? AND subject=? AND "
                      "(status!='rejected' OR reject_reason LIKE 'qoralama%')", (grade, subject))
        ex = set(exclude_ids)
        return [r for r in rows if r["id"] not in ex]

    def question_facts(self, qid) -> list[int]:
        return [r[0] for r in self.q("SELECT fact_id FROM question_facts WHERE question_id=?", (qid,))]

    def test_questions(self, test_id):
        return self.q("SELECT q.*, tq.position, tq.options_override, tq.answer_override FROM test_questions tq "
                      "JOIN questions q ON q.id=tq.question_id WHERE tq.test_id=? ORDER BY tq.position", (test_id,))
