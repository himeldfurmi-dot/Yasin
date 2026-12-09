import os
import logging
from typing import Optional

from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters
)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8350956429") or 8350956429)
ENV_ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
if OWNER_ID:
    ENV_ADMIN_IDS.discard(OWNER_ID)

# Channel usernames or numeric IDs, comma-separated. Example: @channel_one,-1001234567890
CHANNELS = [x.strip() for x in os.getenv("VERIFICATION_CHANNELS", "").split(",") if x.strip()]

DEFAULT_VERIFY = "বট ব্যবহার করতে নিচের দুটি চ্যানেলে জয়েন করুন, তারপর Verify চাপুন।"
DEFAULT_WELCOME = "স্বাগতম! নিচের অপশন থেকে প্রয়োজনীয় সেবা বেছে নিন।"
DEFAULT_SIGNAL_TEXT = "সিগনাল পেতে নিচের লিংকে ক্লিক করুন।"
DEFAULT_SIGNAL_URL = "https://example.com"

# Simple file-backed settings so edits survive restarts.
import json
DATA_FILE = "data.json"
def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "verify_text": DEFAULT_VERIFY,
        "welcome_text": DEFAULT_WELCOME,
        "signal_text": DEFAULT_SIGNAL_TEXT,
        "signal_url": DEFAULT_SIGNAL_URL,
        "channels": CHANNELS,
        "channel_labels": {},
        "managed_admins": [],
    }

data = load_data()
data.setdefault("managed_admins", [])
data.setdefault("channel_labels", {})
data.setdefault("channels", CHANNELS)
def save_data():
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

def current_admin_ids():
    managed = {int(x) for x in data.get("managed_admins", [])}
    return ENV_ADMIN_IDS | managed | ({OWNER_ID} if OWNER_ID else set())

def is_admin(user_id: int) -> bool:
    return user_id in current_admin_ids()

def is_owner(user_id: int) -> bool:
    return bool(OWNER_ID) and user_id == OWNER_ID

def home_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Live Chat Support", callback_data="live_chat"),
         InlineKeyboardButton("📡 Signal", callback_data="signal")]
    ])

def verify_keyboard():
    rows = []
    for i, channel in enumerate(data.get("channels", []), 1):
        label = data.get("channel_labels", {}).get(channel, f"Join Channel {i}")
        url = channel if channel.startswith("https://") else (
            f"https://t.me/{channel.lstrip('@')}" if channel.startswith("@") else None
        )
        if url:
            rows.append([InlineKeyboardButton(f"➕ {label}", url=url)])
        else:
            rows.append([InlineKeyboardButton(f"➕ {label}", callback_data=f"channel_info_{i}")])
    rows.append([InlineKeyboardButton("✅ Verify", callback_data="verify")])
    return InlineKeyboardMarkup(rows)

async def joined_all(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not data.get("channels"):
        return True
    for channel in data["channels"]:
        try:
            member = await context.bot.get_chat_member(chat_id=channel, user_id=user_id)
            if member.status not in ("member", "administrator", "creator"):
                return False
        except Exception as exc:
            log.warning("Could not verify %s: %s", channel, exc)
            return False
    return True

async def show_verification(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = data.get("verify_text", DEFAULT_VERIFY)
    if update.callback_query:
        await update.callback_query.message.reply_text(msg, reply_markup=verify_keyboard())
    else:
        await update.effective_message.reply_text(msg, reply_markup=verify_keyboard())

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # /start_sig and /start?signal can be used as a shortcut, while /start opens the normal flow.
    if context.args and context.args[0].lower() in ("sig", "signal"):
        context.user_data["open_signal_after_verify"] = True
    if not await joined_all(update.effective_user.id, context):
        await show_verification(update, context)
        return
    if context.user_data.pop("open_signal_after_verify", False):
        await send_signal(update, context)
        return
    await update.effective_message.reply_text(
        data.get("welcome_text", DEFAULT_WELCOME), reply_markup=home_keyboard()
    )

async def start_sig(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["open_signal_after_verify"] = True
    if not await joined_all(update.effective_user.id, context):
        await show_verification(update, context)
    else:
        await send_signal(update, context)

async def send_signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = data.get("signal_text", DEFAULT_SIGNAL_TEXT)
    url = data.get("signal_url", DEFAULT_SIGNAL_URL)
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Get Signal", url=url)]]) if url.startswith(("https://", "http://")) else None
    target = update.callback_query.message if update.callback_query else update.effective_message
    await target.reply_text(text, reply_markup=markup)

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if q.data == "verify":
        if await joined_all(uid, context):
            await q.message.reply_text(data.get("welcome_text", DEFAULT_WELCOME), reply_markup=home_keyboard())
        else:
            await q.message.reply_text("এখনো সব চ্যানেলে জয়েন পাওয়া যায়নি। জয়েন করে আবার Verify চাপুন।", reply_markup=verify_keyboard())
    elif q.data == "signal":
        if await joined_all(uid, context):
            await send_signal(update, context)
        else:
            await show_verification(update, context)
    elif q.data == "live_chat":
        if not await joined_all(uid, context):
            await show_verification(update, context)
            return
        context.user_data["awaiting_support"] = True
        await q.message.reply_text("আপনার সমস্যা বা প্রশ্নটি লিখে পাঠান। অ্যাডমিন উত্তর দিলে এই বটেই পাবেন।")
    elif q.data.startswith("channel_info_"):
        await q.message.reply_text("এই চ্যানেলের username/ID ঠিকভাবে সেট করা হয়নি। অ্যাডমিনকে জানান।")

async def user_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    msg = update.effective_message
    if not user or not msg:
        return
    if context.user_data.get("awaiting_support"):
        if not current_admin_ids():
            await msg.reply_text("সাপোর্ট বর্তমানে কনফিগার করা হয়নি।")
            return
        context.user_data["awaiting_support"] = False
        for admin_id in current_admin_ids():
            try:
                await context.bot.send_message(
                    admin_id,
                    f"📩 নতুন Support message\nUser: {user.full_name}\nUsername: @{user.username or 'N/A'}\nTelegram ID: {user.id}\n\n{msg.text or '[non-text message]'}"
                )
                if msg.text:
                    await context.bot.send_message(admin_id, f"Reply format: /reply {user.id} আপনার উত্তর")
                else:
                    await context.bot.forward_message(admin_id, msg.chat_id, msg.message_id)
            except Exception as exc:
                log.warning("Admin delivery failed: %s", exc)
        await msg.reply_text("আপনার মেসেজ সাপোর্ট টিমের কাছে পাঠানো হয়েছে।")
        return
    # Admin reply command is handled separately; ordinary user messages get a helpful prompt.
    await msg.reply_text("মেনু দেখতে /start লিখুন।")

async def reply_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) < 2 or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /reply USER_ID আপনার উত্তর")
        return
    user_id = int(context.args[0])
    answer = " ".join(context.args[1:])
    try:
        await context.bot.send_message(user_id, f"💬 Support reply:\n{answer}")
        await update.effective_message.reply_text("উত্তর পাঠানো হয়েছে।")
    except Exception as exc:
        await update.effective_message.reply_text(f"পাঠানো যায়নি: {exc}")


async def addadmin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner এই কাজ করতে পারবেন।")
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /addadmin TELEGRAM_USER_ID")
        return
    new_id = int(context.args[0])
    if new_id == OWNER_ID:
        await update.effective_message.reply_text("এই ID Permanent Owner; আলাদা করে যোগ করার প্রয়োজন নেই।")
        return
    admins = set(int(x) for x in data.get("managed_admins", []))
    if new_id in admins or new_id in ENV_ADMIN_IDS:
        await update.effective_message.reply_text("এই ইউজার আগে থেকেই অ্যাডমিন।")
        return
    admins.add(new_id)
    data["managed_admins"] = sorted(admins)
    save_data()
    await update.effective_message.reply_text(f"অ্যাডমিন যোগ হয়েছে। ID: {new_id}")

async def removeadmin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner এই কাজ করতে পারবেন।")
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /removeadmin TELEGRAM_USER_ID")
        return
    remove_id = int(context.args[0])
    if remove_id == OWNER_ID:
        await update.effective_message.reply_text("Permanent Owner-কে Remove করা যাবে না।")
        return
    admins = set(int(x) for x in data.get("managed_admins", []))
    if remove_id not in admins:
        if remove_id in ENV_ADMIN_IDS:
            await update.effective_message.reply_text("এই অ্যাডমিন .env-এর ADMIN_IDS থেকে এসেছে। GitHub/Hosting-এর environment variable থেকে ID সরাতে হবে।")
        else:
            await update.effective_message.reply_text("এই ID ম্যানেজ করা অ্যাডমিন তালিকায় নেই।")
        return
    admins.remove(remove_id)
    data["managed_admins"] = sorted(admins)
    save_data()
    await update.effective_message.reply_text(f"অ্যাডমিন Remove করা হয়েছে। ID: {remove_id}")

async def listadmins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner অ্যাডমিন তালিকা দেখতে পারবেন।")
        return
    # Permanent Owner is intentionally omitted from this list.
    admins = sorted(set(int(x) for x in data.get("managed_admins", [])) | ENV_ADMIN_IDS)
    await update.effective_message.reply_text(
        "অতিরিক্ত অ্যাডমিনদের তালিকা (Permanent Owner দেখানো হয় না):\\n" +
        ("\\n".join(str(x) for x in admins) if admins else "এখনো কোনো অতিরিক্ত অ্যাডমিন নেই।")
    )

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("এই কমান্ড শুধু অ্যাডমিনের জন্য।")
        return
    await update.effective_message.reply_text(
        "⚙️ Admin Panel\n\n"
        "/setverify TEXT — ভেরিফিকেশন মেসেজ\n"
        "/setwelcome TEXT — স্বাগত মেসেজ\n"
        "/setsignalurl URL — সিগনাল লিংক\n"
        "/setsignaltext TEXT — সিগনাল লেখ\n"
        "/addchannel @username — চ্যানেল যোগ\n"
        "/removechannel @username — চ্যানেল বাদ\n"
        "/channels — চ্যানেল তালিকা\n"
        "/reply USER_ID TEXT — ইউজারকে উত্তর\n"
        "/addadmin USER_ID — নতুন অ্যাডমিন (শুধু Owner)\n"
        "/removeadmin USER_ID — অ্যাডমিন বাদ (শুধু Owner)\n"
        "/admins — অতিরিক্ত অ্যাডমিন তালিকা (শুধু Owner)\n"
        "/setlabel @username BUTTON_NAME — Join বাটনের নাম"
    )

async def admin_set(update, context, key, usage):
    if not is_admin(update.effective_user.id):
        return
    value = " ".join(context.args).strip()
    if not value:
        await update.effective_message.reply_text(f"ব্যবহার: {usage}")
        return
    data[key] = value
    save_data()
    await update.effective_message.reply_text("সেটিংস সেভ হয়েছে।")

async def setverify(u,c): await admin_set(u,c,"verify_text","/setverify আপনার লেখা")
async def setwelcome(u,c): await admin_set(u,c,"welcome_text","/setwelcome আপনার লেখা")
async def setsignaltext(u,c): await admin_set(u,c,"signal_text","/setsignaltext আপনার লেখা")
async def setsignalurl(u,c): await admin_set(u,c,"signal_url","/setsignalurl https://example.com")

async def addchannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not context.args:
        await update.effective_message.reply_text("ব্যবহার: /addchannel @channelusername")
        return
    ch = context.args[0]
    if ch not in data["channels"]:
        data["channels"].append(ch)
        save_data()
    await update.effective_message.reply_text("চ্যানেল যোগ করা হয়েছে। বটকে ওই চ্যানেলে Admin করুন, যেন সদস্য যাচাই করতে পারে।")

async def removechannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not context.args:
        await update.effective_message.reply_text("ব্যবহার: /removechannel @channelusername")
        return
    ch = context.args[0]
    if ch in data["channels"]:
        data["channels"].remove(ch)
        save_data()
        await update.effective_message.reply_text("চ্যানেল সরানো হয়েছে।")
    else:
        await update.effective_message.reply_text("চ্যানেলটি তালিকায় নেই।")

async def channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    await update.effective_message.reply_text("Verification channels:\n" + ("\n".join(data["channels"]) or "(none)"))

async def setlabel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if len(context.args) < 2:
        await update.effective_message.reply_text("ব্যবহার: /setlabel @channelusername বাটনের_নাম")
        return
    ch, label = context.args[0], " ".join(context.args[1:])
    data["channel_labels"][ch] = label
    save_data()
    await update.effective_message.reply_text("Join বাটনের নাম পরিবর্তন হয়েছে।")

def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN সেট করা নেই। .env ফাইলে BotFather token দিন।")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("start_sig", start_sig))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("reply", reply_user))
    app.add_handler(CommandHandler("addadmin", addadmin))
    app.add_handler(CommandHandler("removeadmin", removeadmin))
    app.add_handler(CommandHandler("admins", listadmins))
    app.add_handler(CommandHandler("setverify", setverify))
    app.add_handler(CommandHandler("setwelcome", setwelcome))
    app.add_handler(CommandHandler("setsignaltext", setsignaltext))
    app.add_handler(CommandHandler("setsignalurl", setsignalurl))
    app.add_handler(CommandHandler("addchannel", addchannel))
    app.add_handler(CommandHandler("removechannel", removechannel))
    app.add_handler(CommandHandler("channels", channels))
    app.add_handler(CommandHandler("setlabel", setlabel))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, user_message))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
