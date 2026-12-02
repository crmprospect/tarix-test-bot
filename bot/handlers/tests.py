"""/test ustasi, erkin matnli so‘rov, /blok, tuzish jarayoni, qoralamani ko‘rib chiqish, /variant, /tarix."""
import asyncio
import json
import logging
import random
import time

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from bot.app import App
from bot.ui import kb, chunks, e, tb_name, question_html, progress_text, MENU_ALIASES
from core.generate import templates, engine, variants, edit as qedit
from core.generate.prompts import PARSE_SYSTEM
from core.ingest.topics import make_blocks
from core.export import service as export
from llm.base import BudgetExceeded, LLMUnavailable

router = Router(name="tests")
log = logging.getLogger("tests")

DIFF = {"oson": "oson", "orta": "o‘rta", "qiyin": "qiyin", "aralash": "aralash"}
PRESETS = [
    ("Asosan bir javobli (70/10/10/10)", {"single": 70, "matching": 10, "chronology": 10, "short_answer": 10}),
    ("Aralash (Milliy uslubida)", {"single": 40, "identify": 10, "multi_statement": 10, "matching": 10,
                                   "chronology": 10, "short_answer": 20}),
    ("Faqat yopiq (A–D)", {"single": 60, "identify": 10, "multi_statement": 10, "matching": 10, "chronology": 10}),
    ("Faqat ochiq (qisqa javob)", {"short_answer": 100}),
]


class W(StatesGroup):
    wizard = State()
    count_text = State()
    mix_text = State()


class Rv(StatesGroup):
    editing = State()


# ================================================================== yordamchi
def ready_textbooks(app: App):
    return [tb for tb in app.db.textbooks(active_only=True) if tb["status"] == "ready"]


def topic_label(app: App, tb_id: int, numbers: list[int]) -> str:
    if not numbers:
        return ""
    ns = sorted(numbers)
    if ns == list(range(ns[0], ns[-1] + 1)) and len(ns) > 1:
        return f"{ns[0]}–{ns[-1]}-mavzular"
    return ", ".join(map(str, ns)) + ("-mavzu" if len(ns) == 1 else "-mavzular")


def build_params(app: App, tb_id: int, numbers: list[int], mode: str, count: int, mix: dict, diff: str) -> dict:
    tb = app.db.textbook(tb_id)
    topics = [t for t in app.db.topics(tb_id) if t["number"] in numbers]
    titles = "; ".join(f"{t['number']}. {t['title']}" for t in topics)
    return {"textbook_id": tb_id, "topic_ids": [t["id"] for t in topics], "topic_numbers": sorted(numbers),
            "mode": mode, "count": count, "mix": mix, "difficulty": diff,
            "title": f"{tb['grade']}-sinf {tb['subject']} · {topic_label(app, tb_id, numbers)}",
            "subtitle": titles[:400]}


def spec_for(app: App, p: dict) -> dict | None:
    if p["mode"] == "milliy":
        return templates.milliy_template(app.db)
    return templates.custom_spec(p["count"], p["mix"], p["difficulty"])


def summary(app: App, p: dict) -> str:
    spec = spec_for(app, p)
    n = templates.slot_count(spec) if spec else p["count"]
    tin, tout = engine.estimate_calls(len([s for sec in spec["sections"] for s in sec["slots"]]) if spec else n)
    est = app.llm.estimate(tin, tout)
    mix = "Milliy sertifikat andozasi" if p["mode"] == "milliy" else \
        ", ".join(f"{templates.TYPES[k][0].lower()} {v}%" for k, v in p["mix"].items())
    return (f"<b>{e(p['title'])}</b>\nSavollar: {n} ta\nTurlar: {e(mix)}\nQiyinlik: {e(p['difficulty'])}\n"
            f"Taxminiy narx: ${est:.2f}")


# ================================================================== /test ustasi
@router.message(Command("test"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "test"]))
async def wizard_start(m: Message, state: FSMContext, app: App):
    await state.clear()
    tbs = ready_textbooks(app)
    if not tbs:
        await m.answer("Tayyor darslik yo‘q. Avval /yuklash, mavzularni tasdiqlang va faktlar bazasi tayyor bo‘lishini kuting.")
        return
    await state.set_state(W.wizard)
    await state.update_data(step="grade", topics=[])
    msg = await m.answer("…")
    await render(msg, state, app)


async def render(msg: Message, state: FSMContext, app: App):
    d = await state.get_data()
    step = d.get("step")
    nav = [("⬅️ Orqaga", "w_back"), ("❌ Bekor qilish", "cancel")]
    tbs = ready_textbooks(app)
    if step == "grade":
        grades = sorted({tb["grade"] for tb in tbs})
        await msg.edit_text("1/7. Sinfni tanlang:", reply_markup=kb(chunks([(f"{g}-sinf", f"w_g:{g}") for g in grades], 3)
                                                                   + [[("❌ Bekor qilish", "cancel")]]))
    elif step == "subject":
        opts = [(tb["subject"], f"w_s:{tb['id']}") for tb in tbs if tb["grade"] == d["grade"]]
        await msg.edit_text("2/7. Fanni tanlang:", reply_markup=kb([[o] for o in opts] + [nav]))
    elif step == "topics":
        tb_id = d["tb_id"]
        ts = app.db.topics(tb_id)
        sel = set(d.get("topics", []))
        size = int(app.setting("block_size", app.cfg.block_size))
        blocks = make_blocks([t["number"] for t in ts], size)
        rows = chunks([(("✅ " if t["number"] in sel else "") + str(t["number"]), f"w_t:{t['number']}") for t in ts], 6)
        rows += chunks([(f"{b[0]}–{b[-1]}", f"w_b:{i}") for i, b in enumerate(blocks)], 4)
        rows += [[("Hammasi", "w_all"), ("Tozalash", "w_clr")], [("➡️ Davom etish", "w_next")], nav]
        txt = (f"3/7. <b>{e(tb_name(app.db.textbook(tb_id)))}</b> — mavzularni belgilang (bir nechtasini tanlash mumkin).\n"
               f"Tanlangan: {e(topic_label(app, tb_id, sorted(sel))) or '—'}")
        await msg.edit_text(txt, reply_markup=kb(rows))
    elif step == "count":
        has_tpl = templates.milliy_template(app.db) is not None
        rows = [[(str(n), f"w_n:{n}") for n in (10, 20, 30, 40)], [("Boshqa son", "w_n:other")]]
        rows.insert(0, [("🎓 Milliy sertifikat (45 ta, andoza bo‘yicha)" if has_tpl else
                         "🎓 Milliy sertifikat — /andoza tasdiqlanmagan", "w_n:milliy" if has_tpl else "noop")])
        await msg.edit_text("4/7. Nechta savol?", reply_markup=kb(rows + [nav]))
    elif step == "mix":
        rows = [[(name, f"w_m:{i}")] for i, (name, _) in enumerate(PRESETS)] + [[("✍️ Qo‘lda yozish", "w_m:text")], nav]
        await msg.edit_text("5/7. Savol turlari aralashmasi:", reply_markup=kb(rows))
    elif step == "diff":
        rows = [[("Oson", "w_d:oson"), ("O‘rta", "w_d:orta"), ("Qiyin", "w_d:qiyin")], [("Aralash", "w_d:aralash")], nav]
        await msg.edit_text("6/7. Qiyinlik darajasi:", reply_markup=kb(rows))
    elif step == "confirm":
        p = build_params(app, d["tb_id"], d["topics"], d["mode"], d.get("count", 45), d.get("mix", {}), d["diff"])
        await msg.edit_text("7/7. Tekshiring:\n\n" + summary(app, p),
                            reply_markup=kb([[("🚀 Tuzish", "w_go")], nav]))


BACK = {"subject": "grade", "topics": "subject", "count": "topics", "mix": "count", "diff": "mix", "confirm": "diff"}


@router.callback_query(W.wizard, F.data == "w_back")
async def w_back(c: CallbackQuery, state: FSMContext, app: App):
    d = await state.get_data()
    step = BACK.get(d.get("step"), "grade")
    if step == "mix" and d.get("mode") == "milliy":
        step = "count"
    if step == "diff" and d.get("mode") == "milliy":
        step = "count"
    await state.update_data(step=step)
    await render(c.message, state, app)
    await c.answer()


@router.callback_query(W.wizard, F.data.startswith("w_g:"))
async def w_grade(c: CallbackQuery, state: FSMContext, app: App):
    await state.update_data(grade=int(c.data[4:]), step="subject")
    await render(c.message, state, app)
    await c.answer()


@router.callback_query(W.wizard, F.data.startswith("w_s:"))
async def w_subject(c: CallbackQuery, state: FSMContext, app: App):
    await state.update_data(tb_id=int(c.data[4:]), step="topics", topics=[])
    await render(c.message, state, app)
    await c.answer()


@router.callback_query(W.wizard, F.data.startswith(("w_t:", "w_b:")) | F.data.in_({"w_all", "w_clr", "w_next"}))
async def w_topics(c: CallbackQuery, state: FSMContext, app: App):
    d = await state.get_data()
    sel = set(d.get("topics", []))
    nums = [t["number"] for t in app.db.topics(d["tb_id"])]
    if c.data.startswith("w_t:"):
        sel ^= {int(c.data[4:])}
    elif c.data.startswith("w_b:"):
        size = int(app.setting("block_size", app.cfg.block_size))
        sel = set(make_blocks(nums, size)[int(c.data[4:])])
    elif c.data == "w_all":
        sel = set(nums)
    elif c.data == "w_clr":
        sel = set()
    elif c.data == "w_next":
        if not sel:
            await c.answer("Kamida bitta mavzu tanlang", show_alert=True)
            return
        await state.update_data(step="count")
        await render(c.message, state, app)
        await c.answer()
        return
    await state.update_data(topics=sorted(sel))
    await render(c.message, state, app)
    await c.answer()


@router.callback_query(W.wizard, F.data.startswith("w_n:"))
async def w_count(c: CallbackQuery, state: FSMContext, app: App):
    v = c.data[4:]
    if v == "milliy":
        await state.update_data(mode="milliy", count=45, mix={}, step="diff")
    elif v == "other":
        await state.update_data(wizard_msg=c.message.message_id)
        await state.set_state(W.count_text)
        await c.message.edit_text("Savollar sonini yozing (5 dan 60 gacha):")
        await c.answer()
        return
    else:
        await state.update_data(mode="custom", count=int(v), step="mix")
    await render(c.message, state, app)
    await c.answer()


@router.message(W.count_text, ~F.text.startswith("/"))
async def w_count_text(m: Message, state: FSMContext, app: App, bot: Bot):
    try:
        n = int((m.text or "").strip())
        assert 5 <= n <= 60
    except Exception:
        await m.answer("5 dan 60 gacha son yozing.")
        return
    await state.set_state(W.wizard)
    await state.update_data(mode="custom", count=n, step="mix")
    msg = await m.answer("…")
    await render(msg, state, app)


@router.callback_query(W.wizard, F.data.startswith("w_m:"))
async def w_mix(c: CallbackQuery, state: FSMContext, app: App):
    v = c.data[4:]
    if v == "text":
        await state.set_state(W.mix_text)
        names = "\n".join(f"<code>{k}</code> — {n}" for k, (n, _, _) in templates.TYPES.items() if k != "list_block")
        await c.message.edit_text("Turlar va foizlarni yozing, masalan:\n<code>single 70, matching 10, chronology 10, "
                                  f"short_answer 10</code>\n\nTurlar:\n{names}")
        await c.answer()
        return
    await state.update_data(mix=PRESETS[int(v)][1], step="diff")
    await render(c.message, state, app)
    await c.answer()


@router.message(W.mix_text, ~F.text.startswith("/"))
async def w_mix_text(m: Message, state: FSMContext, app: App):
    import re
    mix = {}
    for k, v in re.findall(r"([a-z_]+)\s*[:=]?\s*(\d+)", (m.text or "").lower()):
        if k in templates.TYPES and k != "list_block":
            mix[k] = int(v)
    if not mix:
        await m.answer("Tushunilmadi. Masalan: <code>single 70, matching 10, chronology 10, short_answer 10</code>")
        return
    await state.set_state(W.wizard)
    await state.update_data(mix=mix, step="diff")
    msg = await m.answer("…")
    await render(msg, state, app)


@router.callback_query(W.wizard, F.data.startswith("w_d:"))
async def w_diff(c: CallbackQuery, state: FSMContext, app: App):
    await state.update_data(diff=DIFF[c.data[4:]], step="confirm")
    await render(c.message, state, app)
    await c.answer()


@router.callback_query(W.wizard, F.data == "w_go")
async def w_go(c: CallbackQuery, state: FSMContext, app: App, bot: Bot):
    d = await state.get_data()
    await state.clear()
    p = build_params(app, d["tb_id"], d["topics"], d["mode"], d.get("count", 45), d.get("mix", {}), d["diff"])
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Boshlandi")
    app.spawn(run_generation(app, bot, c.message.chat.id, p))


# ================================================================== erkin matn
PARAMS_SCHEMA = {
    "type": "object",
    "properties": {
        "grade": {"type": ["integer", "null"]},
        "subject": {"type": ["string", "null"], "description": "«O‘zbekiston tarixi» yoki «Jahon tarixi»"},
        "topics_from": {"type": ["integer", "null"]}, "topics_to": {"type": ["integer", "null"]},
        "topics_list": {"type": "array", "items": {"type": "integer"}},
        "topics_all": {"type": "boolean"},
        "milliy": {"type": "boolean", "description": "Milliy sertifikat shaklidagi 45 talik test so‘ralganmi"},
        "count": {"type": ["integer", "null"]},
        "mix_counts": {"type": "object", "description": "savol turi kodi -> soni (single, matching, chronology, "
                                                        "multi_statement, identify, short_answer, cause_effect, venn …)"},
        "difficulty": {"type": ["string", "null"], "description": "oson / o‘rta / qiyin / aralash"},
    },
    "required": ["grade", "subject", "topics_all", "milliy", "count", "difficulty"],
}


@router.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def free_text(m: Message, state: FSMContext, app: App, bot: Bot):
    txt = m.text.strip()
    if len(txt) < 8 or not any(w in txt.lower() for w in ("sinf", "mavzu", "test", "savol")):
        await m.answer("Buyruqlar: /test, /blok, /yordam. Erkin so‘rov ham yozish mumkin, masalan: "
                       "<i>«9-sinf jahon 1–4 mavzu, 30 ta, 5 tasi moslashtirish, o‘rta»</i>.")
        return
    try:
        r = await app.llm.json("so‘rovni tushunish", system=PARSE_SYSTEM, user=txt, tool_name="save_params",
                               schema=PARAMS_SCHEMA, max_tokens=800)
    except (BudgetExceeded, LLMUnavailable) as ex:
        await m.answer(f"⚠️ {e(ex)}")
        return
    tbs = [tb for tb in ready_textbooks(app) if tb["grade"] == r.get("grade")
           and (not r.get("subject") or tb["subject"] == r.get("subject"))]
    if not tbs:
        await m.answer("Bunday tayyor darslik topilmadi. /test ustasidan foydalaning.")
        return
    tb = tbs[0]
    nums = [t["number"] for t in app.db.topics(tb["id"])]
    if r.get("topics_all"):
        sel = nums
    elif r.get("topics_list"):
        sel = [n for n in r["topics_list"] if n in nums]
    elif r.get("topics_from"):
        sel = [n for n in nums if r["topics_from"] <= n <= (r.get("topics_to") or r["topics_from"])]
    else:
        sel = []
    if not sel:
        await m.answer("Mavzular aniqlanmadi. /test ustasidan foydalaning.")
        return
    diff = (r.get("difficulty") or "aralash").replace("'", "‘").replace("’", "‘")
    if diff not in ("oson", "o‘rta", "qiyin", "aralash"):
        diff = "aralash"
    if r.get("milliy"):
        if not templates.milliy_template(app.db):
            await m.answer("Milliy sertifikat andozasi hali tasdiqlanmagan — /andoza.")
            return
        p = build_params(app, tb["id"], sel, "milliy", 45, {}, diff)
    else:
        n = int(r.get("count") or 30)
        counts = {k: int(v) for k, v in (r.get("mix_counts") or {}).items() if k in templates.TYPES and k != "list_block"}
        rest = max(0, n - sum(counts.values()))
        if rest:
            counts["single"] = counts.get("single", 0) + rest
        mix = {k: round(100 * v / n) for k, v in counts.items() if v}
        p = build_params(app, tb["id"], sel, "custom", n, mix, diff)
    await state.update_data(free_params=p)
    await m.answer("Shunday tushundim:\n\n" + summary(app, p),
                   reply_markup=kb([[("🚀 Tuzish", "free_go")], [("❌ Bekor qilish", "cancel")]]))


@router.callback_query(F.data == "free_go")
async def free_go(c: CallbackQuery, state: FSMContext, app: App, bot: Bot):
    d = await state.get_data()
    await state.clear()
    if "free_params" not in d:
        await c.answer("Eskirgan so‘rov", show_alert=True)
        return
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Boshlandi")
    app.spawn(run_generation(app, bot, c.message.chat.id, d["free_params"]))


# ================================================================== tuzish jarayoni
async def run_generation(app: App, bot: Bot, chat_id: int, p: dict, job_id: int | None = None):
    spec = spec_for(app, p)
    if spec is None:
        await bot.send_message(chat_id, "Milliy sertifikat andozasi tasdiqlanmagan — /andoza.")
        return
    tb = app.db.textbook(p["textbook_id"])
    if not tb or tb["status"] != "ready":
        await bot.send_message(chat_id, "Bu darslik hali tayyor emas (faktlar bazasi tuzilmagan).")
        return
    tin, tout = engine.estimate_calls(len([s for sec in spec["sections"] for s in sec["slots"]]))
    try:
        app.llm.check_budget(extra=app.llm.estimate(tin, tout) * 0.5)
    except BudgetExceeded as ex:
        await bot.send_message(chat_id, f"⛔ {e(ex)}")
        return
    if app.gen_lock.locked():
        await bot.send_message(chat_id, f"⏳ «{e(p['title'])}» navbatga qo‘yildi — oldingi test tugashini kutyapti.")
    async with app.gen_lock:
        job_id = job_id or app.job_start("generate", chat_id, p)
        if "variant_no" not in p:
            p["variant_no"] = 1 + app.db.val(
                "SELECT COUNT(*) FROM tests WHERE title=? AND status IN ('final','draft') AND parent_test_id IS NULL",
                (p["title"],), 0)
        msg = await bot.send_message(chat_id, f"⏳ <b>{e(p['title'])}</b> — boshlanmoqda…")
        last = [0.0]

        async def prog(done, total, st):
            done = sum(templates.POSITIONS.get(x.type, 1) for x in b.slots if x.question)
            total = sum(templates.POSITIONS.get(x.type, 1) for x in b.slots)
            if time.monotonic() - last[0] < 2.5 and done < total:
                return
            last[0] = time.monotonic()
            try:
                await msg.edit_text(progress_text(p["title"], done, total, st))
            except Exception:
                pass
        b = engine.Builder(app.db, app.llm, app.cfg, p["textbook_id"], p["topic_ids"], spec, p["difficulty"],
                           progress=prog, title=p["title"], chat_id=chat_id,
                           reuse_topics=set(p.get("reuse_topics", [])))
        try:
            res = await b.run()
        except (BudgetExceeded, LLMUnavailable) as ex:
            app.job_end(job_id, "failed")
            await msg.edit_text(f"⛔ Tuzish to‘xtadi: {e(ex)}")
            return
        except Exception:
            log.exception("generatsiya")
            app.job_end(job_id, "failed")
            await msg.edit_text("⚠️ Kutilmagan xato. Texnik tafsilot logga yozildi. Qayta urinib ko‘ring.")
            return
        total = sum(templates.POSITIONS.get(x.type, 1) for x in b.slots)
        have = sum(templates.POSITIONS.get(x.type, 1) for x in b.slots if x.question)
        await msg.edit_text(progress_text(p["title"], have, total, res["stats"]))
        if res["missing"]:
            app.builders[job_id] = (b, p)
            short = b.topics_short(res["missing"])
            reasons = {}
            for s in res["missing"]:
                reasons[s.failed_reason[:60]] = reasons.get(s.failed_reason[:60], 0) + 1
            why = "\n".join(f"• {e(k)} — {v}" for k, v in reasons.items())
            topics = ", ".join(short)
            await bot.send_message(
                chat_id,
                f"⚠️ <b>{total} ta o‘rniga {have} ta savol tuzildi</b> (son o‘zicha kamaytirilmaydi).\n"
                + (f"{e(topics)}da ishlatilmagan fakt qolmadi.\n" if topics else "")
                + f"Sabablar:\n{why}\n\nNima qilamiz?",
                reply_markup=kb([[("♻️ Ishlatilgan faktdan yangi turdagi savol (ruxsat)", f"gfill:{job_id}")],
                                 [(f"📄 Shu holicha ({have} ta) qoralama", f"gkeep:{job_id}")],
                                 [("❌ Bekor qilish", f"gdrop:{job_id}")]]))
            return
        await finish_draft(app, bot, chat_id, b, p, job_id)


async def finish_draft(app: App, bot: Bot, chat_id: int, b, p: dict, job_id: int):
    test_id = b.save_draft(p)
    app.job_end(job_id)
    app.builders.pop(job_id, None)
    await send_draft(app, bot, chat_id, test_id)


async def send_draft(app: App, bot: Bot, chat_id: int, test_id: int):
    try:
        files = await asyncio.to_thread(export.export, app.db, app.cfg, test_id, app.out_dir / "drafts", True)
    except Exception as ex:
        log.exception("qoralama eksport")
        await bot.send_message(chat_id, f"⚠️ Qoralama faylini yasab bo‘lmadi: {e(ex)}. Savollarni bot ichida ko‘rib chiqishingiz mumkin.",
                               reply_markup=review_menu(test_id))
        return
    f = files["pdf"] or files["docx"]
    n = len(export.expected_numbers(app.db.test_questions(test_id)))
    await bot.send_document(chat_id, FSInputFile(f), caption=f"📝 Qoralama · {n} ta topshiriq. Javoblar keyingi faylda.")
    k = files["key_pdf"] or files["key_docx"]
    await bot.send_document(chat_id, FSInputFile(k))
    await bot.send_message(chat_id, "Qoralamani ko‘rib chiqing. Har savolni ✅ qoldirish, 🔁 almashtirish yoki ✏️ tahrirlash "
                                    "mumkin. Tasdiqlanmagan qoralama 7 kundan keyin bekor bo‘ladi.",
                           reply_markup=review_menu(test_id))


def review_menu(test_id):
    return kb([[("🔍 Birma-bir ko‘rib chiqish", f"rv:{test_id}:0")],
               [("✅ Hammasini tasdiqlash", f"rok:{test_id}")], [("❌ Qoralamani bekor qilish", f"rdrop:{test_id}")]])


@router.callback_query(F.data.startswith(("gfill:", "gkeep:", "gdrop:")))
async def shortage_choice(c: CallbackQuery, app: App, bot: Bot):
    kind, job_id = c.data.split(":")
    job_id = int(job_id)
    item = app.builders.get(job_id)
    await c.message.edit_reply_markup(reply_markup=None)
    if not item:
        await c.answer("Bu so‘rov eskirgan (bot qayta ishga tushgan bo‘lishi mumkin).", show_alert=True)
        return
    b, p = item
    await c.answer()
    if kind == "gdrop":
        app.builders.pop(job_id, None)
        app.job_end(job_id, "cancelled")
        await c.message.answer("Bekor qilindi. Faktlar band qilinmadi.")
        return
    if kind == "gkeep":
        await finish_draft(app, bot, c.message.chat.id, b, p, job_id)
        return
    # 9-qoida: o‘qituvchi aniq ruxsat berdi — shu mavzularda qayta ishlatish yoqiladi
    for tid in b.topics:
        app.db.x("UPDATE topics SET reuse_allowed=1 WHERE id=?", (tid,))
    b.reuse |= set(b.topics)
    for s in b.slots:
        if s.question is None:
            s.attempts = 0
            s.type = s.orig_type
    msg = await c.message.answer("♻️ Qayta ishlatishga ruxsat yoqildi (faqat yangi matnli va boshqa turdagi savollar). "
                                 "To‘ldirilmoqda…")
    async with app.gen_lock:
        try:
            await b.fill(b.slots)
        except (BudgetExceeded, LLMUnavailable) as ex:
            await msg.edit_text(f"⛔ {e(ex)}")
            return
    missing = [s for s in b.slots if s.question is None]
    if missing:
        await c.message.answer(f"Yana {len(missing)} ta o‘rin to‘lmadi. Shu holicha qoralama tayyorlanmoqda.")
    await finish_draft(app, bot, c.message.chat.id, b, p, job_id)


# ================================================================== qoralamani ko‘rib chiqish
async def show_review(msg: Message, app: App, test_id: int, idx: int, edit=True):
    rows = app.db.test_questions(test_id)
    t = app.db.one("SELECT * FROM tests WHERE id=?", (test_id,))
    if t["status"] != "draft":
        await msg.edit_text("Bu test allaqachon yakunlangan yoki bekor qilingan.")
        return
    idx = max(0, min(idx, len(rows) - 1))
    r = rows[idx]
    off = app.db.textbook(json.loads(t["params_json"])["textbook_id"])["page_offset"] or 0
    txt = f"<i>{idx + 1}/{len(rows)}</i>\n" + question_html(r, offset=off)
    nav = []
    if idx > 0:
        nav.append(("⬅️", f"rv:{test_id}:{idx - 1}"))
    if idx < len(rows) - 1:
        nav.append(("➡️", f"rv:{test_id}:{idx + 1}"))
    markup = kb([[("✅ Qoldirish", f"rv:{test_id}:{idx + 1}" if idx < len(rows) - 1 else f"rend:{test_id}"),
                  ("🔁 Almashtirish", f"rrep:{test_id}:{r['id']}:{idx}"),
                  ("✏️ Tahrirlash", f"redit:{test_id}:{r['id']}:{idx}")], nav,
                 [("✅ Hammasini tasdiqlash", f"rok:{test_id}")]])
    if edit:
        await msg.edit_text(txt, reply_markup=markup)
    else:
        await msg.answer(txt, reply_markup=markup)


@router.callback_query(F.data.startswith("rv:"))
async def rv(c: CallbackQuery, app: App):
    _, tid, idx = c.data.split(":")
    await show_review(c.message, app, int(tid), int(idx))
    await c.answer()


@router.callback_query(F.data.startswith("rend:"))
async def rend(c: CallbackQuery, app: App):
    tid = int(c.data[5:])
    await c.message.edit_text("Ko‘rib chiqish tugadi.", reply_markup=review_menu(tid))
    await c.answer()


@router.callback_query(F.data.startswith("rrep:"))
async def rrep(c: CallbackQuery, app: App, bot: Bot):
    _, tid, qid, idx = c.data.split(":")
    await c.answer("Almashtirilmoqda…")
    await c.message.edit_text("🔁 Yangi savol tuzilmoqda va tekshirilmoqda…")
    try:
        async with app.gen_lock:
            q = await engine.replace_question(app.db, app.llm, app.cfg, int(tid), int(qid))
    except (BudgetExceeded, LLMUnavailable) as ex:
        await c.message.edit_text(f"⛔ {e(ex)}", reply_markup=kb([[("⬅️ Qaytish", f"rv:{tid}:{idx}")]]))
        return
    except Exception:
        log.exception("almashtirish")
        q = None
    if q is None:
        await c.message.edit_text("Bu o‘rinda tekshiruvdan o‘tgan yangi savol tuzilmadi (fakt qolmagan bo‘lishi mumkin). "
                                  "Eski savol qoldi.", reply_markup=kb([[("⬅️ Qaytish", f"rv:{tid}:{idx}")]]))
        return
    await show_review(c.message, app, int(tid), int(idx))


@router.callback_query(F.data.startswith("redit:"))
async def redit(c: CallbackQuery, state: FSMContext, app: App):
    _, tid, qid, idx = c.data.split(":")
    row = next((r for r in app.db.test_questions(int(tid)) if r["id"] == int(qid)), None)
    fmt = qedit.edit_format(row["type"]) if row else None
    if not fmt:
        await c.answer("Bu turdagi savolni tahrirlab bo‘lmaydi — «Almashtirish» dan foydalaning.", show_alert=True)
        return
    await state.set_state(Rv.editing)
    await state.update_data(tid=int(tid), qid=int(qid), idx=int(idx))
    await c.message.answer(f"To‘g‘rilangan savolni shu shaklda yuboring:\n<pre>{e(fmt)}</pre>\nBekor qilish: /bekor")
    await c.answer()


@router.message(Rv.editing, F.text, ~F.text.startswith("/"))
async def redit_text(m: Message, state: FSMContext, app: App):
    d = await state.get_data()
    row = next((r for r in app.db.test_questions(d["tid"]) if r["id"] == d["qid"]), None)
    if row is None:
        await state.clear()
        await m.answer("Savol topilmadi.")
        return
    q, err = qedit.parse_edit(m.text, row)
    if q is None:
        await m.answer(f"⚠️ {e(err)}\nQayta yuboring yoki /bekor.")
        return
    t = app.db.one("SELECT params_json FROM tests WHERE id=?", (d["tid"],))
    tb = app.db.textbook(json.loads(t[0])["textbook_id"])
    errs = qedit.check_edit(app.db, app.cfg, q, row, tb["id"], tb["grade"], tb["subject"])
    if errs:
        await m.answer("⚠️ Tekshiruvdan o‘tmadi:\n" + "\n".join(f"• {e(x)}" for x in errs) + "\nTuzatib qayta yuboring yoki /bekor.")
        return
    qedit.save_edit(app.db, row, d["tid"], q)
    await state.clear()
    await m.answer("✅ Saqlandi.")
    await show_review(m, app, d["tid"], d["idx"], edit=False)


@router.callback_query(F.data.startswith("rok:"))
async def rok(c: CallbackQuery, app: App, bot: Bot):
    tid = int(c.data[4:])
    t = app.db.one("SELECT * FROM tests WHERE id=?", (tid,))
    if t["status"] != "draft":
        await c.answer("Allaqachon yakunlangan", show_alert=True)
        return
    await c.answer("Tasdiqlanmoqda…")
    await c.message.edit_reply_markup(reply_markup=None)
    variants.approve(app.db, tid)
    await send_final(app, bot, c.message.chat.id, tid)


async def send_final(app: App, bot: Bot, chat_id: int, tid: int):
    try:
        files = await asyncio.to_thread(export.export, app.db, app.cfg, tid, app.out_dir)
    except Exception as ex:
        log.exception("yakuniy eksport")
        await bot.send_message(chat_id, f"⚠️ Fayl tekshiruvdan o‘tmadi va yuborilmadi: {e(ex)}")
        return
    for key, cap in (("docx", "📄 Test (Word)"), ("pdf", "📄 Test (PDF)"), ("key_docx", "🔑 Javoblar kaliti (Word)"),
                     ("key_pdf", "🔑 Javoblar kaliti (PDF)")):
        if files.get(key):
            await bot.send_document(chat_id, FSInputFile(files[key]), caption=cap)
    await bot.send_message(chat_id, "✅ Test yakunlandi. Yana variant kerak bo‘lsa — /variant.")


@router.callback_query(F.data.startswith("rdrop:"))
async def rdrop(c: CallbackQuery, app: App):
    tid = int(c.data[6:])
    variants.cancel(app.db, tid)
    await c.message.edit_text("Qoralama bekor qilindi. Uning faktlari bo‘shatildi, savol matnlari esa keyin yana chiqmaydi.")
    await c.answer()


# ================================================================== /blok
@router.message(Command("blok"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "blok"]))
async def blok(m: Message, state: FSMContext, app: App):
    await state.clear()
    if not templates.milliy_template(app.db):
        await m.answer("Blok testlar Milliy sertifikat andozasi bo‘yicha tuziladi. Avval /andoza da andozani tasdiqlang.")
        return
    tbs = ready_textbooks(app)
    if not tbs:
        await m.answer("Tayyor darslik yo‘q.")
        return
    await m.answer("Qaysi darslik?", reply_markup=kb([[(tb_name(tb), f"blk:{tb['id']}")] for tb in tbs]))


@router.callback_query(F.data.startswith("blk:"))
async def blk_tb(c: CallbackQuery, app: App):
    tb_id = int(c.data[4:])
    size = int(app.setting("block_size", app.cfg.block_size))
    nums = [t["number"] for t in app.db.topics(tb_id)]
    blocks = make_blocks(nums, size)
    rows = chunks([(f"{b[0]}–{b[-1]}", f"blkg:{tb_id}:{i}") for i, b in enumerate(blocks)], 4)
    rows.append([(f"🚀 Barchasi ({len(blocks)} ta test)", f"blkall:{tb_id}")])
    await c.message.edit_text(f"Mavzular {size} tadan guruhlandi (qoldiq 1 ta bo‘lsa oxirgi guruhga qo‘shiladi). "
                              "Har guruhga alohida 45 talik test:", reply_markup=kb(rows + [[("❌ Bekor qilish", "cancel")]]))
    await c.answer()


@router.callback_query(F.data.startswith(("blkg:", "blkall:")))
async def blk_go(c: CallbackQuery, app: App, bot: Bot):
    parts = c.data.split(":")
    tb_id = int(parts[1])
    size = int(app.setting("block_size", app.cfg.block_size))
    blocks = make_blocks([t["number"] for t in app.db.topics(tb_id)], size)
    chosen = blocks if parts[0] == "blkall" else [blocks[int(parts[2])]]
    diff = app.setting("default_difficulty", "aralash")
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Boshlandi")

    async def seq():
        for b in chosen:
            await run_generation(app, bot, c.message.chat.id, build_params(app, tb_id, b, "milliy", 45, {}, diff))
    app.spawn(seq())


# ================================================================== /variant va /tarix
@router.message(Command("variant"))
async def variant_cmd(m: Message, app: App):
    rows = app.db.q("SELECT * FROM tests WHERE status='final' ORDER BY id DESC LIMIT 12")
    if not rows:
        await m.answer("Hali yakunlangan test yo‘q.")
        return
    await m.answer("Qaysi testdan variant?", reply_markup=kb(
        [[(f"#{r['id']} {r['title'][:40]} · {r['variant_no']}-v", f"var:{r['id']}")] for r in rows]))


@router.callback_query(F.data.startswith("var:"))
async def var_pick(c: CallbackQuery):
    tid = c.data[4:]
    await c.message.edit_text(
        "Qanday variant?\n\n🔀 <b>Aralash nusxa</b> — shu savollar, boshqa tartibda va variantlari aralashtirilgan "
        "(bir guruhning ikki qatori uchun). Pulsiz, darhol.\n🆕 <b>Yangi variant</b> — butunlay yangi savollar, "
        "takrorlanmaslik qoidalari to‘liq ishlaydi.",
        reply_markup=kb([[("🔀 Aralash nusxa", f"varmix:{tid}")], [("🆕 Yangi variant", f"varnew:{tid}")],
                         [("❌ Bekor qilish", "cancel")]]))
    await c.answer()


@router.callback_query(F.data.startswith("varmix:"))
async def var_mix(c: CallbackQuery, app: App, bot: Bot):
    tid = int(c.data[7:])
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer()
    new_id = variants.mixed_copy(app.db, tid, random.Random())
    await send_final(app, bot, c.message.chat.id, new_id)


@router.callback_query(F.data.startswith("varnew:"))
async def var_new(c: CallbackQuery, app: App, bot: Bot):
    tid = int(c.data[7:])
    t = app.db.one("SELECT * FROM tests WHERE id=?", (tid,))
    p = json.loads(t["params_json"])
    p.pop("variant_no", None)
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Boshlandi")
    app.spawn(run_generation(app, bot, c.message.chat.id, p))


@router.message(Command("tarix"))
@router.message(F.text.in_([k for k, v in MENU_ALIASES.items() if v == "tarix"]))
async def history(m: Message, app: App):
    rows = app.db.q("SELECT * FROM tests WHERE status IN ('final','draft') ORDER BY id DESC LIMIT 15")
    if not rows:
        await m.answer("Hali test tuzilmagan.")
        return
    st = {"final": "✅", "draft": "📝"}
    await m.answer("Oxirgi testlar (✅ yakunlangan, 📝 qoralama):", reply_markup=kb(
        [[(f"{st[r['status']]} #{r['id']} {r['title'][:38]} · {r['variant_no']}-v", f"hist:{r['id']}")] for r in rows]))


@router.callback_query(F.data.startswith("hist:"))
async def hist(c: CallbackQuery, app: App, bot: Bot):
    tid = int(c.data[5:])
    t = app.db.one("SELECT * FROM tests WHERE id=?", (tid,))
    await c.answer()
    if t["status"] == "draft":
        await c.message.answer(f"#{tid} — qoralama.", reply_markup=review_menu(tid))
        return
    await send_final(app, bot, c.message.chat.id, tid)


# ================================================================== eskirgan tugmalar
@router.callback_query()
async def stale_button(c: CallbackQuery):
    await c.answer("Bu tugma eskirgan. Buyruqni qaytadan bering (masalan, /test).", show_alert=True)
