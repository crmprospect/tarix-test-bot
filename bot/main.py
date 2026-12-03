"""Botni ishga tushirish: python -m bot.main"""
import asyncio
import logging
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent, FSInputFile

from bot import config
from bot.app import App
from bot.handlers import admin, common, recovery, tests, textbooks
from bot.middlewares.access import AdminOnly
from core.generate import templates, variants
from db.database import DB
from llm.providers import build as build_llm

log = logging.getLogger("main")

COMMANDS = [("start", "Bosh menyu"), ("test", "Test tuzish"), ("blok", "4 tadan mavzu bo‘yicha testlar"),
            ("yuklash", "Darslik yuklash"), ("darsliklar", "Darsliklar"), ("mavzular", "Mavzular ro‘yxati"),
            ("variant", "Tayyor testning varianti"), ("andoza", "Milliy sertifikat andozasi"),
            ("tarix", "Tuzilgan testlar"), ("statistika", "Faktlar va savollar hisobi"),
            ("tekshirish", "Qayta ko‘riladigan savollar"), ("xarajat", "API sarfi"), ("sozlamalar", "Sozlamalar"),
            ("holat", "Bot holati va xatolar"), ("eksport_baza", "Bazani yuklab olish"), ("yordam", "Yo‘riqnoma"), ("myid", "Telegram ID")]


class Redact(logging.Filter):
    """Loglarga kalitlar tushmasin."""

    def __init__(self, secrets):
        super().__init__()
        self.secrets = [s for s in secrets if s and len(s) > 8]

    def filter(self, record):
        msg = record.getMessage()
        for s in self.secrets:
            if s in msg:
                msg = msg.replace(s, "***")
        msg = re.sub(r"\d{6,}:[A-Za-z0-9_-]{30,}", "***", msg)
        msg = re.sub(r"sk-[A-Za-z0-9_-]{20,}", "***", msg)
        record.msg, record.args = msg, ()
        return True


def setup_logging(cfg):
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    red = Redact([cfg.bot_token, cfg.anthropic_key, cfg.openai_key])
    for h in (logging.StreamHandler(), RotatingFileHandler(cfg.data_dir / "bot.log", maxBytes=5_000_000,
                                                           backupCount=3, encoding="utf-8")):
        h.setFormatter(fmt)
        h.addFilter(red)
        root.addHandler(h)
    for noisy in ("httpx", "httpcore", "aiohttp", "anthropic", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def scheduler(app: App, bot: Bot):
    """Har kuni 03:00 da zaxira; yakshanba — adminga zip; muddati o‘tgan qoralamalar bekor."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(app.cfg.timezone)
    except Exception:
        tz = None
    while True:
        try:
            nowl = datetime.now(tz)
            today = nowl.strftime("%Y-%m-%d")
            if nowl.hour >= 3 and app.db.get_setting("last_backup") != today:
                weekly = nowl.weekday() == 6
                path = await asyncio.to_thread(admin.make_backup, app, weekly)
                app.db.set_setting("last_backup", today)
                expired = variants.expire_drafts(app.db, 7)
                log.info("zaxira: %s; bekor qilingan qoralamalar: %s", path.name, expired)
                if weekly and path.stat().st_size < 49 * 1024 * 1024:
                    for uid in app.cfg.admin_ids:
                        try:
                            await bot.send_document(uid, FSInputFile(path), caption="🗄 Haftalik baza nusxasi")
                        except Exception:
                            pass
        except Exception:
            log.exception("rejalashtiruvchi")
        await asyncio.sleep(300)


def build_dispatcher(app: App, bot: Bot) -> Dispatcher:
    from bot import safe
    safe.install()
    dp = Dispatcher(storage=MemoryStorage())
    dp["app"] = app
    guard = AdminOnly(app.cfg.admin_ids, app.cfg.contact)
    dp.message.outer_middleware(guard)
    dp.callback_query.outer_middleware(guard)
    routers = (common.router, recovery.router, admin.router, textbooks.router, tests.router)
    for r in routers:
        r._parent_router = None          # testlarda dispetcher qayta yaratilganda kerak
    dp.include_routers(*routers)

    @dp.errors()
    async def on_error(ev: ErrorEvent):
        if "message is not modified" in str(ev.exception) or "query is too old" in str(ev.exception):
            return True                    # zararsiz Telegram ogohlantirishlari
        log.error("xato: %s", type(ev.exception).__name__, exc_info=ev.exception)
        upd = ev.update
        chat = None
        if upd.message:
            chat = upd.message.chat.id
        elif upd.callback_query and upd.callback_query.message:
            chat = upd.callback_query.message.chat.id
        if chat:
            try:
                await bot.send_message(chat, "⚠️ Kutilmagan xato yuz berdi. Texnik tafsilot logga yozildi. Qayta urinib ko‘ring.")
            except Exception:
                pass
        return True
    return dp


async def main():
    cfg = config.load()
    setup_logging(cfg)
    db = DB(cfg.db_path)
    templates.ensure_default(db)
    llm = build_llm(cfg, db)
    app = App(cfg, db, llm)
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    dp = build_dispatcher(app, bot)
    await bot.delete_webhook(drop_pending_updates=False)    # eski bot webhook qoldirgan bo‘lsa
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in COMMANDS])
    await recovery.announce(app, bot)
    app.spawn(scheduler(app, bot))
    log.info("Bot ishga tushdi. Adminlar soni: %d, provayder: %s", len(cfg.admin_ids), cfg.llm_provider)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
