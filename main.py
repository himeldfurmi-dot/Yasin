import asyncio
import logging
import os
import sys
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.types import ErrorEvent
from bot.database import Database
from bot.handlers import register_handlers
from bot.scheduler import cleanup_worker

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("video-bot")

async def main():
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("BOT_TOKEN is missing. Add it in Railway Variables or .env.")

    owner_raw = os.getenv("OWNER_ID", "").strip()
    if not owner_raw.isdigit():
        raise RuntimeError("OWNER_ID is missing. Set your own Telegram numeric user ID in Railway Variables.")
    owner_id = int(owner_raw)
    database_path = os.getenv("DATABASE_PATH", "bot.sqlite3")
    db = Database(database_path)
    await db.init(owner_id)

    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    logger.info("Bot authenticated: @%s (id=%s)", me.username, me.id)

    # Polling cannot receive updates while a webhook is configured.
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("Webhook cleared. Starting long polling.")

    dp = Dispatcher()
    register_handlers(dp, db, owner_id)

    @dp.errors()
    async def global_error_handler(event: ErrorEvent):
        logger.exception("Unhandled update error", exc_info=event.exception)
        return True

    cleanup_task = asyncio.create_task(cleanup_worker(bot, db))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        cleanup_task.cancel()
        await bot.session.close()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        logger.exception("Bot stopped because of a startup/runtime error")
        raise
