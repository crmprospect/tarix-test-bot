"""Bot qayta ishga tushganda yarim qolgan ishlarni tiklash (17-bo‘lim)."""
import json

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from bot.app import App
from bot.ui import kb, e

router = Router(name="recovery")


async def announce(app: App, bot: Bot):
    rows = app.db.q("SELECT * FROM jobs WHERE state='running'")
    for j in rows:
        app.db.x("UPDATE jobs SET state='interrupted' WHERE id=?", (j["id"],))
        p = json.loads(j["params_json"])
        what = (f"«{e(p.get('title', ''))}» testini tuzish" if j["kind"] == "generate"
                else "darslik faktlarini ajratish")
        try:
            await bot.send_message(j["chat_id"], f"🔄 Bot qayta ishga tushdi. {what} yarim qolgan edi. Davom ettiraymi?",
                                   reply_markup=kb([[("▶️ Davom ettirish", f"rec:{j['id']}"), ("❌ Yo‘q", f"recno:{j['id']}")]]))
        except Exception:
            pass


@router.callback_query(F.data.startswith("recno:"))
async def rec_no(c: CallbackQuery, app: App):
    app.db.x("UPDATE jobs SET state='cancelled' WHERE id=?", (int(c.data[6:]),))
    await c.message.edit_text("Yaxshi, bekor qilindi.")
    await c.answer()


@router.callback_query(F.data.startswith("rec:"))
async def rec_yes(c: CallbackQuery, app: App, bot: Bot):
    j = app.db.one("SELECT * FROM jobs WHERE id=?", (int(c.data[4:]),))
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer()
    if not j or j["state"] != "interrupted":
        return
    p = json.loads(j["params_json"])
    app.db.x("UPDATE jobs SET state='running' WHERE id=?", (j["id"],))
    if j["kind"] == "generate":
        from bot.handlers.tests import run_generation
        app.spawn(run_generation(app, bot, j["chat_id"], p, job_id=j["id"]))
    else:
        from bot.handlers.textbooks import build_facts_job
        app.spawn(build_facts_job(app, bot, j["chat_id"], p["tb_id"], job_id=j["id"]))
