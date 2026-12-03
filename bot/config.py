"""Sozlamalarni .env dan o‘qish va tekshirish."""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env(path: Path):
    """python-dotenv bo‘lmasa ham ishlaydigan oddiy .env o‘quvchi."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(k.strip(), v)


def _f(name, default):
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return float(default)


def _i(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


@dataclass
class Config:
    bot_token: str = ""
    admin_ids: set = field(default_factory=set)
    llm_provider: str = "anthropic"
    openai_key: str = ""
    anthropic_key: str = ""
    gen_model: str = ""
    verify_model: str = ""
    facts_model: str = ""
    facts_effort: str = ""
    gen_effort: str = ""
    embedding_provider: str = "none"
    embedding_model: str = ""
    sim_reject: float = 0.90
    sim_review: float = 0.84
    max_retries: int = 4
    daily_budget: float = 3.0
    monthly_budget: float = 30.0
    author_line: str = "Tuzuvchi: Asror Boliyev  //  Telegram: @Asror_Boliev"
    header_left: str = "Milliy sertifikat"
    header_right: str = "Prospect o‘quv markazi"
    timezone: str = "Asia/Samarkand"
    contact: str = "@Asror_Boliev"
    block_size: int = 4
    # narxlar: 1 mln token uchun $ (kirish, chiqish) — model nomi bo‘yicha
    prices: dict = field(default_factory=dict)
    data_dir: Path = ROOT / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "bot.db"


DEFAULT_MODELS = {"anthropic": ("claude-sonnet-5-5", "claude-sonnet-5-5"),
                  "openai": ("gpt-5", "gpt-5")}


def load(env_file: Path | None = None, require: bool = True) -> Config:
    _load_env(env_file or ROOT / ".env")
    c = Config()
    c.bot_token = os.getenv("BOT_TOKEN", "").strip()
    c.admin_ids = {int(x) for x in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", "")) if x.strip().isdigit()}
    c.llm_provider = os.getenv("LLM_PROVIDER", "anthropic").strip().lower() or "anthropic"
    c.openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    c.anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    gm, vm = DEFAULT_MODELS.get(c.llm_provider, ("", ""))
    c.gen_model = os.getenv("GEN_MODEL", "").strip() or gm
    c.verify_model = os.getenv("VERIFY_MODEL", "").strip() or vm
    c.facts_model = os.getenv("FACTS_MODEL", "").strip() or c.gen_model
    c.facts_effort = os.getenv("FACTS_REASONING_EFFORT", "").strip().lower()
    c.gen_effort = os.getenv("GEN_REASONING_EFFORT", "low").strip().lower()
    c.embedding_provider = os.getenv("EMBEDDING_PROVIDER", "none").strip().lower() or "none"
    c.embedding_model = os.getenv("EMBEDDING_MODEL", "").strip() or "text-embedding-3-small"
    c.sim_reject = _f("SIMILARITY_REJECT", 0.90)
    c.sim_review = _f("SIMILARITY_REVIEW", 0.84)
    c.max_retries = _i("MAX_RETRIES_PER_QUESTION", 4)
    c.daily_budget = _f("DAILY_BUDGET_USD", 3.0)
    c.monthly_budget = _f("MONTHLY_BUDGET_USD", 30.0)
    c.author_line = os.getenv("AUTHOR_LINE", c.author_line)
    c.header_left = os.getenv("HEADER_LEFT", c.header_left)
    c.header_right = os.getenv("HEADER_RIGHT", c.header_right)
    c.timezone = os.getenv("TIMEZONE", c.timezone)
    c.contact = os.getenv("CONTACT", c.contact)
    c.block_size = _i("BLOCK_SIZE", 4)
    c.prices = {
        "default": (_f("PRICE_INPUT_PER_MTOK", 2.0), _f("PRICE_OUTPUT_PER_MTOK", 10.0)),
        "cache_read_factor": _f("PRICE_CACHE_READ_FACTOR", 0.1),
        "cache_write_factor": _f("PRICE_CACHE_WRITE_FACTOR", 1.25),
    }
    if os.getenv("PRICE_FACTS_INPUT_PER_MTOK"):
        c.prices[c.facts_model] = (_f("PRICE_FACTS_INPUT_PER_MTOK", 0.25), _f("PRICE_FACTS_OUTPUT_PER_MTOK", 2.0))
    if os.getenv("DATA_DIR"):
        c.data_dir = Path(os.getenv("DATA_DIR"))
    if require:
        missing = []
        if not c.bot_token:
            missing.append("BOT_TOKEN — @BotFather bergan token")
        if not c.admin_ids:
            missing.append("ADMIN_IDS — sizning Telegram ID ingiz (botda /myid)")
        if c.llm_provider == "anthropic" and not c.anthropic_key:
            missing.append("ANTHROPIC_API_KEY — Claude API kaliti")
        if c.llm_provider == "openai" and not c.openai_key:
            missing.append("OPENAI_API_KEY — OpenAI API kaliti")
        if c.llm_provider not in ("anthropic", "openai"):
            missing.append("LLM_PROVIDER — 'anthropic' yoki 'openai' bo‘lishi kerak")
        if c.embedding_provider == "openai" and not c.openai_key:
            missing.append("OPENAI_API_KEY — EMBEDDING_PROVIDER=openai uchun kerak (yoki EMBEDDING_PROVIDER=none qiling)")
        if missing:
            raise SystemExit(".env faylida quyidagilar yetishmayapti:\n  - " + "\n  - ".join(missing))
    c.data_dir.mkdir(parents=True, exist_ok=True)
    return c
