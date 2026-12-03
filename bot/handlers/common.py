"""/start, /myid, /yordam, bekor qilish."""
from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.ui import MENU

router = Router(name="common")

HELP = """<b>Qisqa yo‘riqnoma</b>

1. <b>/yuklash</b> — darslik PDF ini yuboring, sinf, fan va nashr yilini tanlang. Bot mavzularni topib ko‘rsatadi — tekshirib <b>Tasdiqlash</b> bosing. Shundan keyin bot har bir mavzudan faktlarni ajratadi (bir marta, 10–30 daqiqa).
2. <b>/test</b> — test tuzish ustasi: sinf → fan → mavzular → savol soni → turlar → qiyinlik → <b>Tuzish</b>.
   Erkin yozsangiz ham bo‘ladi: <i>«9-sinf jahon 1–4 mavzu, 30 ta, 5 tasi moslashtirish, o‘rta»</i>.
3. <b>/blok</b> — mavzularni 4 tadan guruhlab (1–4, 5–8, …) har biriga Milliy sertifikat shaklidagi 45 talik test.
4. Test avval <b>qoralama</b> bo‘lib keladi: har savolni ✅ qoldirish, 🔁 almashtirish yoki ✏️ tahrirlash mumkin. <b>Hammasini tasdiqlash</b> — yakuniy Word va PDF + javoblar kaliti.
5. <b>/variant</b> — tayyor testning aralash nusxasi yoki butunlay yangi varianti.

Boshqa buyruqlar: /darsliklar, /mavzular, /andoza (Milliy sertifikat andozasi), /tarix, /statistika, /tekshirish, /xarajat, /sozlamalar, /holat (hozir nima bo‘lyapti, xatolar), /eksport_baza, /myid.

<b>Qat’iy qoidalar</b>: savollar faqat shu darslik matnidan; har bir fakt darslikdagi iqtibos bilan tekshiriladi; bir fakt testlarda takrorlanmaydi; har savolni alohida AI-tekshiruvchi javobsiz yechib ko‘radi."""


@router.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(f"Assalomu alaykum, {m.from_user.first_name}! Men tarix test generatori botman.\n"
                   "Darslik asosida Milliy sertifikat shaklidagi testlar tuzaman.\n\n/yordam — yo‘riqnoma.",
                   reply_markup=MENU)


@router.message(Command("myid"))
async def myid(m: Message):
    await m.answer(f"Sizning Telegram ID ingiz: <code>{m.from_user.id}</code>")


@router.message(Command("yordam", "help"))
async def help_(m: Message):
    await m.answer(HELP)


@router.message(Command("bekor", "cancel"))
async def cancel_cmd(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.", reply_markup=MENU)


@router.callback_query(F.data == "cancel")
async def cancel_cb(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.message.edit_text("Bekor qilindi.")
    await c.answer()


@router.callback_query(F.data == "noop")
async def noop(c: CallbackQuery):
    await c.answer()
