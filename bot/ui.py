"""Tugmalar va xabar matnlari."""
import html
import json
import re

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from core.generate.templates import TYPES

MENU = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
    [KeyboardButton(text="📝 Test tuzish"), KeyboardButton(text="🧱 Blok testlar")],
    [KeyboardButton(text="📚 Darsliklar"), KeyboardButton(text="📤 Darslik yuklash")],
    [KeyboardButton(text="🗂 Tarix"), KeyboardButton(text="📊 Statistika")],
    [KeyboardButton(text="💰 Xarajat"), KeyboardButton(text="⚙️ Sozlamalar")],
])

MENU_ALIASES = {"📝 Test tuzish": "test", "🧱 Blok testlar": "blok", "📚 Darsliklar": "darsliklar",
                "📤 Darslik yuklash": "yuklash", "🗂 Tarix": "tarix", "📊 Statistika": "statistika",
                "💰 Xarajat": "xarajat", "⚙️ Sozlamalar": "sozlamalar"}


def kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row]
                                                 for row in rows if row])


def chunks(items, n):
    return [items[i:i + n] for i in range(0, len(items), n)]


def e(s) -> str:
    return html.escape(str(s or ""), quote=False)


def bold_md(s) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e(s))


def tb_name(tb) -> str:
    return f"{tb['grade']}-sinf {tb['subject']} ({tb['edition_year']})"


def question_html(r, number: int | None = None, with_answer: bool = True, offset: int = 0) -> str:
    """Bitta savolni Telegram xabari ko‘rinishida."""
    opts = json.loads(r["options_override"] or r["options_json"] or "{}") if "options_override" in r.keys() else json.loads(r["options_json"] or "{}")
    ex = json.loads(r["extra_json"] or "{}")
    ans = (r["answer_override"] if "answer_override" in r.keys() and r["answer_override"] else r["answer"])
    if r["type"] == "list_block" and "options_override" in r.keys() and r["options_override"]:
        ex, opts = json.loads(r["options_override"]), {}
    n = number if number is not None else (r["position"] if "position" in r.keys() else "")
    out = [f"<b>{n}.</b> <i>[{e(TYPES.get(r['type'], ('?',))[0])}]</i>"]
    if r["stem"]:
        out.append(bold_md(r["stem"]))
    for k in ("description", "source_excerpt"):
        if ex.get(k):
            out.append(f"<i>{e(ex[k])}</i>")
    for i, s in enumerate(ex.get("statements") or [], 1):
        s = re.sub(r"^\s*\d+[.)]\s*", "", str(s))
        out.append(f"{i}) {e(s)}")
    if ex.get("left"):
        out.append("<b>Chap:</b> " + "; ".join(f"{i}) {e(x)}" for i, x in enumerate(ex["left"], 1)))
        out.append("<b>O‘ng:</b> " + "; ".join(f"{'abcdefg'[i]}) {e(x)}" for i, x in enumerate(ex.get("right") or [])))
    for i, s in enumerate(ex.get("sequence_items") or [], 1):
        dates = ex.get("dates") or []
        d = f" <i>({e(dates[i - 1])})</i>" if with_answer and i <= len(dates) else ""
        out.append(f"{i}) {e(s)}{d}")
    if ex.get("venn"):
        v = ex["venn"]
        out.append(f"<b>Venn:</b> 1 — {e(v.get('left'))}, 2 — {e(v.get('right'))}, 3 — ikkalasi")
        out += [e(x) for x in v.get("items") or []]
    if ex.get("table"):
        for row in [ex["table"].get("headers") or []] + (ex["table"].get("rows") or []):
            out.append(" | ".join(e(c) for c in row))
    if r["type"] == "list_block":
        for i, s in enumerate(ex.get("sub") or []):
            a = f" → <b>{e(s.get('answer'))}</b>" if with_answer else ""
            out.append(f"{(n or 0) + i}. {e(s.get('stem'))}{a}")
        out += [f"{k}) {e(v)}" for k, v in (ex.get("list_items") or {}).items()]
    if r["type"] == "open_ab":
        out.append(e(ex.get("intro")))
        out.append(f"a) {e(ex.get('a'))}" + (f" → <b>{e(ex.get('answer_a'))}</b>" if with_answer else ""))
        out.append(f"b) {e(ex.get('b'))}" + (f" → <b>{e(ex.get('answer_b'))}</b>" if with_answer else ""))
    for k in "ABCD":
        if k in opts:
            mark = " ✅" if with_answer and k == ans else ""
            out.append(f"{k}) {e(opts[k])}{mark}")
    if r["type"] == "short_answer" and with_answer:
        out.append(f"Javob: <b>{e(ans)}</b>")
    if with_answer:
        pages = json.loads(r["source_pages"] or "[]")
        out.append(f"\n💡 {e(r['explanation'])}" + (f" <i>(b. {', '.join(str(p + offset) for p in pages)})</i>" if pages else ""))
    txt = "\n".join(x for x in out if x)
    return txt[:3900]


def progress_text(title: str, done: int, total: int, st) -> str:
    return (f"⏳ <b>{e(title)}</b>\nTuzilyapti: {done}/{total} · Tekshiruvdan o‘tdi: {st.passed} · "
            f"Rad etildi: {st.rejected}")
