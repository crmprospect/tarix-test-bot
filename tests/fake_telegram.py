"""Telegram serverisiz bot sinovi: soxta sessiya so‘rovlarni yozib oladi."""
import datetime as dt
from pathlib import Path

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Document, File, Message, Update, User

CHAT = 1001


class FakeSession(BaseSession):
    def __init__(self, files: dict[str, Path] | None = None):
        super().__init__()
        self.sent = []
        self.mid = 500
        self.files = files or {}

    def _msg(self, text="", markup=None, chat_id=CHAT, document=None):
        from aiogram.types import InlineKeyboardMarkup
        self.mid += 1
        if not isinstance(markup, InlineKeyboardMarkup):
            markup = None
        return Message(message_id=self.mid, date=dt.datetime.now(), chat=Chat(id=chat_id, type="private"),
                       from_user=User(id=1, is_bot=True, first_name="bot"), text=text, reply_markup=markup,
                       document=document)

    async def make_request(self, bot, method, timeout=None):
        res = await self._make(bot, method)
        return res.as_(bot) if hasattr(res, "as_") else res

    async def _make(self, bot, method):
        self.sent.append(method)
        name = type(method).__name__
        if name in ("SendMessage", "EditMessageText"):
            return self._msg(getattr(method, "text", ""), getattr(method, "reply_markup", None),
                             getattr(method, "chat_id", CHAT) or CHAT)
        if name == "SendDocument":
            return self._msg("", None, method.chat_id,
                             Document(file_id="out", file_unique_id="out", file_name="x.pdf"))
        if name == "GetFile":
            return File(file_id=method.file_id, file_unique_id=method.file_id, file_path=method.file_id)
        if name == "EditMessageReplyMarkup":
            return self._msg("", getattr(method, "reply_markup", None))
        return True

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        key = url.rsplit("/", 1)[-1]
        with open(self.files[key], "rb") as f:
            while chunk := f.read(chunk_size):
                yield chunk

    async def close(self):
        pass

    # -------- yordamchilar
    def texts(self):
        return [getattr(m, "text", None) or getattr(m, "caption", None) or "" for m in self.sent]

    def last(self, name="SendMessage"):
        for m in reversed(self.sent):
            if type(m).__name__ == name:
                return m
        return None

    def buttons(self):
        """Oxirgi tugmali xabardagi tugmalar: {matn: data}"""
        for m in reversed(self.sent):
            rm = getattr(m, "reply_markup", None)
            if rm is not None and hasattr(rm, "inline_keyboard") and rm.inline_keyboard:
                return {b.text: b.callback_data for row in rm.inline_keyboard for b in row}
        return {}


def make_bot(session):
    from aiogram.client.default import DefaultBotProperties
    return Bot("123456:" + "A" * 35, session=session, default=DefaultBotProperties(parse_mode="HTML"))


_uid = [1000]


def _next():
    _uid[0] += 1
    return _uid[0]


def msg_update(user_id, text=None, document=None):
    m = Message(message_id=_next(), date=dt.datetime.now(), chat=Chat(id=CHAT, type="private"),
                from_user=User(id=user_id, is_bot=False, first_name="Asror"), text=text, document=document)
    return Update(update_id=_next(), message=m)


def cb_update(user_id, data):
    m = Message(message_id=_next(), date=dt.datetime.now(), chat=Chat(id=CHAT, type="private"),
                from_user=User(id=1, is_bot=True, first_name="bot"), text="…")
    return Update(update_id=_next(), callback_query=CallbackQuery(
        id=str(_next()), from_user=User(id=user_id, is_bot=False, first_name="Asror"), chat_instance="x",
        message=m, data=data))
