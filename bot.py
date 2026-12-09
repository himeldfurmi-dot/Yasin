import os
import json
import logging
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters
)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8350956429") or 8350956429)
ENV_ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
ENV_ADMIN_IDS.discard(OWNER_ID)
DATA_FILE = os.getenv("DATA_FILE", "data.json")

DEFAULTS = {
    "channels": [],
    "verify_text": "বট ব্যবহার করতে নিচের সব চ্যানেলে Join করুন। Join সম্পন্ন হলে Verify চাপুন।",
    "welcome_text": "স্বাগতম! আমাদের বট ব্যবহার করার জন্য ধন্যবাদ।",
    "signal_text": "নিচের বাটনে ক্লিক করে Signal নিন।",
    "signal_url": "https://example.com",
    "labels": {
        "verify": "✅ Verify",
        "join_prefix": "➕ Join",
        "signal": "📡 Signal",
        "support": "💬 Live Support",
        "start_signal": "🚀 START SIGNAL"
    },
    "managed_admins": [],
    "support_map": {}
}

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO
)
log = logging.getLogger("trader_himel_bot")


def load_data():
    data = {}
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            log.exception("Could not read data.json; starting with defaults.")
    merged = DEFAULTS.copy()
    merged.update(data)
    merged["labels"] = {**DEFAULTS["labels"], **data.get("labels", {})}
    merged.setdefault("channels", [])
    merged.setdefault("managed_admins", [])
    merged.setdefault("support_map", {})
    return merged


data = load_data()


def save_data():
    temp = DATA_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, DATA_FILE)


def admin_ids():
    return ENV_ADMIN_IDS | {int(x) for x in data.get("managed_admins", [])} | {OWNER_ID}


def is_owner(user_id):
    return user_id == OWNER_ID


def is_admin(user_id):
    return user_id in admin_ids()


def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(data["labels"]["signal"], callback_data="user_signal"),
         InlineKeyboardButton(data["labels"]["support"], callback_data="user_support")]
    ])


def admin_keyboard():
    return ReplyKeyboardMarkup([
        ["🔐 Verify Button", "📢 Channel Manage"],
        ["📝 Verification Message", "🎉 Welcome Message"],
        ["📡 Signal Settings", "🎨 Button Settings"],
        ["👮 Admin Management", "🔙 Close Admin Panel"]
    ], resize_keyboard=True)


def admin_management_keyboard():
    return ReplyKeyboardMarkup([
        ["➕ Add Admin", "➖ Remove Admin"],
        ["📋 Admin List", "🔙 Back to Admin Panel"]
    ], resize_keyboard=True)


def channel_keyboard():
    rows = []
    for index, channel in enumerate(data.get("channels", []), start=1):
        rows.append([InlineKeyboardButton(f"➖ Remove {index}: {channel['title']}", callback_data=f"remove_channel:{index-1}")])
    rows.append([InlineKeyboardButton("➕ Add Channel", callback_data="admin_add_channel")])
    rows.append([InlineKeyboardButton("🔙 Back", callback_data="admin_back")])
    return InlineKeyboardMarkup(rows)


def verify_keyboard():
    rows = []
    for i, channel in enumerate(data.get("channels", []), start=1):
        rows.append([InlineKeyboardButton(
            f"{data['labels']['join_prefix']} {channel['title']}",
            url=channel["join_url"]
        )])
    rows.append([InlineKeyboardButton(data["labels"]["verify"], callback_data="verify_membership")])
    return InlineKeyboardMarkup(rows)


async def is_joined_everywhere(user_id, context):
    for channel in data.get("channels", []):
        try:
            member = await context.bot.get_chat_member(channel["chat_id"], user_id)
            if member.status in ("left", "kicked"):
                return False
            if member.status == "restricted" and not getattr(member, "is_member", False):
                return False
        except Exception as exc:
            log.warning("Membership check failed for %s: %s", channel.get("chat_id"), exc)
            return False
    return True


async def send_verification(update, context, edit=False):
    text = data["verify_text"]
    if not data.get("channels"):
        target = update.effective_message
        await target.reply_text("এখনো কোনো Verification Channel যোগ করা হয়নি। অ্যাডমিনের সাথে যোগাযোগ করুন।")
        return
    if edit and update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=verify_keyboard())
    else:
        await update.effective_message.reply_text(text, reply_markup=verify_keyboard())


async def send_welcome(message):
    await message.reply_text(data["welcome_text"], reply_markup=main_keyboard())


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("support_mode", None)
    if await is_joined_everywhere(update.effective_user.id, context):
        await send_welcome(update.effective_message)
    else:
        await send_verification(update, context)


async def start_signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["open_signal_after_verify"] = True
    if await is_joined_everywhere(update.effective_user.id, context):
        await send_signal(update.effective_message)
    else:
        await send_verification(update, context)


async def send_signal(message):
    url = data.get("signal_url", "")
    if not url.startswith(("https://", "http://")):
        await message.reply_text("Signal Link এখনো সঠিকভাবে সেট করা হয়নি।")
        return
    markup = InlineKeyboardMarkup([[
        InlineKeyboardButton(data["labels"]["start_signal"], url=url)
    ]])
    await message.reply_text(data["signal_text"], reply_markup=markup)


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if q.data == "verify_membership":
        if await is_joined_everywhere(uid, context):
            await send_welcome(q.message)
        else:
            await q.message.reply_text(
                "সব চ্যানেলে Join সম্পন্ন হয়নি। Join করে আবার Verify চাপুন।",
                reply_markup=verify_keyboard()
            )
    elif q.data == "user_signal":
        if not await is_joined_everywhere(uid, context):
            await send_verification(update, context, edit=True)
        else:
            await send_signal(q.message)
    elif q.data == "user_support":
        if not await is_joined_everywhere(uid, context):
            await send_verification(update, context, edit=True)
            return
        context.user_data["support_mode"] = True
        await q.message.reply_text("আপনার মেসেজ বা ছবি পাঠান। সেটি সরাসরি সাপোর্ট অ্যাডমিনদের কাছে যাবে।")
    elif q.data == "admin_add_channel":
        if not is_admin(uid):
            return
        context.user_data["admin_state"] = "add_channel"
        await q.message.reply_text(
            "চ্যানেল যোগ করতে এই ফরম্যাটে পাঠান:\n"
            "@channelusername | https://t.me/channelusername\n\n"
            "প্রাইভেট চ্যানেলের ক্ষেত্রে invite link দিন।"
        )
    elif q.data.startswith("remove_channel:"):
        if not is_admin(uid):
            return
        index = int(q.data.split(":")[1])
        if 0 <= index < len(data["channels"]):
            removed = data["channels"].pop(index)
            save_data()
            await q.message.reply_text(f"চ্যানেল Remove করা হয়েছে: {removed['title']}")
        await q.message.reply_text("Verification Channel Manage:", reply_markup=channel_keyboard())
    elif q.data == "admin_back":
        if is_admin(uid):
            await q.message.reply_text("⚙️ Admin Panel", reply_markup=admin_keyboard())


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("এই কমান্ড শুধু অ্যাডমিনদের জন্য।")
        return
    context.user_data.pop("admin_state", None)
    await update.effective_message.reply_text("🛠 Admin Panel", reply_markup=admin_keyboard())


async def handle_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user_id = update.effective_user.id
    if not is_admin(user_id):
        return False

    # Reply to a forwarded support message: copy the admin's reply back to the original user.
    if msg.reply_to_message:
        key = f"{user_id}:{msg.reply_to_message.message_id}"
        target_user = data["support_map"].get(key)
        if target_user:
            try:
                await context.bot.copy_message(
                    chat_id=int(target_user),
                    from_chat_id=msg.chat_id,
                    message_id=msg.message_id
                )
                await msg.reply_text("✅ আপনার উত্তর ইউজারের কাছে পাঠানো হয়েছে।")
            except Exception as exc:
                await msg.reply_text(f"উত্তর পাঠানো যায়নি: {exc}")
            return True

    state = context.user_data.get("admin_state")
    if not state:
        return False

    value = (msg.text or msg.caption or "").strip()
    if state == "set_verify_text":
        data["verify_text"] = value
        await msg.reply_text("✅ Verification Message আপডেট হয়েছে।")
    elif state == "set_welcome_text":
        data["welcome_text"] = value
        await msg.reply_text("✅ Welcome Message আপডেট হয়েছে।")
    elif state == "set_signal_text":
        data["signal_text"] = value
        await msg.reply_text("✅ Signal-এর উপরের লেখা আপডেট হয়েছে।")
    elif state == "set_signal_url":
        if not value.startswith(("https://", "http://")):
            await msg.reply_text("সঠিক https:// অথবা http:// লিংক দিন।")
            return True
        data["signal_url"] = value
        await msg.reply_text("✅ START SIGNAL লিংক আপডেট হয়েছে।")
    elif state.startswith("set_label:"):
        key = state.split(":", 1)[1]
        data["labels"][key] = value
        await msg.reply_text("✅ বাটনের লেখা আপডেট হয়েছে।")
    elif state == "add_channel":
        parts = [p.strip() for p in value.split("|", 1)]
        if len(parts) != 2 or not parts[1].startswith(("https://t.me/", "http://t.me/")):
            await msg.reply_text("ফরম্যাট ঠিক হয়নি। আবার পাঠান:\n@channelusername | https://t.me/channelusername")
            return True
        identifier, join_url = parts
        if not identifier.startswith("@") and not identifier.startswith("-100"):
            await msg.reply_text("চ্যানেলের username @ দিয়ে অথবা numeric -100 ID দিয়ে দিন।")
            return True
        if identifier.startswith("@"):
            chat_id = identifier
            title = identifier
        else:
            chat_id = identifier
            title = identifier
        data["channels"].append({"chat_id": chat_id, "join_url": join_url, "title": title})
        await msg.reply_text("✅ Verification Channel যোগ হয়েছে। বটকে চ্যানেলে Admin করুন।")
    elif state == "add_admin":
        if not is_owner(user_id):
            await msg.reply_text("শুধু Permanent Owner Admin যোগ করতে পারবেন।")
            return True
        if not value.isdigit():
            await msg.reply_text("শুধু Telegram Numeric User ID পাঠান।")
            return True
        new_id = int(value)
        if new_id == OWNER_ID:
            await msg.reply_text("এই ID Permanent Owner।")
            return True
        admins = set(int(x) for x in data["managed_admins"])
        admins.add(new_id)
        data["managed_admins"] = sorted(admins)
        await msg.reply_text(f"✅ Admin যোগ হয়েছে: {new_id}")
    elif state == "remove_admin":
        if not is_owner(user_id):
            await msg.reply_text("শুধু Permanent Owner Admin Remove করতে পারবেন।")
            return True
        if not value.isdigit():
            await msg.reply_text("শুধু Telegram Numeric User ID পাঠান।")
            return True
        remove_id = int(value)
        if remove_id == OWNER_ID:
            await msg.reply_text("Permanent Owner-কে Remove করা যাবে না।")
            return True
        admins = set(int(x) for x in data["managed_admins"])
        if remove_id not in admins:
            await msg.reply_text("এই ID managed admin list-এ নেই।")
            return True
        admins.remove(remove_id)
        data["managed_admins"] = sorted(admins)
        await msg.reply_text(f"✅ Admin Remove হয়েছে: {remove_id}")
    else:
        await msg.reply_text("এই সেটিংটি পাওয়া যায়নি।")
    save_data()
    context.user_data.pop("admin_state", None)
    return True


async def user_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user:
        return

    if is_admin(user.id):
        if await handle_admin_reply(update, context):
            return
        text = (msg.text or "").strip()
        if text == "🔐 Verify Button":
            context.user_data["admin_state"] = "set_label:verify"
            await msg.reply_text("Verify বাটনের নতুন লেখা পাঠান।")
        elif text == "📢 Channel Manage":
            await msg.reply_text("Verification Channel Manage:", reply_markup=channel_keyboard())
        elif text == "📝 Verification Message":
            context.user_data["admin_state"] = "set_verify_text"
            await msg.reply_text("নতুন Verification Message পাঠান।")
        elif text == "🎉 Welcome Message":
            context.user_data["admin_state"] = "set_welcome_text"
            await msg.reply_text("নতুন Welcome Message পাঠান।")
        elif text == "📡 Signal Settings":
            await msg.reply_text(
                "Signal Settings:\n/set_signal_text দিয়ে লেখা পরিবর্তন করুন\n/set_signal_url দিয়ে লিংক পরিবর্তন করুন"
            )
        elif text == "🎨 Button Settings":
            context.user_data["admin_state"] = "choose_button_label"
            await msg.reply_text(
                "কোন বাটনের লেখা পরিবর্তন করবেন? কমান্ড ব্যবহার করুন:\n"
                "/label_signal, /label_support, /label_start_signal, /label_join"
            )
        elif text == "👮 Admin Management":
            if not is_owner(user.id):
                await msg.reply_text("শুধু Permanent Owner Admin Management ব্যবহার করতে পারবেন।")
            else:
                await msg.reply_text("Admin Management", reply_markup=admin_management_keyboard())
        elif text == "➕ Add Admin":
            if is_owner(user.id):
                context.user_data["admin_state"] = "add_admin"
                await msg.reply_text("নতুন অ্যাডমিনের Telegram Numeric User ID পাঠান।")
        elif text == "➖ Remove Admin":
            if is_owner(user.id):
                context.user_data["admin_state"] = "remove_admin"
                await msg.reply_text("যে অ্যাডমিনকে বাদ দিতে চান তার Telegram Numeric User ID পাঠান।")
        elif text == "📋 Admin List":
            if is_owner(user.id):
                ids = sorted(set(int(x) for x in data["managed_admins"]) | ENV_ADMIN_IDS)
                await msg.reply_text(
                    "অতিরিক্ত অ্যাডমিন (Permanent Owner দেখানো হয় না):\n" +
                    ("\n".join(map(str, ids)) if ids else "কোনো অতিরিক্ত অ্যাডমিন নেই।")
                )
        elif text in ("🔙 Back to Admin Panel", "🔙 Close Admin Panel"):
            context.user_data.pop("admin_state", None)
            await msg.reply_text("Admin Panel", reply_markup=admin_keyboard())
        elif context.user_data.get("admin_state") == "choose_button_label":
            await msg.reply_text("সেটিংস কমান্ড থেকে বাটনের লেখা পরিবর্তন করুন।")
        return

    if context.user_data.get("support_mode"):
        if not admin_ids():
            await msg.reply_text("সাপোর্ট অ্যাডমিন সেট করা নেই।")
            return
        delivered = 0
        for admin_id in admin_ids():
            try:
                forwarded = await context.bot.forward_message(
                    chat_id=admin_id,
                    from_chat_id=msg.chat_id,
                    message_id=msg.message_id
                )
                data["support_map"][f"{admin_id}:{forwarded.message_id}"] = user.id
                delivered += 1
            except Exception:
                log.exception("Could not forward support message to admin %s", admin_id)
        save_data()
        if delivered:
            await msg.reply_text("✅ আপনার মেসেজ সাপোর্ট টিমের কাছে পাঠানো হয়েছে।")
        else:
            await msg.reply_text("সাপোর্ট মেসেজ পাঠানো যায়নি। অ্যাডমিনকে জানান।")
        return

    await msg.reply_text("বটের মেনু দেখতে /start লিখুন।")


async def set_signal_text(update, context):
    if not is_admin(update.effective_user.id):
        return
    context.user_data["admin_state"] = "set_signal_text"
    await update.effective_message.reply_text("Signal বাটনের উপরের নতুন লেখা পাঠান।")


async def set_signal_url(update, context):
    if not is_admin(update.effective_user.id):
        return
    context.user_data["admin_state"] = "set_signal_url"
    await update.effective_message.reply_text("START SIGNAL বাটনের নতুন URL পাঠান।")


async def set_label(update, context, key):
    if not is_admin(update.effective_user.id):
        return
    context.user_data["admin_state"] = f"set_label:{key}"
    await update.effective_message.reply_text("বাটনের নতুন লেখা পাঠান।")


async def label_signal(u, c): await set_label(u, c, "signal")
async def label_support(u, c): await set_label(u, c, "support")
async def label_start_signal(u, c): await set_label(u, c, "start_signal")
async def label_join(u, c): await set_label(u, c, "join_prefix")


async def add_channel_cmd(update, context):
    if not is_admin(update.effective_user.id):
        return
    context.user_data["admin_state"] = "add_channel"
    await update.effective_message.reply_text("@channelusername | https://t.me/channelusername")


async def remove_channel_cmd(update, context):
    if not is_admin(update.effective_user.id):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /removechannel INDEX")
        return
    index = int(context.args[0]) - 1
    if 0 <= index < len(data["channels"]):
        removed = data["channels"].pop(index)
        save_data()
        await update.effective_message.reply_text(f"চ্যানেল Remove হয়েছে: {removed['title']}")
    else:
        await update.effective_message.reply_text("ভুল Channel Index।")


async def list_channels(update, context):
    if not is_admin(update.effective_user.id):
        return
    if not data["channels"]:
        await update.effective_message.reply_text("কোনো Verification Channel নেই।")
        return
    lines = [f"{i}. {c['title']} — {c['join_url']}" for i, c in enumerate(data["channels"], 1)]
    await update.effective_message.reply_text("\n".join(lines))


async def addadmin_cmd(update, context):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner পারবেন।")
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /addadmin USER_ID")
        return
    uid = int(context.args[0])
    if uid == OWNER_ID:
        await update.effective_message.reply_text("এটি Permanent Owner ID।")
        return
    data["managed_admins"] = sorted(set(data["managed_admins"]) | {uid})
    save_data()
    await update.effective_message.reply_text(f"Admin যোগ হয়েছে: {uid}")


async def removeadmin_cmd(update, context):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner পারবেন।")
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /removeadmin USER_ID")
        return
    uid = int(context.args[0])
    if uid == OWNER_ID:
        await update.effective_message.reply_text("Permanent Owner Remove করা যাবে না।")
        return
    if uid not in data["managed_admins"]:
        await update.effective_message.reply_text("এই ID managed admin list-এ নেই।")
        return
    data["managed_admins"].remove(uid)
    save_data()
    await update.effective_message.reply_text(f"Admin Remove হয়েছে: {uid}")


async def admins_cmd(update, context):
    if not is_owner(update.effective_user.id):
        return
    ids = sorted(set(data["managed_admins"]) | ENV_ADMIN_IDS)
    await update.effective_message.reply_text(
        "অতিরিক্ত অ্যাডমিন (Owner গোপন):\n" + ("\n".join(map(str, ids)) if ids else "কেউ নেই।")
    )


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN সেট করা নেই। .env ফাইলে BotFather token দিন।")
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("start_sig", start_signal))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("set_signal_text", set_signal_text))
    app.add_handler(CommandHandler("set_signal_url", set_signal_url))
    app.add_handler(CommandHandler("label_signal", label_signal))
    app.add_handler(CommandHandler("label_support", label_support))
    app.add_handler(CommandHandler("label_start_signal", label_start_signal))
    app.add_handler(CommandHandler("label_join", label_join))
    app.add_handler(CommandHandler("addchannel", add_channel_cmd))
    app.add_handler(CommandHandler("removechannel", remove_channel_cmd))
    app.add_handler(CommandHandler("channels", list_channels))
    app.add_handler(CommandHandler("addadmin", addadmin_cmd))
    app.add_handler(CommandHandler("removeadmin", removeadmin_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, user_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
