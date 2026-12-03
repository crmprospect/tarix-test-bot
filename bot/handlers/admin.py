"""/andoza, /statistika, /tekshirish, /xarajat, /sozlamalar, /eksport_baza."""
import asyncio
import json
import logging
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from bot.app import App
from bot.ui import kb, chunks, e, tb_name, question_html, MENU_ALIASES
from core.generate import templates
from core.generate.prompts import TEMPLATE_SYSTEM
from db.database import now
from llm.base import BudgetExceeded, LLMUnavailable

router = Router(name="admin")
log = logging.getLogger("admin")


class Tpl(StatesGroup):
    waiting_file = State()


class Sett(StatesGroup):
    value = State()


# ================================================================== /andoza
@router.message(Command("andoza"))
async def andoza(m: Message, state: FSMContext, app: App):
    await state.clear()
    cur = templates.milliy_template(app.db)
    std = templates.MILLIY_DEFAULT
    txt = ("<b>Milliy sertifikat andozasi</b>\n\n" +
           (f"✅ Tasdiqlangan andoza:\n{templates.describe(cur)}" if cur else
            "Hali tasdiqlanmagan — «Milliy sertifikat to‘liq varianti» rejimi yopiq.\n\n"
            f"Botdagi standart andoza:\n{templates.describe(std)}") +
           "\n\nAndoza faqat <b>tuzilish</b>ni saqlaydi (bo‘limlar, turlar, soni) — namunadagi savollar saqlanmaydi va ko‘chirilmaydi.")
    await m.answer(txt, reply_markup=kb([[("✅ Standart andozani tasdiqlash", "tpl_std")],
                                         [("📄 Rasmiy namunani yuklash (PDF/Word)", "tpl_up")]]))


@router.callback_query(F.data == "tpl_std")
async def tpl_std(c: CallbackQuery, app: App):
    templates.ensure_default(app.db)
    app.db.x("UPDATE templates SET is_default=0")
    app.db.x("UPDATE templates SET approved=1, is_default=1 WHERE name=?", (templates.MILLIY_DEFAULT["name"],))
    await c.message.edit_text("✅ Standart Milliy sertifikat andozasi tasdiqlandi. Endi /blok va /test da "
                              "«Milliy sertifikat (45 ta)» rejimi ochiq.")
    await c.answer()


@router.callback_query(F.data == "tpl_up")
async def tpl_up(c: CallbackQuery, state: FSMContext):
    await state.set_state(Tpl.waiting_file)
    await c.message.edit_text("Milliy sertifikat namunaviy testini (PDF yoki .docx) yuboring. Bot faqat uning tuzilishini oladi.")
    await c.answer()


TPL_SCHEMA = {
    "type": "object",
    "properties": {"sections": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "columns": {"type": "integer"},
            "slots": {"type": "array", "items": {"type": "object", "properties": {
                "type": {"type": "string", "enum": list(templates.TYPES)},
                "sphere": {"type": "string", "enum": ["siyosiy", "ijtimoiy-iqtisodiy", "madaniyat"]},
                "count": {"type": "integer"}}, "required": ["type", "sphere", "count"]}}},
        "required": ["columns", "slots"]}}},
    "required": ["sections"],
}


def _sample_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(str(path)).paragraphs)
    from core.ingest.pdf_reader import read_pdf
    pages = read_pdf(path, ocr=False)["pages"]
    return "\n".join(f"[[p{i + 1}]]\n{t}" for i, t in enumerate(pages[:16]))


@router.message(Tpl.waiting_file, F.document)
async def tpl_file(m: Message, state: FSMContext, app: App, bot: Bot):
    d = m.document
    name = (d.file_name or "").lower()
    if not name.endswith((".pdf", ".docx")):
        await m.answer("PDF yoki .docx yuboring.")
        return
    if (d.file_size or 0) > 20 * 1024 * 1024:
        await m.answer("Fayl 20 MB dan katta. Faqat bitta variant sahifalarini ajratib yuboring.")
        return
    dest = app.cfg.data_dir / "uploads" / f"andoza_{d.file_unique_id}{Path(name).suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    await bot.download(d, destination=dest)
    msg = await m.answer("⏳ Namuna tahlil qilinmoqda (faqat tuzilish)…")
    try:
        text = await asyncio.to_thread(_sample_text, dest)
        types = "\n".join(f"{k} — {v[0]}" for k, v in templates.TYPES.items())
        data = await app.llm.json("andoza tahlili", system=TEMPLATE_SYSTEM,
                                  user=("Namunaviy testning BITTA variantini (birinchisini) tahlil qiling. Bo‘limlar tartibida "
                                        "har bo‘limdagi topshiriqlarni turi va sohasi bo‘yicha sanang. 33–35 kabi umumiy A–F "
                                        f"ro‘yxatli uchlik — bitta list_block (count=1).\nTurlar:\n{types}\n\nNAMUNA:\n{text[:60000]}"),
                                  tool_name="save_template", schema=TPL_SCHEMA, max_tokens=3000)
    except (BudgetExceeded, LLMUnavailable) as ex:
        await msg.edit_text(f"⚠️ {e(ex)}")
        return
    except Exception as ex:
        log.exception("andoza")
        await msg.edit_text(f"⚠️ Namunani o‘qib bo‘lmadi: {e(ex)}")
        return
    finally:
        dest.unlink(missing_ok=True)       # namuna fayli saqlanmaydi
    spec = {"name": "Milliy sertifikat (namuna asosida)", "kind": "milliy", "sections": []}
    for sec in data.get("sections", []):
        slots = []
        for s in sec.get("slots", []):
            if s.get("type") in templates.TYPES:
                slots += [{"type": s["type"], "sphere": s.get("sphere", "siyosiy")}] * max(0, min(int(s.get("count", 0)), 60))
        if slots:
            spec["sections"].append({"title": "", "columns": 2 if int(sec.get("columns", 1)) >= 2 else 1, "slots": slots})
    n = templates.slot_count(spec) if spec["sections"] else 0
    if not 10 <= n <= 80:
        await msg.edit_text(f"Tuzilish aniqlanmadi ({n} ta topshiriq). Standart andozadan foydalanishingiz mumkin: /andoza")
        await state.clear()
        return
    await state.update_data(spec=spec)
    await msg.edit_text("Namunadan olingan tuzilish:\n\n" + templates.describe(spec) + "\n\nTasdiqlaysizmi?",
                        reply_markup=kb([[("✅ Tasdiqlash", "tpl_ok")], [("❌ Bekor qilish", "cancel")]]))


@router.callback_query(F.data == "tpl_ok")
async def tpl_ok(c: CallbackQuery, state: FSMContext, app: App):
    d = await state.get_data()
    await state.clear()
    if "spec" not in d:
        await c.answer("Eskirgan", show_alert=True)
        return
    app.db.x("UPDATE templates SET is_default=0")
    app.db.insert("templates", name=d["spec"]["name"], spec_json=json.dumps(d["spec"], ensure_ascii=False),
                  is_default=1, approved=1, created_at=now())
    await c.message.edit_text("✅ Andoza saqlandi va tasdiqlandi.")
    await c.answer()


# ================================================================== /statistika
@router.message(Command("statistika"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "statistika"]))
async def stats_cmd(m: Message, app: App):
    tbs = [tb for tb in app.db.textbooks(active_only=True) if tb["status"] != "pending"]
    if not tbs:
        await m.answer("Hali tayyor darslik yo‘q.")
        return
    await m.answer("Qaysi darslik?", reply_markup=kb([[(tb_name(tb), f"stat:{tb['id']}")] for tb in tbs]))


@router.callback_query(F.data.startswith("stat:"))
async def stats_tb(c: CallbackQuery, app: App):
    tb_id = int(c.data[5:])
    tb = app.db.textbook(tb_id)
    lines = [f"<b>{e(tb_name(tb))}</b>", "Mavzu: fakt jami / ishlatilgan / qolgan → yana ≈ savol", ""]
    tot = [0, 0, 0]
    for t in app.db.topics(tb_id):
        facts = app.db.facts(t["id"])
        used = app.db.val(
            "SELECT COUNT(DISTINCT f.id) FROM facts f WHERE f.topic_id=? AND f.status='active' AND ("
            "f.id IN (SELECT fact_id FROM fact_usage) OR f.id IN (SELECT qf.fact_id FROM question_facts qf JOIN questions q "
            "ON q.id=qf.question_id WHERE q.status IN ('draft','approved','needs_review')))", (t["id"],), 0)
        free = len(facts) - used
        tot = [tot[0] + len(facts), tot[1] + used, tot[2] + free]
        lines.append(f"{t['number']}. {len(facts)} / {used} / {free} → ≈{int(free / 1.7)}"
                     + (" ♻️" if t["reuse_allowed"] else ""))
    nq = app.db.val("SELECT COUNT(*) FROM questions WHERE grade=? AND subject=? AND status='approved'",
                    (tb["grade"], tb["subject"]), 0)
    lines += ["", f"Jami: {tot[0]} fakt, ishlatilgan {tot[1]}, qolgan {tot[2]}. Tasdiqlangan savollar: {nq}.",
              "♻️ — qayta ishlatishga ruxsat berilgan mavzu."]
    await c.message.edit_text("\n".join(lines)[:4000])
    await c.answer()


# ================================================================== /tekshirish
@router.message(Command("tekshirish"))
async def review_cmd(m: Message, app: App):
    await show_needs_review(m, app, edit=False)


async def show_needs_review(msg: Message, app: App, edit=True):
    r = app.db.one("SELECT * FROM questions WHERE status='needs_review' ORDER BY id LIMIT 1")
    n = app.db.val("SELECT COUNT(*) FROM questions WHERE status='needs_review'", (), 0)
    if not r:
        txt = "Qayta ko‘rib chiqiladigan savol yo‘q. ✅"
        await (msg.edit_text(txt) if edit else msg.answer(txt))
        return
    txt = (f"Qayta ko‘rish kerak: {n} ta. Sabab: {e(r['reject_reason'])}.\nYangi nashr matni bo‘yicha hali ham to‘g‘rimi?\n\n"
           + question_html(r, number=r["id"]))
    markup = kb([[("✅ Hali ham to‘g‘ri", f"nr_ok:{r['id']}"), ("🗑 Rad etish", f"nr_no:{r['id']}")]])
    await (msg.edit_text(txt, reply_markup=markup) if edit else msg.answer(txt, reply_markup=markup))


@router.callback_query(F.data.startswith(("nr_ok:", "nr_no:")))
async def nr(c: CallbackQuery, app: App):
    qid = int(c.data[6:])
    if c.data.startswith("nr_ok"):
        app.db.x("UPDATE questions SET status='approved', reject_reason=NULL WHERE id=?", (qid,))
    else:
        app.db.x("UPDATE questions SET status='rejected', reject_reason='qoralama: yangi nashrda eskirgan' WHERE id=?", (qid,))
    await show_needs_review(c.message, app)
    await c.answer()


# ================================================================== /xarajat
@router.message(Command("xarajat"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "xarajat"]))
async def costs(m: Message, app: App):
    sd, sm = app.llm.spent()
    bd, bm = app.llm.budgets()
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    rows = app.db.q("SELECT purpose, COUNT(*), SUM(cost_usd) FROM usage_log WHERE ts>=? GROUP BY purpose "
                    "ORDER BY SUM(cost_usd) DESC", (since,))
    lines = [f"💰 <b>API sarfi</b>", f"Bugun: ${sd:.2f} / ${bd:.2f} (qoldi ${max(0, bd - sd):.2f})",
             f"Shu oy: ${sm:.2f} / ${bm:.2f} (qoldi ${max(0, bm - sm):.2f})", "", "Oxirgi 30 kun, maqsad bo‘yicha:"]
    lines += [f"• {e(p)}: {n} chaqiruv, ${c or 0:.2f}" for p, n, c in rows] or ["—"]
    lines.append("\n<i>Narxlar taxminiy (.env dagi PRICE_* bo‘yicha). Aniq hisob — provayder kabinetida.</i>")
    await m.answer("\n".join(lines))


# ================================================================== /sozlamalar
def settings_text(app: App) -> str:
    bd, bm = app.llm.budgets()
    return (f"⚙️ <b>Sozlamalar</b>\n"
            f"• Blok hajmi: {app.setting('block_size', app.cfg.block_size)} mavzu\n"
            f"• Standart qiyinlik (/blok): {app.setting('default_difficulty', 'aralash')}\n"
            f"• Kunlik limit: ${bd:.2f} · Oylik limit: ${bm:.2f}\n"
            f"• Qayta ishlatish ruxsati: mavzular bo‘yicha (pastdagi tugma)")


SETT_MENU = kb([[("Blok hajmi", "set:block_size"), ("Qiyinlik", "set:default_difficulty")],
                [("Kunlik limit", "set:daily_budget"), ("Oylik limit", "set:monthly_budget")],
                [("♻️ Qayta ishlatish (mavzular)", "set:reuse")]])


@router.message(Command("sozlamalar"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "sozlamalar"]))
async def settings(m: Message, state: FSMContext, app: App):
    await state.clear()
    await m.answer(settings_text(app), reply_markup=SETT_MENU)


@router.callback_query(F.data.startswith("set:"))
async def set_pick(c: CallbackQuery, state: FSMContext, app: App):
    key = c.data[4:]
    if key == "default_difficulty":
        await c.message.edit_text("Standart qiyinlik:", reply_markup=kb(
            [[(x, f"setd:{i}") for i, x in enumerate(("oson", "o‘rta", "qiyin", "aralash"))]]))
    elif key == "reuse":
        tbs = [tb for tb in app.db.textbooks(active_only=True) if tb["status"] == "ready"]
        await c.message.edit_text("Qaysi darslik?", reply_markup=kb([[(tb_name(tb), f"reu:{tb['id']}")] for tb in tbs]))
    else:
        await state.set_state(Sett.value)
        await state.update_data(key=key)
        hint = {"block_size": "2 dan 8 gacha butun son", "daily_budget": "dollarda, masalan 3", "monthly_budget": "dollarda, masalan 30"}
        await c.message.edit_text(f"Yangi qiymatni yozing ({hint[key]}):")
    await c.answer()


@router.callback_query(F.data.startswith("setd:"))
async def set_diff(c: CallbackQuery, app: App):
    app.db.set_setting("default_difficulty", ("oson", "o‘rta", "qiyin", "aralash")[int(c.data[5:])])
    await c.message.edit_text(settings_text(app), reply_markup=SETT_MENU)
    await c.answer("Saqlandi")


@router.message(Sett.value, ~F.text.startswith("/"))
async def set_value(m: Message, state: FSMContext, app: App):
    d = await state.get_data()
    key = d["key"]
    try:
        v = float((m.text or "").replace(",", ".").replace("$", "").strip())
        if key == "block_size":
            v = int(v)
            assert 2 <= v <= 8
        else:
            assert 0 <= v <= 10000
    except Exception:
        await m.answer("Noto‘g‘ri qiymat. Qayta yozing yoki /bekor.")
        return
    app.db.set_setting(key, v)
    await state.clear()
    await m.answer("✅ Saqlandi.\n\n" + settings_text(app), reply_markup=SETT_MENU)


@router.callback_query(F.data.startswith("reu:"))
async def reuse_tb(c: CallbackQuery, app: App):
    tb_id = int(c.data[4:])
    await c.message.edit_text(
        "Qaysi mavzularda ishlatilgan faktdan <b>yangi matnli va boshqa turdagi</b> savol tuzishga ruxsat beriladi? "
        "(♻️ — yoqilgan). Aynan takror va ma’no takrori baribir taqiqlangan.", reply_markup=reuse_kb(app, tb_id))
    await c.answer()


def reuse_kb(app, tb_id):
    ts = app.db.topics(tb_id)
    return kb(chunks([(("♻️ " if t["reuse_allowed"] else "") + str(t["number"]), f"reut:{tb_id}:{t['id']}") for t in ts], 6)
              + [[("⬅️ Sozlamalar", "set_back")]])


@router.callback_query(F.data.startswith("reut:"))
async def reuse_toggle(c: CallbackQuery, app: App):
    _, tb_id, tid = c.data.split(":")
    app.db.x("UPDATE topics SET reuse_allowed=1-reuse_allowed WHERE id=?", (int(tid),))
    await c.message.edit_reply_markup(reply_markup=reuse_kb(app, int(tb_id)))
    await c.answer()


@router.callback_query(F.data == "set_back")
async def set_back(c: CallbackQuery, app: App):
    await c.message.edit_text(settings_text(app), reply_markup=SETT_MENU)
    await c.answer()


# ================================================================== zaxira
def make_backup(app: App, zip_it=False) -> Path:
    bdir = app.cfg.data_dir / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    dest = bdir / f"bot_{stamp}.db"
    app.db.backup_to(dest)
    files = sorted(bdir.glob("bot_*.db"))
    for old in files[:-14]:
        old.unlink(missing_ok=True)
    if zip_it:
        z = bdir / f"bot_{stamp}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(dest, dest.name)
        for old in sorted(bdir.glob("bot_*.zip"))[:-4]:
            old.unlink(missing_ok=True)
        return z
    return dest


@router.message(Command("eksport_baza"))
async def export_db(m: Message, app: App):
    z = await asyncio.to_thread(make_backup, app, True)
    if z.stat().st_size > 49 * 1024 * 1024:
        await m.answer(f"Baza nusxasi {z.stat().st_size / 1048576:.0f} MB — Telegram orqali yuborib bo‘lmaydi. "
                       f"Serverda: <code>data/backups/{z.name}</code>")
        return
    await m.answer_document(FSInputFile(z), caption="🗄 Baza nusxasi")


# ================================================================== /holat
@router.message(Command("holat"))
async def status_cmd(m: Message, app: App):
    import re as _re
    lines = ["🩺 <b>Bot holati</b>"]
    jobs = app.db.q("SELECT * FROM jobs ORDER BY id DESC LIMIT 5")
    names = {"generate": "test tuzish", "facts": "faktlarni ajratish"}
    st = {"running": "⏳ ishlayapti", "done": "✅ tugadi", "failed": "❌ to‘xtadi", "interrupted": "⏸ to‘xtatilgan",
          "cancelled": "🚫 bekor qilindi"}
    if app.gen_lock.locked():
        lines.append("Hozir test tuzilyapti.")
    lines.append("\n<b>Oxirgi ishlar:</b>")
    for j in jobs:
        p = json.loads(j["params_json"] or "{}")
        what = p.get("title") or (tb_name(app.db.textbook(p["tb_id"])) if p.get("tb_id") and app.db.textbook(p["tb_id"]) else "")
        t = (j["created_at"] or "")[11:16]
        lines.append(f"• {t} UTC — {names.get(j['kind'], j['kind'])}: {e(what)[:50]} — {st.get(j['state'], j['state'])}")
    sd, sm = app.llm.spent()
    lines.append(f"\nBugungi sarf: ${sd:.2f}")
    logf = app.cfg.data_dir / "bot.log"
    errs = []
    try:
        for ln in logf.read_text(encoding="utf-8", errors="ignore").splitlines()[-400:]:
            if " WARNING " in ln or " ERROR " in ln:
                mm = _re.match(r"\S+ (\d\d:\d\d):\d\d\S* (WARNING|ERROR) (\S+): (.*)", ln)
                if mm:
                    errs.append(f"{mm.group(1)} {mm.group(4)[:110]}")
    except Exception:
        pass
    if errs:
        lines.append("\n<b>Oxirgi ogohlantirishlar (UTC):</b>")
        lines += [f"• {e(x)}" for x in errs[-6:]]
    else:
        lines.append("\nOgohlantirish yo‘q.")
    await m.answer("\n".join(lines)[:4000])
