"""Admin bo‘lmagan foydalanuvchi hech narsa ololmaydi va AI chaqirilmaydi."""
import asyncio
import pytest

aiogram = pytest.importorskip("aiogram")

from bot.app import App  # noqa: E402
from bot.main import build_dispatcher  # noqa: E402
from bot.middlewares.access import deny_text  # noqa: E402
from tests.fake_telegram import FakeSession, make_bot, msg_update, cb_update  # noqa: E402


def _setup(cfg, db, llm):
    app = App(cfg, db, llm)
    sess = FakeSession()
    bot = make_bot(sess)
    return app, sess, bot, build_dispatcher(app, bot)


def test_non_admin_blocked(cfg, db, llm):
    app, sess, bot, dp = _setup(cfg, db, llm)
    calls_before = len(llm.provider.calls)

    async def go():
        for txt in ("/start", "/test", "/yuklash", "9-sinf jahon tarixi 1–4 mavzu, 30 ta test", "/eksport_baza"):
            await dp.feed_update(bot, msg_update(99, txt))
        await dp.feed_update(bot, cb_update(99, "tpl_std"))
    asyncio.run(go())
    texts = sess.texts()
    assert texts and all(t == deny_text(cfg.contact) for t in texts if t)
    assert len(llm.provider.calls) == calls_before == 0
    assert db.val("SELECT COUNT(*) FROM usage_log", (), 0) == 0
    assert db.val("SELECT COUNT(*) FROM templates WHERE approved=1", (), 0) == 0


def test_myid_open_for_everyone(cfg, db, llm):
    app, sess, bot, dp = _setup(cfg, db, llm)
    asyncio.run(dp.feed_update(bot, msg_update(99, "/myid")))
    assert "99" in sess.texts()[-1]


def test_admin_allowed(cfg, db, llm):
    app, sess, bot, dp = _setup(cfg, db, llm)
    asyncio.run(dp.feed_update(bot, msg_update(42, "/start")))
    assert "Assalomu alaykum" in sess.texts()[-1]
