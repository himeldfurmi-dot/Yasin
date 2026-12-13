import asyncio
from datetime import datetime, timezone
from aiogram import Bot

async def cleanup_worker(bot: Bot, db):
    while True:
        now=datetime.now(timezone.utc).isoformat()
        due=await db.all("SELECT chat_id,message_id FROM scheduled_deletes WHERE delete_at<=?",(now,))
        for chat_id,message_id in due:
            try: await bot.delete_message(chat_id,message_id)
            except Exception: pass
            await db.execute("DELETE FROM scheduled_deletes WHERE chat_id=? AND message_id=?",(chat_id,message_id))
        await asyncio.sleep(30)

async def schedule_delete(db, chat_id, message_id):
    from datetime import timedelta
    when=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat()
    await db.execute("INSERT OR REPLACE INTO scheduled_deletes(chat_id,message_id,delete_at) VALUES(?,?,?)",
                     (chat_id,message_id,when))
