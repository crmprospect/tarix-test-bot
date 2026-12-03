import asyncio
import pytest

pytest.importorskip("aiogram")
from tests.fake_telegram import FakeSession, make_bot  # noqa: E402


def test_not_modified_is_harmless():
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.types import Message
    from bot import safe

    class S(FakeSession):
        async def _make(self, bot, method):
            if type(method).__name__ == "EditMessageText":
                raise TelegramBadRequest(method=method, message="Bad Request: message is not modified")
            return await super()._make(bot, method)
    sess = S()
    bot = make_bot(sess)
    safe.install()

    async def go():
        m = (await bot.send_message(1001, "salom"))
        assert isinstance(m, Message)
        await m.edit_text("salom")           # xato chiqmasligi kerak
    asyncio.run(go())
