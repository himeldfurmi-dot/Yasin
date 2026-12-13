import asyncio
from datetime import datetime, timedelta, timezone
from aiogram import Router, F, Bot
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from .keyboards import *
from .scheduler import schedule_delete

class AdminFlow(StatesGroup):
    daily_videos=State(); top_videos=State(); verify_text=State(); channel_count=State()
    channels=State(); welcome=State(); payment_type=State(); payment_number=State()
    add_admin=State(); remove_admin=State(); button_names=State(); broadcast=State(); ad_link=State(); proof=State(); trx=State()

class UserFlow(StatesGroup):
    support=State(); ad_link=State(); proof=State(); trx=State()

def register_handlers(dp, db, owner_id):
    r=Router()

    async def user_menu():
        return main_menu(
            await db.setting("daily_button", "To Days Video"),
            await db.setting("top_button", "Top Video"),
            await db.setting("support_button", "24/7 Support"),
            await db.setting("manage_button", "Add Manage"),
        )

    async def send_section(message, section):
        if await db.entitled(message.from_user.id):
            return await deliver(message, section)
        channels=await db.channels(section)
        if section=="top":
            if await db.verified(message.from_user.id,"top") or await db.referral_count(message.from_user.id)>=3:
                return await deliver(message,"top")
            if await db.videos("top"):
                text=(await db.version("top"))[1] or "ভিডিও দেখতে নিচের যেকোনো একটি শর্ত পূরণ করুন।"
                await message.answer(text,reply_markup=top_choice_keyboard())
            else:
                await message.answer("Top Video এখনো অ্যাডমিন সেট করেননি।")
            return
        if channels and not await db.verified(message.from_user.id,"daily"):
            text=(await db.version("daily"))[1] or "ভিডিও দেখতে চ্যানেলগুলোতে জয়েন করুন।"
            await message.answer(text,reply_markup=verify_keyboard(channels,"daily"))
        else:
            await deliver(message,section)

    async def deliver(message, section):
        vids=await db.videos(section)
        if not vids:
            await message.answer("এখনো কোনো ভিডিও যোগ করা হয়নি।")
            return
        for file_id,caption in vids:
            try:
                sent=await message.answer_video(file_id,caption=caption or None)
                await schedule_delete(db,message.chat.id,sent.message_id)
            except Exception:
                await message.answer("একটি ভিডিও পাঠানো যায়নি। অ্যাডমিনকে জানান।")

    async def check_channels(bot, uid, section):
        chans=await db.channels(section)
        if not chans: return True
        for ch in chans:
            try:
                m=await bot.get_chat_member(ch,uid)
                if m.status in ("left","kicked"): return False
            except Exception: return False
        return True

    @r.message(CommandStart())
    async def start(m:Message, state:FSMContext):
        await state.clear()
        args=m.text.split(maxsplit=1)
        ref=None
        if len(args)>1 and args[1].startswith("ref_"):
            try: ref=int(args[1][4:])
            except: pass
        await db.add_user(m.from_user,ref)
        await m.answer(await db.setting("welcome"),reply_markup=await user_menu())

    @r.message(Command("admin"))
    async def admin(m:Message):
        if await db.is_admin(m.from_user.id):
            await m.answer("Admin Panel",reply_markup=admin_menu())

    @r.message(F.photo | F.document | F.video | F.voice | F.audio)
    async def media_state(m:Message, state:FSMContext):
        cur=await state.get_state()
        if cur in (AdminFlow.daily_videos.state, AdminFlow.top_videos.state) and m.video:
            section = "daily" if cur == AdminFlow.daily_videos.state else "top"
            current = len(await db.videos(section))
            limit = 20 if section == "daily" else 50
            if current >= limit:
                await m.answer(f"সর্বোচ্চ {limit}টি ভিডিও নেওয়া হয়েছে। /done লিখুন।")
                return
            from zoneinfo import ZoneInfo
            local_date = datetime.now(ZoneInfo("Asia/Dhaka")).date().isoformat()
            await db.execute(
                "INSERT INTO videos(section,file_id,caption,added_at,session_date) VALUES(?,?,?,?,?)",
                (section, m.video.file_id, m.caption or "", datetime.now(timezone.utc).isoformat(), local_date)
            )
            await m.answer(f"ভিডিও যোগ হয়েছে ({current + 1})। শেষ হলে /done লিখুন।")
            return
        if cur==UserFlow.support.state:
            admins=await db.all("SELECT user_id FROM admins")
            for (aid,) in admins:
                try:
                    f=await m.forward(aid)
                    await db.execute("INSERT OR REPLACE INTO support_messages(admin_id,message_id,user_id) VALUES(?,?,?)",
                                     (aid,f.message_id,m.from_user.id))
                    await m.bot.send_message(aid,f"Support from {m.from_user.full_name} | ID: {m.from_user.id}\\nReply directly to the forwarded message to answer.")
                except: pass
            await m.answer("আপনার মেসেজ সাপোর্ট টিমের কাছে পাঠানো হয়েছে।")
            await state.clear()
        elif cur==UserFlow.proof.state:
            file_id=m.photo[-1].file_id if m.photo else (m.document.file_id if m.document else None)
            if not file_id:
                await m.answer("পেমেন্ট স্ক্রিনশট হিসেবে ছবি বা ডকুমেন্ট পাঠান।"); return
            await state.update_data(proof_file_id=file_id)
            await state.set_state(UserFlow.trx)
            await m.answer("এবার Transaction ID (TRX) পাঠান।")

    @r.message(Command("help"))
    async def help_command(m: Message):
        await m.answer("ব্যবহার শুরু করতে /start দিন। অ্যাডমিন প্যানেলের জন্য /admin ব্যবহার করুন।")

    @r.message(Command("id"))
    async def id_command(m: Message):
        await m.answer(f"আপনার Telegram ID: {m.from_user.id}")

    @r.message(F.text & ~F.text.startswith('/'))
    async def menu(m:Message, state:FSMContext):
        current=await state.get_state()
        if current:
            await handle_state(m,state,current)
            return
        text=m.text
        if text==await db.setting("daily_button","To Days Video"):
            await send_section(m,"daily")
        elif text==await db.setting("top_button","Top Video"):
            await send_section(m,"top")
        elif text==await db.setting("support_button","24/7 Support"):
            await state.set_state(UserFlow.support)
            await m.answer(f"{m.from_user.first_name} জ্বী বলুন আপনার কি সমস্যা। দয়া করে সমস্যাটির কথা সরাসরি বলুন। সমস্যাটি জানাতে চাইলে ছবি, ভিডিও, মেসেজ কিংবা ভয়েস যে কোন কিছু পাঠাতে পারেন।")
        elif text==await db.setting("manage_button","Add Manage"):
            kb=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="বিজ্ঞাপন দিন",callback_data="manage:ad")],
                [InlineKeyboardButton(text="বিজ্ঞাপন দেখবেন না",callback_data="manage:remove")],
                [InlineKeyboardButton(text="পিছনে",callback_data="manage:back")]])
            await m.answer("আপনি কী করতে চান?",reply_markup=kb)
        else:
            await m.answer("মেনু থেকে একটি অপশন নির্বাচন করুন।",reply_markup=await user_menu())

    async def handle_state(m,state,current):
        if current==UserFlow.support.state:
            admins=await db.all("SELECT user_id FROM admins")
            for (aid,) in admins:
                try:
                    f=await m.forward(aid)
                    await db.execute("INSERT OR REPLACE INTO support_messages(admin_id,message_id,user_id) VALUES(?,?,?)",
                                     (aid,f.message_id,m.from_user.id))
                    await m.bot.send_message(aid,f"Support from {m.from_user.full_name} | ID: {m.from_user.id}\nReply directly to the forwarded message to answer.")
                except: pass
            await m.answer("আপনার মেসেজ সাপোর্ট টিমের কাছে পাঠানো হয়েছে।")
            await state.clear()
        elif current==UserFlow.ad_link.state:
            await state.update_data(channel_link=m.text.strip())
            await state.set_state(UserFlow.proof)
            method=await db.setting("payment_type"); number=await db.setting("payment_number")
            data=await state.get_data()
            await m.answer(f"পেমেন্ট করুন:\\nমাধ্যম: {method}\\nনম্বর/অ্যাকাউন্ট: {number}\\nপরিমাণ: ৳{data['amount']}\\nপেমেন্টের স্ক্রিনশট পাঠান।")
        elif current==UserFlow.trx.state:
            d=await state.get_data()
            cur=await db.execute("INSERT INTO requests(user_id,kind,days,amount,channel_link,proof_file_id,trx,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (m.from_user.id,d["kind"],d["days"],d["amount"],d["channel_link"],d["proof_file_id"],m.text or "",datetime.now(timezone.utc).isoformat()))
            rid=cur.lastrowid
            admins=await db.all("SELECT user_id FROM admins")
            for (aid,) in admins:
                try:
                    await m.bot.send_message(aid,f"নতুন পেমেন্ট রিকোয়েস্ট #{rid}\\nUser: {m.from_user.id}\\nType: {d['kind']}\\nDays: {d['days']}\\nAmount: ৳{d['amount']}\\nChannel: {d['channel_link']}\\nTRX: {m.text}")
                    await m.bot.send_photo(aid,d["proof_file_id"])
                    await m.bot.send_message(aid,"সিদ্ধান্ত নিন:",reply_markup=request_review_keyboard(rid))
                except: pass
            await state.clear(); await m.answer("আপনার পেমেন্ট রিকোয়েস্ট অ্যাডমিনের কাছে পাঠানো হয়েছে। যাচাইয়ের জন্য অপেক্ষা করুন।")
        elif current==AdminFlow.welcome.state:
            await db.set_setting("welcome",m.text); await state.clear(); await m.answer("স্বাগতম মেসেজ আপডেট হয়েছে।")
        elif current==AdminFlow.payment_type.state:
            await db.set_setting("payment_type",m.text); await state.set_state(AdminFlow.payment_number); await m.answer("এবার পেমেন্ট নম্বর পাঠান।")
        elif current==AdminFlow.payment_number.state:
            await db.set_setting("payment_number",m.text); await state.clear(); await m.answer("পেমেন্ট সেটিংস সংরক্ষিত।")
        elif current==AdminFlow.button_names.state:
            parts=[x.strip() for x in m.text.splitlines() if x.strip()]
            if len(parts)!=4:
                await m.answer("চারটি লাইনে নাম দিন: To Days Video, Top Video, 24/7 Support, Add Manage-এর নতুন নাম।")
                return
            for key,value in zip(("daily_button","top_button","support_button","manage_button"),parts):
                await db.set_setting(key,value)
            await state.clear(); await m.answer("চারটি বাটনের নাম আপডেট হয়েছে।")
        elif current==AdminFlow.remove_admin.state:
            try:
                uid=int(m.text.strip())
                if uid==owner_id or await db.is_owner(uid): raise ValueError()
                await db.execute("DELETE FROM admins WHERE user_id=? AND is_owner=0",(uid,))
                await m.answer("অ্যাডমিন সরানো হয়েছে (যদি ID-টি অ্যাডমিন তালিকায় থাকে)।")
            except:
                await m.answer("Owner ID সরানো যাবে না। সঠিক অ্যাডমিন Telegram ID দিন।")
            await state.clear()
        elif current==AdminFlow.add_admin.state:
            try:
                uid=int(m.text.strip())
                if uid==owner_id: raise ValueError()
                await db.execute("INSERT OR IGNORE INTO admins(user_id,is_owner) VALUES(?,0)",(uid,))
                await m.answer("অ্যাডমিন যোগ করা হয়েছে।")
            except: await m.answer("সঠিক Telegram numeric ID দিন।")
            await state.clear()
        elif current==AdminFlow.broadcast.state:
            users=await db.all("SELECT id FROM users")
            ok=0
            for (uid,) in users:
                try: await m.copy_to(uid); ok+=1; await asyncio.sleep(.04)
                except: pass
            await state.clear(); await m.answer(f"ব্রডকাস্ট শেষ। পাঠানো হয়েছে: {ok}")
        elif current==AdminFlow.verify_text.state:
            section=(await state.get_data())["section"]
            await db.execute("UPDATE section_meta SET verify_text=? WHERE section=?",(m.text,section))
            await state.update_data(step="count")
            await state.set_state(AdminFlow.channel_count)
            await m.answer("কতটি ভেরিফিকেশন চ্যানেল যুক্ত করবেন? সংখ্যা লিখুন।")
        elif current==AdminFlow.channel_count.state:
            try: n=int(m.text)
            except: n=-1
            if not 0<=n<=20:
                await m.answer("০ থেকে ২০-এর মধ্যে সংখ্যা লিখুন।"); return
            await state.update_data(count=n,added=[])
            if n==0:
                data=await state.get_data(); await finalize_section(m,db,state,data["section"]); return
            await state.set_state(AdminFlow.channels); await m.answer(f"এখন {n}টি চ্যানেলের username বা chat ID একে একে পাঠান।")
        elif current==AdminFlow.channels.state:
            data=await state.get_data(); added=data.get("added",[])
            try:
                chat=await m.bot.get_chat(m.text.strip())
                me=await m.bot.get_me()
                member=await m.bot.get_chat_member(chat.id,me.id)
                if member.status!="administrator":
                    await m.answer("এই চ্যানেলে বটকে Admin করুন, তারপর আবার পাঠান।"); return
                channel_ref = f"@{chat.username}" if getattr(chat, "username", None) else str(chat.id)
                added.append(channel_ref); await state.update_data(added=added)
                if len(added)>=data["count"]:
                    await finalize_section(m,db,state,data["section"])
                else:
                    await m.answer(f"চ্যানেল যাচাই হয়েছে ({len(added)}/{data['count']})। পরের চ্যানেল পাঠান।")
            except Exception:
                await m.answer("চ্যানেল পাওয়া যায়নি বা বটের Admin অনুমতি নেই। username/chat ID আবার পাঠান।")

    async def finalize_section(m,db,state,section):
        await db.execute("DELETE FROM channels WHERE section=?",(section,))
        for ch in (await state.get_data()).get("added",[]):
            await db.execute("INSERT INTO channels(section,chat) VALUES(?,?)",(section,ch))
        await db.bump(section)
        await state.clear()
        await m.answer(f"{'To Days' if section=='daily' else 'Top'} Video সেটআপ সম্পন্ন। নতুন ভার্সনের জন্য সবাইকে আবার ভেরিফিকেশন করতে হবে।")

    @r.message(Command("done"))
    async def done(m:Message,state:FSMContext):
        if not await db.is_admin(m.from_user.id): return
        cur=await state.get_state()
        if cur not in (AdminFlow.daily_videos.state,AdminFlow.top_videos.state): return
        data=await state.get_data()
        section="daily" if cur==AdminFlow.daily_videos.state else "top"
        count=len(await db.videos(section))
        if (section=="daily" and not 1<=count<=20) or (section=="top" and not 2<=count<=50):
            await m.answer("ভিডিও সংখ্যা সীমার মধ্যে নেই। প্রয়োজনীয় ভিডিও যোগ করুন।"); return
        await state.update_data(section=section)
        await state.set_state(AdminFlow.verify_text)
        await m.answer("চ্যানেল ভেরিফিকেশন চালু করবেন? না হলে /skip লিখুন। চালু করলে ভেরিফিকেশন মেসেজ পাঠান।")

    @r.message(Command("skip"))
    async def skip(m:Message,state:FSMContext):
        if not await db.is_admin(m.from_user.id): return
        cur=await state.get_state()
        if cur==AdminFlow.verify_text.state:
            data=await state.get_data(); await db.execute("UPDATE section_meta SET verify_text='' WHERE section=?",(data["section"],))
            await state.update_data(count=0,added=[])
            await finalize_section(m,db,state,data["section"])

    @r.callback_query(F.data.startswith("verify:"))
    async def verify(c:CallbackQuery):
        section=c.data.split(":")[1]
        if await check_channels(c.bot,c.from_user.id,section):
            await db.mark_verified(c.from_user.id,section)
            await c.message.answer("ভেরিফিকেশন সফল হয়েছে।")
            await deliver(c.message,section)
        else:
            await c.answer("সব চ্যানেলে জয়েন করে আবার চেষ্টা করুন।", show_alert=True)
            return
        await c.answer()

    @r.callback_query(F.data.startswith("top:"))
    async def top_choice(c:CallbackQuery):
        action=c.data.split(":")[1]
        if action=="back": await c.message.answer("মূল মেনু",reply_markup=await user_menu())
        elif action=="ref":
            count=await db.referral_count(c.from_user.id)
            me=await c.bot.get_me()
            await c.message.answer(f"আপনার সফল রেফারেল: {count}/3\nআপনার লিংক:\nhttps://t.me/{me.username}?start=ref_{c.from_user.id}")
            if count>=3:
                await db.mark_verified(c.from_user.id,"top"); await deliver(c.message,"top")
        elif action=="channels":
            chans=await db.channels("top")
            if not chans:
                await c.message.answer("এখনো কোনো Top Video verification channel সেট করা হয়নি। ৩টি সফল referral সম্পন্ন করুন।")
            else:
                await c.message.answer((await db.version("top"))[1] or "সব চ্যানেলে জয়েন করুন।",reply_markup=verify_keyboard(chans,"top"))
        await c.answer()

    @r.message(F.reply_to_message)
    async def admin_reply(m:Message):
        if not await db.is_admin(m.from_user.id): return
        # Support forwarding message's origin is resolved from the stored forwarding metadata when possible.
        row=await db.one("SELECT user_id FROM support_messages WHERE admin_id=? AND message_id=?",
                         (m.chat.id,m.reply_to_message.message_id))
        if row:
            try: await m.copy_to(row[0]); await m.answer("রিপ্লাই পাঠানো হয়েছে।")
            except: await m.answer("রিপ্লাই পাঠানো যায়নি।")

    @r.callback_query(F.data.startswith("a:"))
    async def admin_actions(c:CallbackQuery,state:FSMContext):
        if not await db.is_admin(c.from_user.id): await c.answer("অনুমতি নেই",show_alert=True); return
        action=c.data.split(":")[1]
        if action=="back": await c.message.answer("মূল মেনু",reply_markup=await user_menu())
        elif action=="welcome":
            await state.set_state(AdminFlow.welcome); await c.message.answer("নতুন স্বাগতম মেসেজ পাঠান।")
        elif action=="payment":
            await state.set_state(AdminFlow.payment_type); await c.message.answer("পেমেন্ট মাধ্যমের নাম লিখুন (নগদ/বিকাশ/রকেট/Binance)।")
        elif action=="daily":
            await db.execute("DELETE FROM videos WHERE section='daily'")
            await state.set_state(AdminFlow.daily_videos); await c.message.answer("To Days Video-র ১–২০টি ভিডিও পাঠান। শেষ হলে /done লিখুন।")
        elif action=="top":
            await db.execute("DELETE FROM videos WHERE section='top'")
            await state.set_state(AdminFlow.top_videos); await c.message.answer("Top Video-র ২–৫০টি ভিডিও পাঠান। শেষ হলে /done লিখুন।")
        elif action=="stats":
            u=await db.one("SELECT COUNT(*) FROM users"); a=await db.one("SELECT COUNT(*) FROM admins")
            await c.message.answer(f"মোট ব্যবহারকারী: {u[0]}\nমোট অ্যাডমিন: {a[0]}")
        elif action=="admins":
            await c.message.answer("নতুন অ্যাডমিন যোগ করতে Add Admin, সরাতে Remove Admin বেছে নিন।",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Add Admin",callback_data="a:add_admin")],[InlineKeyboardButton(text="Remove Admin",callback_data="a:remove_admin")]]))
        elif action=="add_admin":
            await state.set_state(AdminFlow.add_admin); await c.message.answer("নতুন অ্যাডমিনের Telegram numeric ID পাঠান।")
        elif action=="remove_admin":
            await state.set_state(AdminFlow.remove_admin); await c.message.answer("যে অ্যাডমিনকে সরাতে চান তার Telegram numeric ID পাঠান। Owner সরানো যাবে না।")
        elif action=="buttons":
            await state.set_state(AdminFlow.button_names); await c.message.answer("চারটি নতুন বাটনের নাম আলাদা লাইনে পাঠান: To Days Video, Top Video, 24/7 Support, Add Manage।")
        elif action=="broadcast":
            await state.set_state(AdminFlow.broadcast); await c.message.answer("যে মেসেজ/ছবি/ভিডিও ব্রডকাস্ট করবেন সেটি পাঠান।")
        elif action=="requests":
            rows=await db.all("SELECT id,user_id,kind,days,amount,channel_link,trx FROM requests WHERE status='pending' ORDER BY id DESC LIMIT 20")
            if not rows: await c.message.answer("কোনো pending request নেই।")
            for row in rows:
                rid,uid,kind,days,amount,link,trx=row
                await c.message.answer(f"Request #{rid}\nUser: {uid}\nType: {kind}\nDays: {days}\nAmount: ৳{amount}\nChannel: {link}\nTRX: {trx}",reply_markup=request_review_keyboard(rid))
        await c.answer()

    @r.callback_query(F.data.startswith("manage:"))
    async def manage(c:CallbackQuery):
        action=c.data.split(":")[1]
        if action=="ad": await c.message.answer("বিজ্ঞাপনের প্যাকেজ নির্বাচন করুন।",reply_markup=package_keyboard("ad"))
        elif action=="remove": await c.message.answer("বিজ্ঞাপন সরানোর প্যাকেজ নির্বাচন করুন।",reply_markup=package_keyboard("remove"))
        elif action=="back": await c.message.answer("মূল মেনু",reply_markup=await user_menu())
        await c.answer()

    @r.callback_query(F.data.startswith("ad:") | F.data.startswith("remove:"))
    async def choose_package(c:CallbackQuery,state:FSMContext):
        kind,days,amount=c.data.split(":")
        await state.update_data(kind=kind,days=int(days),amount=int(amount))
        await state.set_state(UserFlow.ad_link)
        await c.message.answer("আপনার চ্যানেলের লিংক পাঠান।")
        await c.answer()

    @r.callback_query(F.data.startswith("req:"))
    async def review(c:CallbackQuery):
        if not await db.is_admin(c.from_user.id): await c.answer("অনুমতি নেই",show_alert=True); return
        _,decision,rid=c.data.split(":"); rid=int(rid)
        row=await db.one("SELECT user_id,kind,days,status FROM requests WHERE id=?",(rid,))
        if not row or row[3]!="pending": await c.answer("এই রিকোয়েস্ট আগে থেকেই প্রসেস করা হয়েছে।",show_alert=True); return
        uid,kind,days,_=row
        if decision=="accept":
            await db.execute("UPDATE requests SET status='accepted' WHERE id=?",(rid,))
            if kind=="remove":
                expiry="lifetime" if days>=36500 else (datetime.now(timezone.utc)+timedelta(days=days)).isoformat()
                await db.execute("INSERT INTO entitlements(user_id,expires_at) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET expires_at=excluded.expires_at",(uid,expiry))
            await c.bot.send_message(uid,"আপনার পেমেন্ট গ্রহণ করা হয়েছে। ধন্যবাদ!")
        else:
            await db.execute("UPDATE requests SET status='rejected' WHERE id=?",(rid,))
            await c.bot.send_message(uid,"আপনার পেমেন্ট রিকোয়েস্ট বাতিল করা হয়েছে। বিস্তারিত জানতে 24/7 Support-এ যোগাযোগ করুন।")
        await c.message.edit_reply_markup(reply_markup=None); await c.answer("সম্পন্ন")

    dp.include_router(r)
