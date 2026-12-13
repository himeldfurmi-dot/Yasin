#!/usr/bin/env python3
# Setup:  pip install "python-telegram-bot[job-queue]>=21"
# Run:    BOT_TOKEN=xxx OWNER_ID=123456 python bot.py
import os, json, time, sqlite3, asyncio, logging
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, filters, ContextTypes)

TOKEN = os.environ["BOT_TOKEN"]
OWNER = int(os.environ["OWNER_ID"])  # প্রথম এডমিন - কখনো বাদ যাবে না
logging.basicConfig(level=logging.INFO)

db = sqlite3.connect("bot.db", check_same_thread=False)
db.executescript("""
create table if not exists settings(k text primary key, v text);
create table if not exists users(id integer primary key, name text, joined real);
create table if not exists admins(id integer primary key);
create table if not exists videos(section text, idx integer, type text, file_id text, caption text);
create table if not exists sections(section text primary key, need int, header text, channels text, version int, updated real);
create table if not exists granted(user integer, section text, version int, primary key(user,section));
create table if not exists refs(referrer integer, referred integer unique, ts real);
create table if not exists premium(user integer primary key, until real);
create table if not exists sent(chat_id integer, msg_id integer, delete_at real);
create table if not exists support(admin_chat integer, msg_id integer, user_id integer);
create table if not exists orders(id integer primary key autoincrement, user integer, kind text,
  pkg text, days integer, price integer, channel text, trx text, status text, created real);
""")
db.execute("insert or ignore into admins values(?)", (OWNER,))
db.commit()


def run(sql, a=()):
    cur = db.execute(sql, a); db.commit(); return cur
def one(sql, a=()): return db.execute(sql, a).fetchone()
def allr(sql, a=()): return db.execute(sql, a).fetchall()
def get(k, d=""):
    r = one("select v from settings where k=?", (k,)); return r[0] if r else d
def put(k, v): run("insert or replace into settings values(?,?)", (k, v))
def is_admin(uid): return bool(one("select 1 from admins where id=?", (uid,)))


KEYS = ["today", "top", "support", "ads"]
DEF = {"today": "To Days Video", "top": "Top Video", "support": "24/7 support", "ads": "add Manage"}
COLORS = {"": "⚪ ডিফল্ট", "primary": "🔵 নীল", "success": "🟢 সবুজ", "danger": "🔴 লাল"}
DEF_WELCOME = "স্বাগতম {Name}! 👋\nনিচের বাটন থেকে বেছে নিন।"
SUPPORT_MSG = ("{Name} জ্বী বলুন আপনার কি সমস্যা। দয়া করে সমস্যাটির কথা সরাসরি বলুন। "
               "সমস্যাটি জানাতে চাইলে ছবি, ভিডিও, মেসেজ কিংবা ভয়েস যেকোনো কিছু পাঠাতে পারেন।")
AD_PKGS = [("১ দিন", 1, 50), ("৩ দিন", 3, 130), ("৭ দিন", 7, 299), ("১৫ দিন", 15, 550), ("১ মাস", 30, 1000)]
NOAD_PKGS = [("৭ দিন", 7, 80), ("১৫ দিন", 15, 155), ("১ মাস", 30, 300), ("৩ মাস", 90, 600),
             ("৬ মাস", 180, 1000), ("১ বছর", 365, 2000), ("সারাজীবন", 0, 5000)]
LIMITS = {"today": (1, 20), "top": (2, 50)}
NAMES = {"today": "To Days Video", "top": "Top Video"}
DAY = 86400


def btn(text, data, color=""):
    return B(text, callback_data=data, api_kwargs={"style": color} if color else None)

def main_menu():
    b = [btn(get(f"b_{k}_t", DEF[k]), f"m:{k}", get(f"b_{k}_c")) for k in KEYS]
    return M([b[:2], b[2:]])

def back_admin(): return M([[btn("🔙 এডমিন প্যানেল", "a:panel")]])

def is_premium(uid):
    return bool(one("select 1 from premium where user=? and (until=0 or until>?)", (uid, time.time())))

def grant_premium(uid, days):
    if days == 0: run("insert or replace into premium values(?,0)", (uid,)); return
    r = one("select until from premium where user=?", (uid,))
    base = max(r[0], time.time()) if r and r[0] else time.time()
    run("insert or replace into premium values(?,?)", (uid, base + days * DAY))

async def reply(q, text, markup=None):
    try: await q.edit_message_text(text, reply_markup=markup)
    except Exception: await q.message.reply_text(text, reply_markup=markup)


# ---------------- /start ----------------
async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    us = u.effective_user
    new = not one("select 1 from users where id=?", (us.id,))
    if new:
        run("insert into users values(?,?,?)", (us.id, us.first_name, time.time()))
        if c.args and c.args[0].startswith("ref_") and c.args[0][4:].isdigit():
            r = int(c.args[0][4:])
            if r != us.id and one("select 1 from users where id=?", (r,)):
                run("insert or ignore into refs values(?,?,?)", (r, us.id, time.time()))
    c.user_data.clear()
    await u.message.reply_text(get("welcome", DEF_WELCOME).replace("{Name}", us.first_name),
                               reply_markup=main_menu())


# ---------------- ভিডিও সেকশন ----------------
async def is_member(c, ch, uid):
    try:
        m = await c.bot.get_chat_member(ch["id"], uid)
        return m.status in ("member", "administrator", "creator") or (m.status == "restricted" and m.is_member)
    except Exception:
        return False

async def all_joined(c, chs, uid):
    for ch in chs:
        if not await is_member(c, ch, uid): return False
    return True

async def send_videos(c, chat, sec):
    vids = allr("select type,file_id,caption from videos where section=? order by idx", (sec,))
    exp = time.time() + DAY
    for t, f, cap in vids:
        try:
            m = await (c.bot.send_video(chat, f, caption=cap or None) if t == "video"
                       else c.bot.send_document(chat, f, caption=cap or None))
            run("insert into sent values(?,?,?)", (chat, m.message_id, exp))
        except Exception as e:
            logging.warning(e)
    n = await c.bot.send_message(chat, "⏳ ভিডিওগুলো ২৪ ঘণ্টা পর মুছে যাবে। আবার দেখতে মেনু থেকে বাটনে ক্লিক করুন।")
    run("insert into sent values(?,?,?)", (chat, n.message_id, exp))

def ref_count(uid, since):
    return one("select count(*) from refs where referrer=? and ts>?", (uid, since))[0]

async def open_section(q, c, sec):
    uid = q.from_user.id
    s = one("select need,header,channels,version,updated from sections where section=?", (sec,))
    if not s or not one("select 1 from videos where section=?", (sec,)):
        await q.message.reply_text("এখনো কোনো ভিডিও যোগ করা হয়নি।"); return
    need, header, chs, ver, upd = s
    chs = json.loads(chs)
    if (not need or is_premium(uid)
            or one("select 1 from granted where user=? and section=? and version=?", (uid, sec, ver))):
        await send_videos(c, q.message.chat_id, sec); return
    rows = [[B(f"📢 {ch['title']}", url=ch["link"])] for ch in chs]
    rows.append([btn("✅ ভেরিফাই করুন", f"v:{sec}")])
    text = header or "ভিডিও দেখতে নিচের চ্যানেলগুলোতে জয়েন করুন।"
    if sec == "top":
        text += (f"\n\n➖ অথবা ৩ জনকে রেফার করুন\n🔗 আপনার লিংক:\nhttps://t.me/{c.bot.username}?start=ref_{uid}"
                 f"\n👥 রেফার: {ref_count(uid, upd)}/3")
    await q.message.reply_text(text, reply_markup=M(rows))

async def verify(q, c, sec):
    uid = q.from_user.id
    s = one("select channels,version,updated from sections where section=?", (sec,))
    if not s: return
    chs, ver, upd = json.loads(s[0]), s[1], s[2]
    ok = await all_joined(c, chs, uid) or (sec == "top" and ref_count(uid, upd) >= 3)
    if not ok:
        await q.answer("❌ এখনো সব চ্যানেলে জয়েন করেননি বা ৩ জন রেফার হয়নি।", show_alert=True); return
    run("insert or replace into granted values(?,?,?)", (uid, sec, ver))
    await q.answer("✅ ভেরিফাই সম্পন্ন!")
    await send_videos(c, q.message.chat_id, sec)


# ---------------- ইউজার কলব্যাক ----------------
def pay_text():
    return f"💳 পেমেন্ট মেথড: {get('pay_type', 'নগদ')}\n📱 নম্বর: {get('pay_num', 'এখনো সেট করা হয়নি')}"

async def on_cb(u: Update, c: ContextTypes.DEFAULT_TYPE):
    q = u.callback_query; d = q.data; uid = q.from_user.id; p = d.split(":")
    await q.answer()
    if p[0] == "m":
        k = p[1]
        if k in ("today", "top"): await open_section(q, c, k)
        elif k == "support":
            c.user_data["st"] = "support"
            await q.message.reply_text(SUPPORT_MSG.replace("{Name}", q.from_user.first_name))
        elif k == "ads":
            await q.message.reply_text("বেছে নিন:", reply_markup=M([
                [btn("📢 বিজ্ঞাপন দিন", "u:ad")], [btn("🚫 বিজ্ঞাপন দেখবেন না", "u:noad")],
                [btn("🔙 পিছনে", "u:back")]]))
    elif p[0] == "v": await verify(q, c, p[1])
    elif p[0] == "u":
        if p[1] == "back":
            c.user_data.clear()
            await reply(q, get("welcome", DEF_WELCOME).replace("{Name}", q.from_user.first_name), main_menu())
        elif p[1] in ("ad", "noad"):
            pk = AD_PKGS if p[1] == "ad" else NOAD_PKGS
            rows = [[btn(f"{n} - {pr} টাকা", f"p:{p[1]}:{i}")] for i, (n, dd, pr) in enumerate(pk)]
            rows.append([btn("🔙 পিছনে", "m:ads")])
            await reply(q, "প্যাকেজ নির্বাচন করুন:" if p[1] == "noad" else
                        "বিজ্ঞাপন খরচ (১টি চ্যানেল যুক্ত):", M(rows))
    elif p[0] == "p":
        kind, i = p[1], int(p[2])
        n, days, price = (AD_PKGS if kind == "ad" else NOAD_PKGS)[i]
        c.user_data["order"] = dict(kind=kind, pkg=n, days=days, price=price, channel="-")
        if kind == "ad":
            c.user_data["st"] = "ad_channel"
            await q.message.reply_text("আপনার চ্যানেলের লিংক বা ইউজারনেম পাঠান:")
        else:
            c.user_data["st"] = "proof"
            await q.message.reply_text(f"{n} - {price} টাকা\n\n{pay_text()}\n\n"
                                       "টাকা পাঠিয়ে স্ক্রিনশট ও TRX ID পাঠান।")
    elif p[0] == "ord" and is_admin(uid): await order_action(q, c, p[1], int(p[2]))
    elif p[0] == "a" and is_admin(uid): await admin_cb(q, c, p[1:])


async def order_action(q, c, act, oid):
    o = one("select user,kind,pkg,days,status from orders where id=?", (oid,))
    if not o or o[4] != "pending":
        await q.answer("ইতিমধ্যে প্রক্রিয়া করা হয়েছে", show_alert=True); return
    user, kind, pkg, days, _ = o
    if act == "ok":
        run("update orders set status='ok' where id=?", (oid,))
        if kind == "noad": grant_premium(user, days)
        msg = "✅ আপনার পেমেন্ট গ্রহণ করা হয়েছে।" + (" এখন থেকে বিজ্ঞাপন/ভেরিফিকেশন ছাড়াই ভিডিও দেখতে পারবেন।"
                                                      if kind == "noad" else " আপনার বিজ্ঞাপন গ্রহণ করা হয়েছে।")
    else:
        run("update orders set status='no' where id=?", (oid,))
        msg = "❌ আপনার অর্ডার বাতিল করা হয়েছে। বিস্তারিত জানতে 24/7 Support এ যোগাযোগ করুন।"
    try: await c.bot.send_message(user, msg)
    except Exception: pass
    cap = (q.message.caption or "") + ("\n\n✅ গ্রহণ করা হয়েছে" if act == "ok" else "\n\n🗑 বাতিল করা হয়েছে")
    try: await q.edit_message_caption(cap)
    except Exception: pass


# ---------------- এডমিন প্যানেল ----------------
async def admin_cmd(u, c):
    if is_admin(u.effective_user.id):
        c.user_data.clear()
        await u.message.reply_text("🛠 এডমিন প্যানেল", reply_markup=panel_kb())

def panel_kb():
    return M([[btn("✏️ স্বাগতম মেসেজ", "a:welcome")], [btn("🎨 বাটন রং/লেখা", "a:btns")],
              [btn("💳 পেমেন্ট মেথড", "a:pay")], [btn("🎬 To Days Video Manage", "a:vid:today")],
              [btn("⭐ Top Video Manage", "a:vid:top")], [btn("📊 বট স্ট্যাটাস", "a:stats")],
              [btn("👮 এডমিন ম্যানেজ", "a:adm")], [btn("📣 Broadcast", "a:bc")]])

async def admin_cb(q, c, p):
    a = p[0]; ud = c.user_data
    if a == "panel": ud.clear(); await reply(q, "🛠 এডমিন প্যানেল", panel_kb())
    elif a == "welcome":
        ud["st"] = "welcome"
        await reply(q, f"বর্তমান:\n{get('welcome', DEF_WELCOME)}\n\nনতুন স্বাগতম মেসেজ পাঠান ({{Name}} = ইউজারের নাম):", back_admin())
    elif a == "btns":
        await reply(q, "কোন বাটন?", M([[btn(get(f"b_{k}_t", DEF[k]), f"a:btn:{k}")] for k in KEYS] + [[btn("🔙", "a:panel")]]))
    elif a == "btn":
        k = p[1]
        await reply(q, f"বাটন: {get(f'b_{k}_t', DEF[k])}", M([
            [btn("✏️ লেখা পরিবর্তন", f"a:bt:{k}")], [btn("🎨 রং পরিবর্তন", f"a:bc2:{k}")], [btn("🔙", "a:btns")]]))
    elif a == "bt":
        ud["st"] = f"btext:{p[1]}"; await reply(q, "নতুন লেখা পাঠান:", back_admin())
    elif a == "bc2":
        await reply(q, "রং বেছে নিন (নতুন Telegram ক্লায়েন্টে দেখাবে):",
                    M([[btn(v, f"a:col:{p[1]}:{kk or 'none'}")] for kk, v in COLORS.items()]))
    elif a == "col":
        put(f"b_{p[1]}_c", "" if p[2] == "none" else p[2]); await reply(q, "✅ রং পরিবর্তন হয়েছে", back_admin())
    elif a == "pay":
        await reply(q, pay_text(), M([[btn("🔢 নম্বর পরিবর্তন", "a:paynum")],
            [btn(x, f"a:payt:{x}") for x in ("নগদ", "বিকাশ")], [btn(x, f"a:payt:{x}") for x in ("রকেট", "বাইন্যান্স")],
            [btn("🔙", "a:panel")]]))
    elif a == "payt": put("pay_type", p[1]); await reply(q, f"✅ ধরন: {p[1]}", back_admin())
    elif a == "paynum": ud["st"] = "paynum"; await reply(q, "নতুন নম্বর/ঠিকানা পাঠান:", back_admin())
    elif a == "vid":
        sec = p[1]; lo, hi = LIMITS[sec]
        ud.update(st="vid", sec=sec, vids=[])
        await reply(q, f"{NAMES[sec]}: ভিডিও পাঠান (সর্বনিম্ন {lo}, সর্বোচ্চ {hi}টি)। শেষ হলে নিচের বাটন চাপুন।",
                    M([[btn("✅ ভিডিও পাঠানো শেষ", "a:vdone")], [btn("🔙", "a:panel")]]))
    elif a == "vdone":
        sec = ud.get("sec"); n = len(ud.get("vids", [])); lo, hi = LIMITS.get(sec, (1, 1))
        if n < lo: await q.answer(f"কমপক্ষে {lo}টি ভিডিও লাগবে (এখন {n}টি)", show_alert=True); return
        if sec == "today":
            await reply(q, "ভিডিও দেখতে কি চ্যানেলে জয়েন করতে হবে?",
                        M([[btn("✅ হ্যাঁ", "a:need:1"), btn("❌ না", "a:need:0")]]))
        else: ud.update(st="hdr", need=1); await reply(q, "ভেরিফিকেশন মেসেজ (চ্যানেল লিস্টের উপরে যা লেখা থাকবে) পাঠান:")
    elif a == "need":
        if p[1] == "0":
            save_section(ud["sec"], 0, "", [], ud["vids"]); ud.clear()
            await reply(q, "✅ ভিডিও সেট হয়েছে (জয়েন ছাড়াই)।", back_admin())
        else: ud.update(st="hdr", need=1); await reply(q, "চ্যানেল জয়েন মেসেজের উপরে কী লেখা থাকবে তা পাঠান:")
    elif a == "stats":
        users = one("select count(*) from users")[0]; ad = one("select count(*) from admins")[0]
        pr = one("select count(*) from premium where until=0 or until>?", (time.time(),))[0]
        await reply(q, f"📊 বট স্ট্যাটাস\n👥 ব্যবহারকারী: {users}\n👮 এডমিন: {ad}\n⭐ প্রিমিয়াম: {pr}", back_admin())
    elif a == "adm":
        l = "\n".join(str(r[0]) + (" (মূল এডমিন)" if r[0] == OWNER else "") for r in allr("select id from admins"))
        await reply(q, f"এডমিন তালিকা:\n{l}", M([[btn("➕ যোগ", "a:addadm"), btn("➖ বাদ", "a:deladm")], [btn("🔙", "a:panel")]]))
    elif a in ("addadm", "deladm"):
        ud["st"] = a; await reply(q, "ইউজারের Telegram ID পাঠান:", back_admin())
    elif a == "bc": ud["st"] = "bc"; await reply(q, "যা পাঠাতে চান (লেখা/ছবি/ভিডিও যেকোনো কিছু) পাঠান:", back_admin())


def save_section(sec, need, header, chs, vids):
    run("delete from videos where section=?", (sec,))
    for i, (t, f, cap) in enumerate(vids): run("insert into videos values(?,?,?,?,?)", (sec, i, t, f, cap))
    r = one("select version from sections where section=?", (sec,))
    run("insert or replace into sections values(?,?,?,?,?,?)",
        (sec, need, header, json.dumps(chs), (r[0] if r else 0) + 1, time.time()))

async def check_channel(c, text):
    t = text.strip()
    ref = ("@" + t.split("/")[-1].lstrip("@")) if "t.me/" in t else (int(t) if t.lstrip("-").isdigit() else t)
    chat = await c.bot.get_chat(ref)
    me = await c.bot.get_chat_member(chat.id, c.bot.id)
    if me.status != "administrator" or not getattr(me, "can_invite_users", False):
        raise ValueError("বট ওই চ্যানেলের এডমিন নয় বা 'Add New Members' পারমিশন নেই।")
    link = f"https://t.me/{chat.username}" if chat.username else (chat.invite_link or await c.bot.export_chat_invite_link(chat.id))
    return {"id": chat.id, "title": chat.title, "link": link}


# ---------------- মেসেজ হ্যান্ডলার ----------------
async def on_msg(u: Update, c: ContextTypes.DEFAULT_TYPE):
    m = u.message; us = u.effective_user; uid = us.id; ud = c.user_data; st = ud.get("st", "")
    if not one("select 1 from users where id=?", (uid,)):
        run("insert into users values(?,?,?)", (uid, us.first_name, time.time()))
    # এডমিন রিপ্লাই -> ইউজার
    if is_admin(uid) and m.reply_to_message:
        r = one("select user_id from support where admin_chat=? and msg_id=?", (m.chat_id, m.reply_to_message.message_id))
        if r:
            await c.bot.copy_message(r[0], m.chat_id, m.message_id)
            await m.reply_text("✅ ইউজারকে পাঠানো হয়েছে"); return
    if not st: return
    txt = (m.text or "").strip()

    if st == "support":
        for (a,) in allr("select id from admins"):
            try:
                h = await c.bot.send_message(a, f"📩 সাপোর্ট: {us.full_name} (ID: {uid})\n↩️ রিপ্লাই করতে এই মেসেজে Reply দিন")
                cp = await c.bot.copy_message(a, m.chat_id, m.message_id)
                for mid in (h.message_id, cp.message_id): run("insert into support values(?,?,?)", (a, mid, uid))
            except Exception: pass
        await m.reply_text("✅ আপনার মেসেজ পাঠানো হয়েছে, শীঘ্রই উত্তর পাবেন।")
    elif st == "ad_channel" and txt:
        ud["order"]["channel"] = txt; ud["st"] = "proof"
        o = ud["order"]
        await m.reply_text(f"{o['pkg']} - {o['price']} টাকা\n\n{pay_text()}\n\nটাকা পাঠিয়ে স্ক্রিনশট ও TRX ID পাঠান।")
    elif st == "proof":
        o = ud["order"]
        if m.photo: o["photo"] = m.photo[-1].file_id; o["trx"] = m.caption.strip() if m.caption else o.get("trx")
        elif txt: o["trx"] = txt
        if not o.get("photo"): await m.reply_text("📸 পেমেন্টের স্ক্রিনশট পাঠান।"); return
        if not o.get("trx"): await m.reply_text("🔖 TRX ID লিখে পাঠান।"); return
        oid = run("insert into orders(user,kind,pkg,days,price,channel,trx,status,created) values(?,?,?,?,?,?,?,?,?)",
                  (uid, o["kind"], o["pkg"], o["days"], o["price"], o["channel"], o["trx"], "pending", time.time())).lastrowid
        cap = (f"🧾 অর্ডার #{oid}\n👤 {us.full_name} (ID: {uid})\n📦 {'বিজ্ঞাপন' if o['kind']=='ad' else 'বিজ্ঞাপন সরান'} - {o['pkg']}\n"
               f"💰 {o['price']} টাকা\n📢 চ্যানেল: {o['channel']}\n🔖 TRX: {o['trx']}")
        kb = M([[btn("✅ গ্রহণ", f"ord:ok:{oid}"), btn("🗑 মুছে ফেলুন", f"ord:no:{oid}")]])
        for (a,) in allr("select id from admins"):
            try: await c.bot.send_photo(a, o["photo"], caption=cap, reply_markup=kb)
            except Exception: pass
        ud.clear(); await m.reply_text("✅ জমা হয়েছে। এডমিন যাচাই করে জানাবেন।")

    # ---- এডমিন স্টেট ----
    elif not is_admin(uid): return
    elif st == "welcome" and txt: put("welcome", txt); ud.clear(); await m.reply_text("✅ স্বাগতম মেসেজ পরিবর্তন হয়েছে", reply_markup=back_admin())
    elif st.startswith("btext:") and txt: put(f"b_{st[6:]}_t", txt); ud.clear(); await m.reply_text("✅ বাটনের লেখা পরিবর্তন হয়েছে", reply_markup=back_admin())
    elif st == "paynum" and txt: put("pay_num", txt); ud.clear(); await m.reply_text("✅ নম্বর পরিবর্তন হয়েছে", reply_markup=back_admin())
    elif st == "vid":
        sec = ud["sec"]; hi = LIMITS[sec][1]
        f = (("video", m.video.file_id) if m.video else ("document", m.document.file_id) if m.document else None)
        if not f: await m.reply_text("শুধু ভিডিও পাঠান।"); return
        if len(ud["vids"]) >= hi: await m.reply_text(f"সর্বোচ্চ {hi}টি। 'শেষ' বাটন চাপুন।"); return
        ud["vids"].append((f[0], f[1], m.caption or "")); await m.reply_text(f"✅ {len(ud['vids'])}/{hi}")
    elif st == "hdr" and txt:
        ud["hdr"] = txt; ud["st"] = "cnt"; await m.reply_text("কয়টি চ্যানেল যুক্ত করবেন? (সংখ্যা লিখুন)")
    elif st == "cnt" and txt.isdigit() and int(txt) > 0:
        ud.update(n=int(txt), chs=[], st="chl"); await m.reply_text("১ম চ্যানেলের Username (@name) বা চ্যাট আইডি পাঠান।\n⚠️ বটকে ওই চ্যানেলে 'Add New Members' সহ এডমিন করতে হবে।")
    elif st == "chl" and txt:
        try: ud["chs"].append(await check_channel(c, txt))
        except Exception as e: await m.reply_text(f"❌ {e}\nআবার পাঠান।"); return
        if len(ud["chs"]) < ud["n"]: await m.reply_text(f"✅ যোগ হয়েছে। {len(ud['chs'])+1}ম চ্যানেল পাঠান।")
        else:
            save_section(ud["sec"], 1, ud["hdr"], ud["chs"], ud["vids"]); ud.clear()
            await m.reply_text("✅ ভিডিও সেভ হয়েছে। ইউজারদের নতুন করে ভেরিফাই করতে হবে।", reply_markup=back_admin())
    elif st == "addadm" and txt.isdigit(): run("insert or ignore into admins values(?)", (int(txt),)); ud.clear(); await m.reply_text("✅ এডমিন যোগ হয়েছে", reply_markup=back_admin())
    elif st == "deladm" and txt.isdigit():
        if int(txt) == OWNER: await m.reply_text("❌ মূল এডমিনকে বাদ দেওয়া যায় না।"); return
        run("delete from admins where id=?", (int(txt),)); ud.clear(); await m.reply_text("✅ এডমিন বাদ দেওয়া হয়েছে", reply_markup=back_admin())
    elif st == "bc":
        ud.clear(); ok = bad = 0
        for (x,) in allr("select id from users"):
            try: await c.bot.copy_message(x, m.chat_id, m.message_id); ok += 1
            except Exception: bad += 1
            await asyncio.sleep(0.05)
        await m.reply_text(f"📣 শেষ। সফল: {ok}, ব্যর্থ: {bad}", reply_markup=back_admin())


# ---------------- ২৪ ঘণ্টা পর অটো ডিলেট ----------------
async def cleanup(c: ContextTypes.DEFAULT_TYPE):
    for chat, mid in allr("select chat_id,msg_id from sent where delete_at<=?", (time.time(),)):
        try: await c.bot.delete_message(chat, mid)
        except Exception: pass
        run("delete from sent where chat_id=? and msg_id=?", (chat, mid))


def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start, filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("admin", admin_cmd, filters.ChatType.PRIVATE))
    app.add_handler(CallbackQueryHandler(on_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, on_msg))
    app.job_queue.run_repeating(cleanup, 60, first=10)
    app.run_polling()

if __name__ == "__main__":
    main()
