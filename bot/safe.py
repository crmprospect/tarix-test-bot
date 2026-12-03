"""Telegram «message is not modified» xatosi bot ishini to‘xtatmasligi uchun: xabar tahrirlash xavfsiz qilinadi.
(Masalan, test tayyor bo‘lgach oxirgi «Tuzilyapti: 45/45» xabari avvalgisi bilan bir xil chiqsa.)"""
import functools
import logging

from aiogram.types import Message

log = logging.getLogger("safe")
_HARMLESS = ("message is not modified", "message to edit not found", "message can't be edited")


def _wrap(fn):
    if getattr(fn, "_safe", False):
        return fn

    @functools.wraps(fn)
    async def inner(self, *a, **kw):
        try:
            return await fn(self, *a, **kw)
        except Exception as e:
            if any(h in str(e).lower() for h in _HARMLESS):
                log.debug("tahrir o‘tkazib yuborildi: %s", e)
                return self
            raise
    inner._safe = True
    return inner


def install():
    Message.edit_text = _wrap(Message.edit_text)
    Message.edit_reply_markup = _wrap(Message.edit_reply_markup)
