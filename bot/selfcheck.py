"""O‘rnatishdan keyingi tekshiruv: Telegram token va AI kaliti ishlayaptimi (kalitlar ekranga chiqmaydi)."""
import asyncio

from bot import config
from db.database import DB
from llm.providers import build


async def main():
    cfg = config.load()
    ok = True
    try:
        from aiogram import Bot
        bot = Bot(cfg.bot_token)
        me = await bot.get_me()
        print(f"✅ Telegram: @{me.username}")
        await bot.session.close()
    except Exception as e:
        ok = False
        print(f"❌ Telegram token ishlamadi: {type(e).__name__}")
    try:
        llm = build(cfg, DB(cfg.db_path))
        r = await llm.json("tekshiruv", system="Test.", user="Javob: {\"ok\": true} qaytaring (JSON).",
                           tool_name="save", schema={"type": "object", "properties": {"ok": {"type": "boolean"}},
                                                     "required": ["ok"]}, max_tokens=2000)
        print(f"✅ AI ({cfg.llm_provider}, {cfg.gen_model}): ishlayapti")
    except Exception as e:
        ok = False
        print(f"❌ AI ({cfg.llm_provider}, {cfg.gen_model}): {e}")
    if cfg.facts_model != cfg.gen_model:
        try:
            await llm.json("tekshiruv", system="Test.", user="Javob: {\"ok\": true} qaytaring (JSON).",
                           tool_name="save", schema={"type": "object", "properties": {"ok": {"type": "boolean"}},
                                                     "required": ["ok"]}, max_tokens=2000,
                           model=cfg.facts_model, effort=cfg.facts_effort)
            print(f"✅ Faktlar modeli ({cfg.facts_model}): ishlayapti")
        except Exception as e:
            ok = False
            print(f"❌ Faktlar modeli ({cfg.facts_model}): {e}")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
