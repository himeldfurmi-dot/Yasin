import asyncio
import logging
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher
from bot.database import Database
from bot.handlers import register_handlers
from bot.scheduler import cleanup_worker

async def main():
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("Set BOT_TOKEN in .env before starting the bot.")
    owner_id = int(os.getenv("OWNER_ID", "8350956429"))
    db = Database(os.getenv("DATABASE_PATH", "bot.sqlite3"))
    await db.init(owner_id)
    bot = Bot(token=token)
    dp = Dispatcher()
    register_handlers(dp, db, owner_id)
    asyncio.create_task(cleanup_worker(bot, db))
    logging.basicConfig(level=logging.INFO)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
