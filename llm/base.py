"""AI provayderlar uchun umumiy qatlam: qayta urinish, xarajat logi, limit nazorati."""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

log = logging.getLogger("llm")


class BudgetExceeded(Exception):
    pass


class LLMUnavailable(Exception):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0


class Provider:
    """Har bir provayder shu ikkala usulni bajaradi."""
    name = "base"

    async def json_call(self, *, model: str, system: str, context: str | None, user: str,
                        tool_name: str, schema: dict, max_tokens: int, effort: str = "") -> tuple[dict, Usage]:
        raise NotImplementedError

    async def embed(self, texts: list[str], model: str) -> tuple[list[list[float]], Usage]:
        raise NotImplementedError


def _local_midnight_utc(tz_name: str) -> tuple[str, str]:
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone(timedelta(hours=5))
    now = datetime.now(tz)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    return (day.astimezone(timezone.utc).isoformat(timespec="seconds"),
            month.astimezone(timezone.utc).isoformat(timespec="seconds"))


class LLM:
    """Bot ichida ishlatiladigan yagona kirish nuqtasi."""

    def __init__(self, cfg, db, provider: Provider, fallback: Provider | None = None,
                 embedder: Provider | None = None, sleep=asyncio.sleep):
        self.cfg, self.db = cfg, db
        self.provider, self.fallback, self.embedder = provider, fallback, embedder
        self.use_fallback = False
        self._sleep = sleep

    # ---------------- limitlar
    def budgets(self) -> tuple[float, float]:
        d = self.db.get_setting("daily_budget", self.cfg.daily_budget)
        m = self.db.get_setting("monthly_budget", self.cfg.monthly_budget)
        return float(d), float(m)

    def spent(self) -> tuple[float, float]:
        d0, m0 = _local_midnight_utc(self.cfg.timezone)
        return self.db.spent(d0), self.db.spent(m0)

    def check_budget(self, extra: float = 0.0):
        sd, sm = self.spent()
        bd, bm = self.budgets()
        if sd + extra > bd:
            raise BudgetExceeded(f"Kunlik limit tugadi: ${sd:.2f} / ${bd:.2f}. Ertaga davom etadi "
                                 f"yoki /sozlamalar da limitni oshiring.")
        if sm + extra > bm:
            raise BudgetExceeded(f"Oylik limit tugadi: ${sm:.2f} / ${bm:.2f}. /sozlamalar da limitni oshiring.")

    def cost(self, model: str, u: Usage) -> float:
        p = self.cfg.prices
        pin, pout = p.get(model, p["default"])
        return (u.input_tokens * pin + u.output_tokens * pout
                + u.cache_read * pin * p["cache_read_factor"]
                + u.cache_write * pin * p["cache_write_factor"]) / 1_000_000

    def estimate(self, in_tokens: int, out_tokens: int, model: str | None = None) -> float:
        return self.cost(model or self.cfg.gen_model, Usage(in_tokens, out_tokens))

    # ---------------- chaqiruvlar
    async def json(self, purpose: str, *, system: str, user: str, tool_name: str, schema: dict,
                   context: str | None = None, verify: bool = False, max_tokens: int = 8000,
                   model: str | None = None, effort: str = "") -> dict:
        self.check_budget()
        prov = self.fallback if (self.use_fallback and self.fallback) else self.provider
        model = model or (self.cfg.verify_model if verify else self.cfg.gen_model)
        if prov is self.fallback and prov is not None:
            model = getattr(prov, "default_model", model)
        last = None
        for attempt in range(5):
            try:
                data, usage = await prov.json_call(model=model, system=system, context=context, user=user,
                                                   tool_name=tool_name, schema=schema, max_tokens=max_tokens,
                                                   effort=effort)
                c = self.cost(model, usage)
                self.db.log_usage(prov.name, model, purpose, usage.input_tokens + usage.cache_read + usage.cache_write,
                                  usage.output_tokens, c)
                return data
            except BudgetExceeded:
                raise
            except Exception as e:      # tarmoq / 5xx / 429
                last = e
                log.warning("AI chaqiruvi xato (%s, urinish %d): %s: %s", purpose, attempt + 1, type(e).__name__,
                            str(e)[:160])
                if _is_fatal(e) or attempt == 4:
                    break
                await self._sleep(_wait_for(e, attempt))
        raise LLMUnavailable(_human_error(last))

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not self.embedder or not texts:
            return None
        self.check_budget()
        for attempt in range(3):
            try:
                vecs, usage = await self.embedder.embed(texts, self.cfg.embedding_model)
                self.db.log_usage(self.embedder.name, self.cfg.embedding_model, "embedding",
                                  usage.input_tokens, 0, self.cost(self.cfg.embedding_model, usage))
                return vecs
            except Exception as e:
                log.warning("Embedding xato: %s", type(e).__name__)
                await self._sleep(2 * (3 ** attempt))
        return None     # embedding bo‘lmasa, matn o‘xshashligi ishlatiladi


def _wait_for(e: Exception, attempt: int) -> float:
    """429 da provayder aytgan vaqt (yoki 20, 40, 60 s), boshqa xatolarda 3, 9, 27 s."""
    s = (type(e).__name__ + " " + str(e)).lower()
    try:
        ra = float(getattr(getattr(e, "response", None), "headers", {}).get("retry-after", 0) or 0)
    except Exception:
        ra = 0
    if "ratelimit" in s or "429" in s or "rate limit" in s:
        return min(90, max(ra, 20 * (attempt + 1)))
    return min(60, 3 * (3 ** attempt))


def _is_fatal(e: Exception) -> bool:
    s = (type(e).__name__ + " " + str(e)).lower()
    return any(k in s for k in ("authentication", "permission", "invalid_api_key", "401", "403",
                                "credit balance", "no credits", "credits remaining", "insufficient_quota",
                                "billing", "notfound", "not_found"))


def _human_error(e: Exception | None) -> str:
    if e is None:
        return "AI xizmati javob bermadi."
    s = (type(e).__name__ + " " + str(e)).lower()
    if "authentication" in s or "401" in s or "invalid_api_key" in s:
        return "API kaliti noto‘g‘ri. Serverdagi .env faylida kalitni tekshiring."
    if any(k in s for k in ("credit balance", "no credits", "credits remaining", "insufficient_quota", "billing")):
        return ("AI hisobida mablag‘ tugagan (OpenAI: «no credits remaining»). platform.openai.com → Billing "
                "bo‘limida hisobni to‘ldiring, keyin qayta urinib ko‘ring.")
    if "not_found" in s or "notfound" in s or "404" in s:
        return "Model nomi noto‘g‘ri (.env dagi GEN_MODEL / VERIFY_MODEL)."
    if "overloaded" in s or "529" in s or "rate" in s or "429" in s:
        return "AI xizmati hozir band. Bir necha daqiqadan keyin qayta urinib ko‘ring."
    return "AI xizmati bilan aloqa bo‘lmadi (3 marta urinildi). Keyinroq qayta urinib ko‘ring."
