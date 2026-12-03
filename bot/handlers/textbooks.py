"""Darslik yuklash, mavzularni tasdiqlash, faktlar bazasi, /darsliklar, /mavzular."""
import asyncio
import datetime as dt
import logging
import re
import shutil
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.app import App
from bot.ui import kb, chunks, e, tb_name, MENU_ALIASES
from core.ingest import service
from llm.base import BudgetExceeded, LLMUnavailable

router = Router(name="textbooks")
log = logging.getLogger("textbooks")
SUBJECTS = ["O‘zbekiston tarixi", "Jahon tarixi"]
TG_LIMIT = 20 * 1024 * 1024


class Up(StatesGroup):
    grade = State()
    subject = State()
    year = State()
    year_text = State()


class TopicEdit(StatesGroup):
    waiting = State()


# ------------------------------------------------------------------ yuklash
@router.message(Command("yuklash"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "yuklash"]))
async def upload_cmd(m: Message, state: FSMContext, app: App):
    await state.clear()
    files = sorted(app.inbox.glob("*.pdf"))
    rows = [[("📂 Serverdagi fayllar (inbox)", "inbox")]] if files else []
    await m.answer("Darslik PDF faylini shu yerga yuboring (Telegram orqali <b>20 MB gacha</b>).\n\n"
                   "Fayl kattaroq bo‘lsa:\n1) faylni Google Drive ga yuklang, «Havolaga ega hamma ko‘ra oladi» qilib, "
                   "<b>havolani shu yerga yuboring</b> — bot o‘zi yuklab oladi;\n2) yoki faylni serverdagi "
                   "<code>data/inbox/</code> papkasiga qo‘yib, /yuklash ni qayta bosing.",
                   reply_markup=kb(rows) if rows else None)


@router.callback_query(F.data == "inbox")
async def inbox_list(c: CallbackQuery, app: App):
    files = sorted(app.inbox.glob("*.pdf"))[:20]
    if not files:
        await c.answer("Inbox bo‘sh", show_alert=True)
        return
    await c.message.edit_text("Qaysi fayl?", reply_markup=kb([[(f.name[:50], f"inb:{i}")] for i, f in enumerate(files)]))
    await c.answer()


@router.callback_query(F.data.startswith("inb:"))
async def inbox_pick(c: CallbackQuery, state: FSMContext, app: App):
    files = sorted(app.inbox.glob("*.pdf"))[:20]
    i = int(c.data[4:])
    if i >= len(files):
        await c.answer("Fayl topilmadi", show_alert=True)
        return
    dest = app.cfg.data_dir / "uploads" / files[i].name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(files[i]), dest)
    await state.update_data(pdf=str(dest))
    await ask_grade(c.message, state, edit=True)
    await c.answer()


@router.message(F.document)
async def got_document(m: Message, state: FSMContext, app: App, bot: Bot):
    cur = await state.get_state()
    if cur and cur.startswith("Tpl"):
        return  # andoza namunasi — admin.py da ushlanadi
    d = m.document
    name = (d.file_name or "darslik.pdf")
    if not name.lower().endswith(".pdf"):
        await m.answer("Faqat PDF fayl qabul qilinadi.")
        return
    if (d.file_size or 0) > TG_LIMIT:
        await m.answer(f"Fayl hajmi {d.file_size / 1048576:.1f} MB. Telegram botlarga 20 MB dan katta faylni "
                       "yuklab olishga ruxsat bermaydi.\n\nOson yo‘li: faylni Google Drive ga yuklang, ulashish "
                       "sozlamasida «Havolaga ega hamma» ni tanlang va <b>havolani shu yerga yuboring</b> — bot "
                       "o‘zi yuklab oladi.\nYoki: faylni serverdagi <code>data/inbox/</code> papkasiga qo‘ying, so‘ng "
                       "/yuklash → «Serverdagi fayllar».")
        return
    dest = app.cfg.data_dir / "uploads" / f"{d.file_unique_id}.pdf"
    dest.parent.mkdir(parents=True, exist_ok=True)
    await bot.download(d, destination=dest)
    await state.clear()
    await state.update_data(pdf=str(dest))
    await ask_grade(m, state)


LINK = re.compile(r"https?://\S+", re.I)


def _direct_url(url: str) -> str:
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:.*&)?id=)([\w-]{20,})", url)
    if m:
        return f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download&confirm=t"
    return url


@router.message(StateFilter(None), F.text.regexp(r"^\s*https?://"))
async def got_link(m: Message, state: FSMContext, app: App):
    """Katta PDF uchun: Google Drive yoki to‘g‘ridan-to‘g‘ri havola (server o‘zi yuklab oladi)."""
    import aiohttp
    url = _direct_url(LINK.search(m.text).group(0))
    msg = await m.answer("⏳ Havoladan yuklab olinmoqda…")
    dest = app.cfg.data_dir / "uploads" / f"link_{abs(hash(url)) % 10**10}.pdf"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900)) as s:
            async with s.get(url, allow_redirects=True) as r:
                if r.status != 200:
                    raise ValueError(f"server javobi {r.status}")
                size = 0
                with open(dest, "wb") as f:
                    async for chunk in r.content.iter_chunked(1 << 16):
                        size += len(chunk)
                        if size > 300 * 1024 * 1024:
                            raise ValueError("fayl 300 MB dan katta")
                        f.write(chunk)
        with open(dest, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise ValueError("havola PDF faylga olib bormadi (Google Drive da «Havolaga ega hamma» ruxsatini yoqing)")
    except Exception as ex:
        dest.unlink(missing_ok=True)
        await msg.edit_text(f"⚠️ Yuklab bo‘lmadi: {e(ex)}")
        return
    await state.clear()
    await state.update_data(pdf=str(dest))
    await ask_grade(msg, state, edit=True)


async def ask_grade(m: Message, state: FSMContext, edit=False):
    await state.set_state(Up.grade)
    markup = kb([[(f"{g}-sinf", f"up_g:{g}") for g in range(6, 9)], [(f"{g}-sinf", f"up_g:{g}") for g in range(9, 12)],
                 [("❌ Bekor qilish", "cancel")]])
    if edit:
        await m.edit_text("Qaysi sinf darsligi?", reply_markup=markup)
    else:
        await m.answer("Qaysi sinf darsligi?", reply_markup=markup)


@router.callback_query(Up.grade, F.data.startswith("up_g:"))
async def up_grade(c: CallbackQuery, state: FSMContext):
    await state.update_data(grade=int(c.data[5:]))
    await state.set_state(Up.subject)
    await c.message.edit_text("Fan?", reply_markup=kb([[(s, f"up_s:{i}")] for i, s in enumerate(SUBJECTS)]
                                                      + [[("⬅️ Orqaga", "up_back_g"), ("❌ Bekor qilish", "cancel")]]))
    await c.answer()


@router.callback_query(F.data == "up_back_g")
async def up_back_g(c: CallbackQuery, state: FSMContext):
    await ask_grade(c.message, state, edit=True)
    await c.answer()


@router.callback_query(Up.subject, F.data.startswith("up_s:"))
async def up_subject(c: CallbackQuery, state: FSMContext):
    await state.update_data(subject=SUBJECTS[int(c.data[5:])])
    await state.set_state(Up.year)
    y = dt.date.today().year
    await c.message.edit_text("Nashr yili?", reply_markup=kb(
        [[(str(x), f"up_y:{x}") for x in range(y - 5, y - 2)], [(str(x), f"up_y:{x}") for x in range(y - 2, y + 1)],
         [("Boshqa yil", "up_y:other")], [("⬅️ Orqaga", "up_back_g"), ("❌ Bekor qilish", "cancel")]]))
    await c.answer()


@router.callback_query(Up.year, F.data.startswith("up_y:"))
async def up_year(c: CallbackQuery, state: FSMContext, app: App, bot: Bot):
    if c.data == "up_y:other":
        await state.set_state(Up.year_text)
        await c.message.edit_text("Nashr yilini yozing (masalan, 2019):")
        await c.answer()
        return
    await c.answer()
    await process_upload(c.message, state, app, bot, int(c.data[5:]))


@router.message(Up.year_text, ~F.text.startswith("/"))
async def up_year_text(m: Message, state: FSMContext, app: App, bot: Bot):
    if not re.fullmatch(r"(19|20)\d\d", (m.text or "").strip()):
        await m.answer("Yilni to‘rt raqam bilan yozing, masalan 2021.")
        return
    await process_upload(m, state, app, bot, int(m.text.strip()))


async def process_upload(m: Message, state: FSMContext, app: App, bot: Bot, year: int):
    data = await state.get_data()
    await state.clear()
    pdf = Path(data["pdf"])
    msg = await bot.send_message(m.chat.id, "⏳ PDF o‘qilyapti (sahifalar matni, kerak bo‘lsa OCR)… Bu bir necha daqiqa olishi mumkin.")
    try:
        tb_id = await service.import_pdf(app.db, app.llm, pdf, data["grade"], data["subject"], year)
    except service.AlreadyUploaded as ex:
        await msg.edit_text("Bu PDF avval yuklangan. /darsliklar dan topasiz.")
        return
    except (BudgetExceeded, LLMUnavailable) as ex:
        await msg.edit_text(f"⚠️ {e(ex)}")
        return
    except Exception as ex:
        log.exception("yuklash xato")
        await msg.edit_text(f"⚠️ PDF ni o‘qib bo‘lmadi: {e(ex)}")
        return
    await show_topics(msg, app, tb_id, edit=True)


# ------------------------------------------------------------------ mavzular ro‘yxati va tasdiqlash
def topics_text(app: App, tb_id: int) -> str:
    tb = app.db.textbook(tb_id)
    ts = app.db.topics(tb_id)
    off = tb["page_offset"] or 0
    head = f"<b>{e(tb_name(tb))}</b> — {len(ts)} ta mavzu"
    if tb["ocr_pages"]:
        head += f" · OCR: {tb['ocr_pages']} sahifa"
    lines = [head, ""]
    for t in ts:
        nf = app.db.val("SELECT COUNT(*) FROM facts WHERE topic_id=? AND status='active'", (t["id"],), 0)
        fx = f" · {nf} fakt" if tb["status"] != "pending" else ""
        lines.append(f"{t['number']}. {e(t['title'])} — <i>b. {t['page_start'] + off}–{t['page_end'] + off}</i>{fx}")
    if not ts:
        lines.append("Mavzular topilmadi. «✏️ Tahrirlash» orqali qo‘lda kiriting.")
    if tb["status"] == "pending":
        lines += ["", "Tekshiring: nomlar va sahifalar to‘g‘rimi? <b>Tasdiqlash</b>dan keyin faktlar ajratiladi. "
                      "Tasdiqlanmaguncha bu darslikdan test tuzilmaydi."]
    txt = "\n".join(lines)
    return txt if len(txt) < 4000 else txt[:3990] + "…"


async def show_topics(msg: Message, app: App, tb_id: int, edit=False):
    tb = app.db.textbook(tb_id)
    rows = []
    if tb["status"] == "confirmed":
        rows.append([("▶️ Faktlarni ajratish", f"facts_ask:{tb_id}")])
    if tb["status"] == "pending":
        rows = [[("✅ Tasdiqlash", f"tconf:{tb_id}")], [("✏️ Tahrirlash", f"tedit:{tb_id}")],
                [("🔄 Mavzularni qayta aniqlash", f"tredo:{tb_id}")],
                [("🗑 Bu darslikni o‘chirish", f"tdel:{tb_id}")]]
    else:
        rows += [[("✏️ Mavzu nomini tuzatish", f"tedit:{tb_id}")]]
    fn = msg.edit_text if edit else msg.answer
    await fn(topics_text(app, tb_id), reply_markup=kb(rows))


EDIT_HELP = ("Har bir o‘zgarishni alohida qatorda yozing:\n"
             "<code>5 nom: Yangi mavzu nomi</code> — nomini tuzatish\n"
             "<code>5 sahifa: 34</code> — boshlanish sahifasini (PDF bo‘yicha) tuzatish\n"
             "<code>qo‘sh 26 150 Mavzu nomi</code> — 26-mavzu 150-sahifadan\n"
             "<code>o‘chir 5</code> — mavzuni olib tashlash\n\nTugatgach /bekor yoki «Tayyor» deb yozing.")


@router.callback_query(F.data.startswith("tedit:"))
async def topic_edit(c: CallbackQuery, state: FSMContext, app: App):
    tb_id = int(c.data[6:])
    tb = app.db.textbook(tb_id)
    if not tb:
        await c.answer("Darslik topilmadi", show_alert=True)
        return
    await state.set_state(TopicEdit.waiting)
    await state.update_data(tb_id=tb_id)
    extra = "" if tb["status"] == "pending" else "\n\n<i>Darslik tasdiqlangan — faqat nomlarni o‘zgartirish mumkin.</i>"
    await c.message.answer(EDIT_HELP + extra)
    await c.answer()


@router.message(TopicEdit.waiting, F.text, ~F.text.startswith("/"))
async def topic_edit_text(m: Message, state: FSMContext, app: App):
    data = await state.get_data()
    tb_id = data["tb_id"]
    tb = app.db.textbook(tb_id)
    if m.text.strip().lower() in ("tayyor", "bo‘ldi", "bo'ldi"):
        await state.clear()
        await show_topics(m, app, tb_id)
        return
    pending = tb["status"] == "pending"
    errs, done = [], 0
    for line in m.text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            if mt := re.match(r"^(\d+)\s*nom\s*:\s*(.+)$", line, re.I):
                n, title = int(mt.group(1)), mt.group(2).strip()
                if pending:
                    service.edit_topic(app.db, tb_id, n, title=title)
                else:
                    app.db.x("UPDATE topics SET title=? WHERE textbook_id=? AND number=? AND status='active'",
                             (title[:120], tb_id, n))
                done += 1
            elif pending and (mt := re.match(r"^(\d+)\s*sahifa\s*:\s*(\d+)$", line, re.I)):
                service.edit_topic(app.db, tb_id, int(mt.group(1)), page_start=int(mt.group(2)))
                done += 1
            elif pending and (mt := re.match(r"^qo[‘'’`]?sh\s+(\d+)\s+(\d+)\s+(.+)$", line, re.I)):
                service.edit_topic(app.db, tb_id, int(mt.group(1)), title=mt.group(3), page_start=int(mt.group(2)))
                done += 1
            elif pending and (mt := re.match(r"^o[‘'’`]?chir\s+(\d+)$", line, re.I)):
                service.delete_topic(app.db, tb_id, int(mt.group(1)))
                done += 1
            else:
                errs.append(line)
        except Exception as ex:
            errs.append(f"{line} ({ex})")
    if errs:
        await m.answer("Tushunilmadi:\n" + "\n".join(e(x) for x in errs[:10]) + "\n\n" + EDIT_HELP)
    if done:
        await show_topics(m, app, tb_id)


@router.callback_query(F.data.startswith("tredo:"))
async def tb_redetect(c: CallbackQuery, app: App):
    tb_id = int(c.data[6:])
    tb = app.db.textbook(tb_id)
    if not tb or tb["status"] != "pending":
        await c.answer("Faqat tasdiqlanmagan darslik uchun", show_alert=True)
        return
    await c.answer()
    await c.message.edit_text("⏳ Mavzular qaytadan aniqlanmoqda…")
    try:
        await service.redetect(app.db, app.llm, tb_id)
    except (BudgetExceeded, LLMUnavailable) as ex:
        await c.message.edit_text(f"⚠️ {e(ex)}")
        return
    await show_topics(c.message, app, tb_id, edit=True)


@router.callback_query(F.data.startswith("tdel:"))
async def tb_delete(c: CallbackQuery, app: App):
    tb_id = int(c.data[5:])
    tb = app.db.textbook(tb_id)
    if tb and tb["status"] == "pending":
        app.db.x("DELETE FROM textbooks WHERE id=?", (tb_id,))
        await c.message.edit_text("Darslik o‘chirildi.")
    else:
        await c.answer("Tasdiqlangan darslikni o‘chirib bo‘lmaydi (savollar tarixi saqlanishi kerak).", show_alert=True)
        return
    await c.answer()


@router.callback_query(F.data.startswith("tconf:"))
async def tb_confirm(c: CallbackQuery, app: App, bot: Bot):
    tb_id = int(c.data[6:])
    tb = app.db.textbook(tb_id)
    if not tb:
        await c.answer("Darslik topilmadi", show_alert=True)
        return
    if not app.db.topics(tb_id):
        await c.answer("Avval mavzularni kiriting", show_alert=True)
        return
    if tb["status"] != "pending":
        await c.answer("Allaqachon tasdiqlangan")
        return
    res = service.confirm(app.db, tb_id)
    await c.message.edit_reply_markup(reply_markup=None)
    if res:
        await c.message.answer(
            "📘 Bu darslikning yangi nashri. Eski nashr bilan solishtirildi:\n"
            f"• o‘zgarmagan mavzular: {len(res['unchanged'])} (faktlar va savollar saqlandi)\n"
            f"• o‘zgargan: {len(res['changed'])} (faktlar qayta ajratiladi)\n"
            f"• yangi: {len(res['new'])}\n• olib tashlangan: {len(res['removed'])} (arxivlandi)\n"
            f"• qayta ko‘rish kerak bo‘lgan savollar: {res['needs_review']} — /tekshirish")
    await c.answer("Tasdiqlandi")
    await ask_facts(c.message, app, tb_id)


async def ask_facts(msg: Message, app: App, tb_id: int):
    """Faktlarni ajratishdan oldin narxni aytib, ruxsat so‘rash."""
    tb = app.db.textbook(tb_id)
    tin, tout = service.facts_cost_tokens(app.db, tb_id)
    if tin == 0:
        return
    est = app.llm.estimate(tin, tout, app.cfg.facts_model)
    sd, _ = app.llm.spent()
    bd, _ = app.llm.budgets()
    note = ""
    if sd + est > bd:
        note = (f"\n\n⚠️ Bugungi limitdan qolgani ${max(0, bd - sd):.2f}. Limit tugasa ish to‘xtaydi va ertaga "
                "«Davom ettirish» bilan qolgan joyidan davom etadi (yoki /sozlamalar da limitni oshiring).")
    await msg.answer(f"📘 {e(tb_name(tb))}: mavzular tasdiqlandi.\n\nEndi har bir mavzudan faktlar ajratiladi "
                     f"(bir martalik ish). Taxminiy narx: <b>${est:.2f}</b>. Boshlaymi?{note}",
                     reply_markup=kb([[(f"▶️ Boshlash (~${est:.2f})", f"facts_go:{tb_id}")],
                                      [("⏸ Keyinroq", "facts_later")]]))


@router.callback_query(F.data == "facts_later")
async def facts_later(c: CallbackQuery):
    await c.message.edit_text("Yaxshi. Keyin /darsliklar → shu darslik → «▶️ Faktlarni ajratish» orqali boshlaysiz.")
    await c.answer()


async def build_facts_job(app: App, bot: Bot, chat_id: int, tb_id: int, job_id: int | None = None):
    running = app.__dict__.setdefault("facts_running", set())
    running.add(tb_id)
    try:
        await _build_facts_job(app, bot, chat_id, tb_id, job_id)
    finally:
        running.discard(tb_id)


async def _build_facts_job(app: App, bot: Bot, chat_id: int, tb_id: int, job_id: int | None = None):
    tb = app.db.textbook(tb_id)
    tin, tout = service.facts_cost_tokens(app.db, tb_id)
    est = app.llm.estimate(tin, tout, app.cfg.facts_model)
    job_id = job_id or app.job_start("facts", chat_id, {"tb_id": tb_id})
    msg = await bot.send_message(chat_id, f"⏳ {e(tb_name(tb))}: faktlar bazasi tuzilmoqda. Taxminiy narx: ${est:.2f}.")

    async def prog(t, k, n):
        try:
            await msg.edit_text(f"⏳ {e(tb_name(tb))}: faktlar ajratilmoqda — {k}/{n} mavzu tayyor\n"
                                f"Oxirgisi: {t['number']}. {e(t['title'])}")
        except Exception:
            pass
    try:
        rep = await service.build_facts(app.db, app.llm, tb_id, progress=prog)
    except (BudgetExceeded, LLMUnavailable) as ex:
        app.job_end(job_id, "failed")
        await bot.send_message(chat_id, f"⚠️ Faktlarni ajratish to‘xtadi: {e(ex)}\nTayyor bo‘lgan mavzular saqlandi. "
                                        "Davom ettirish:", reply_markup=kb([[("▶️ Davom ettirish", f"facts_go:{tb_id}")]]))
        return
    except Exception:
        log.exception("faktlar")
        app.job_end(job_id, "failed")
        await bot.send_message(chat_id, "⚠️ Faktlarni ajratishda kutilmagan xato. Tayyor qismlar saqlandi.",
                               reply_markup=kb([[("▶️ Davom ettirish", f"facts_go:{tb_id}")]]))
        return
    app.job_end(job_id)
    await msg.edit_text(f"✅ {e(tb_name(tb))}: {rep['topics']} mavzu, {rep['facts']:,} fakt. ".replace(",", " ")
                        + f"OCR ishlatilgan sahifalar: {rep['ocr_pages']}.\n"
                        f"Darslikda topilmagan (rad etilgan) faktlar: {rep['rejected']}.\n\nEndi /test yoki /blok.")


@router.callback_query(F.data.startswith("facts_ask:"))
async def facts_ask(c: CallbackQuery, app: App):
    await c.answer()
    await ask_facts(c.message, app, int(c.data[10:]))


@router.callback_query(F.data.startswith("facts_go:"))
async def facts_go(c: CallbackQuery, app: App, bot: Bot):
    tb_id = int(c.data[9:])
    running = app.__dict__.setdefault("facts_running", set())
    if tb_id in running:
        await c.answer("Bu darslik faktlari allaqachon ajratilmoqda", show_alert=True)
        return
    await c.answer()
    await c.message.edit_reply_markup(reply_markup=None)
    app.spawn(build_facts_job(app, bot, c.message.chat.id, int(c.data[9:])))


# ------------------------------------------------------------------ ro‘yxatlar
@router.message(Command("darsliklar"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "darsliklar"]))
async def list_textbooks(m: Message, app: App):
    tbs = app.db.textbooks()
    if not tbs:
        await m.answer("Hali darslik yo‘q. /yuklash")
        return
    st = {"pending": "⏳ mavzular tasdiqlanmagan", "confirmed": "⚙️ faktlar ajratilmagan yoki ajratilmoqda", "ready": "✅ tayyor"}
    lines = []
    for tb in tbs:
        nt = len(app.db.topics(tb["id"]))
        act = "" if tb["is_active"] or tb["status"] == "pending" else " · eski nashr"
        lines.append(f"• <b>{e(tb_name(tb))}</b>, {tb['version']}-nashr — {nt} mavzu — {st.get(tb['status'], tb['status'])}{act}")
    rows = [[(f"📋 {tb['grade']}-sinf {tb['subject'][:12]} ({tb['edition_year']})", f"tshow:{tb['id']}")]
            for tb in tbs if tb["is_active"] or tb["status"] == "pending"]
    await m.answer("\n".join(lines), reply_markup=kb(rows))


@router.message(Command("mavzular"))
async def topics_cmd(m: Message, app: App):
    tbs = [tb for tb in app.db.textbooks() if tb["is_active"] or tb["status"] == "pending"]
    if not tbs:
        await m.answer("Hali darslik yo‘q. /yuklash")
        return
    await m.answer("Qaysi darslik?", reply_markup=kb([[(tb_name(tb), f"tshow:{tb['id']}")] for tb in tbs]))


@router.callback_query(F.data.startswith("tshow:"))
async def tshow(c: CallbackQuery, app: App):
    await show_topics(c.message, app, int(c.data[6:]))
    await c.answer()
