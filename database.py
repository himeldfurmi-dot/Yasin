import aiosqlite
from datetime import datetime, timezone

class Database:
    def __init__(self, path): self.path = path

    async def init(self, owner_id):
        async with aiosqlite.connect(self.path) as db:
            await db.executescript('''
            CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, referrer INTEGER, joined_at TEXT);
            CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY, is_owner INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS videos(section TEXT, file_id TEXT, caption TEXT, added_at TEXT, session_date TEXT);
            CREATE TABLE IF NOT EXISTS support_messages(admin_id INTEGER, message_id INTEGER, user_id INTEGER, PRIMARY KEY(admin_id,message_id));
            CREATE TABLE IF NOT EXISTS channels(section TEXT, chat TEXT);
            CREATE TABLE IF NOT EXISTS section_meta(section TEXT PRIMARY KEY, version INTEGER DEFAULT 1, verify_text TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS entitlements(user_id INTEGER PRIMARY KEY, expires_at TEXT);
            CREATE TABLE IF NOT EXISTS referrals(referrer INTEGER, referred INTEGER UNIQUE, created_at TEXT);
            CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, days INTEGER, amount INTEGER, channel_link TEXT, proof_file_id TEXT, trx TEXT, status TEXT DEFAULT 'pending', created_at TEXT);
            CREATE TABLE IF NOT EXISTS scheduled_deletes(chat_id INTEGER, message_id INTEGER, delete_at TEXT, PRIMARY KEY(chat_id,message_id));
            ''')
            # Migrate databases created by earlier ZIP versions.
            video_columns = [row[1] for row in await (await db.execute("PRAGMA table_info(videos)")).fetchall()]
            if "session_date" not in video_columns:
                await db.execute("ALTER TABLE videos ADD COLUMN session_date TEXT")
            await db.execute("INSERT OR IGNORE INTO admins(user_id,is_owner) VALUES(?,1)", (owner_id,))
            defaults = {
                "welcome": "স্বাগতম! আমাদের ভিডিও বট ব্যবহার করার জন্য ধন্যবাদ।",
                "daily_button": "To Days Video", "top_button": "Top Video",
                "support_button": "24/7 Support", "manage_button": "Add Manage",
                "payment_type": "নগদ", "payment_number": "অ্যাডমিন এখনো পেমেন্ট নম্বর সেট করেননি।",
            }
            for k,v in defaults.items():
                await db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",(k,v))
            for s in ("daily","top"):
                await db.execute("INSERT OR IGNORE INTO section_meta(section) VALUES(?)",(s,))
            await db.commit()

    async def execute(self, sql, args=()):
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(sql,args); await db.commit(); return cur

    async def one(self, sql,args=()):
        async with aiosqlite.connect(self.path) as db:
            cur=await db.execute(sql,args); return await cur.fetchone()

    async def all(self, sql,args=()):
        async with aiosqlite.connect(self.path) as db:
            cur=await db.execute(sql,args); return await cur.fetchall()

    async def setting(self,k,default=""):
        r=await self.one("SELECT value FROM settings WHERE key=?",(k,))
        return r[0] if r else default

    async def set_setting(self,k,v):
        await self.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,v))

    async def add_user(self, user, referrer=None):
        old=await self.one("SELECT id FROM users WHERE id=?",(user.id,))
        await self.execute("INSERT OR IGNORE INTO users(id,username,first_name,referrer,joined_at) VALUES(?,?,?,?,?)",
            (user.id,user.username,user.first_name,referrer,datetime.now(timezone.utc).isoformat()))
        if not old and referrer and referrer != user.id:
            # Count only referrals whose inviter is already a registered bot user.
            inviter = await self.one("SELECT 1 FROM users WHERE id=?", (referrer,))
            if inviter:
                await self.execute("INSERT OR IGNORE INTO referrals(referrer,referred,created_at) VALUES(?,?,?)",
                    (referrer,user.id,datetime.now(timezone.utc).isoformat()))

    async def is_admin(self, uid):
        return bool(await self.one("SELECT 1 FROM admins WHERE user_id=?",(uid,)))

    async def is_owner(self, uid):
        r=await self.one("SELECT is_owner FROM admins WHERE user_id=?",(uid,))
        return bool(r and r[0])

    async def channels(self, section):
        return [r[0] for r in await self.all("SELECT chat FROM channels WHERE section=?",(section,))]

    async def videos(self, section):
        if section == "daily":
            from datetime import datetime
            from zoneinfo import ZoneInfo
            today = datetime.now(ZoneInfo("Asia/Dhaka")).date().isoformat()
            return await self.all("SELECT file_id,caption FROM videos WHERE section=? AND session_date=? ORDER BY rowid",(section,today))
        return await self.all("SELECT file_id,caption FROM videos WHERE section=? ORDER BY rowid",(section,))

    async def version(self, section):
        r=await self.one("SELECT version,verify_text FROM section_meta WHERE section=?",(section,))
        return r or (1,"")

    async def bump(self, section):
        await self.execute("UPDATE section_meta SET version=version+1 WHERE section=?",(section,))

    async def verified(self, uid, section):
        v,_=await self.version(section)
        r=await self.one("SELECT value FROM settings WHERE key=?",(f"verified:{uid}:{section}",))
        return bool(r and r[0]==str(v))

    async def mark_verified(self, uid, section):
        v,_=await self.version(section)
        await self.set_setting(f"verified:{uid}:{section}",str(v))

    async def entitled(self, uid):
        r=await self.one("SELECT expires_at FROM entitlements WHERE user_id=?",(uid,))
        if not r: return False
        if r[0]=="lifetime": return True
        try: return datetime.fromisoformat(r[0]) > datetime.now(timezone.utc)
        except Exception: return False

    async def referral_count(self, uid):
        r=await self.one("SELECT COUNT(*) FROM referrals WHERE referrer=?",(uid,))
        return r[0] if r else 0
