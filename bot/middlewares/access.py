"""QAT’IY QOIDA: botdan faqat ADMIN_IDS dagi foydalanuvchilar foydalanadi.
Boshqalarga faqat bitta javob beriladi va hech qanday AI chaqiruvi bo‘lmaydi. /myid hammaga ochiq."""
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject


def deny_text(contact: str) -> str:
    return f"Bu bot shaxsiy. Kirish uchun {contact} ga murojaat qiling."


def is_myid(event) -> bool:
    return isinstance(event, Message) and bool(event.text) and event.text.strip().split()[0].split("@")[0] == "/myid"


class AdminOnly(BaseMiddleware):
    def __init__(self, admin_ids: set[int], contact: str):
        self.admin_ids = set(admin_ids)
        self.contact = contact

    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        user = getattr(event, "from_user", None)
        uid = user.id if user else None
        if uid in self.admin_ids:
            return await handler(event, data)
        if is_myid(event):
            return await handler(event, data)
        if isinstance(event, Message):
            await event.answer(deny_text(self.contact))
        elif isinstance(event, CallbackQuery):
            await event.answer(deny_text(self.contact), show_alert=True)
        return None
