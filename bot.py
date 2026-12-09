"""
TRADER HIMEL Telegram Bot
=========================
Complete Admin Panel upgrade (inline-keyboard based).

Compatible with: python-telegram-bot >=21.6,<22.0 and Python 3.10+.
All settings are persisted in DATA_FILE (default: data.json).
"""
import asyncio
import copy
import json
import logging
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

load_dotenv()

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("trader_himel_bot")

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
TOKEN = os.getenv("BOT_TOKEN", "").strip()

# The owner is permanent and can NOT be changed through environment variables.
OWNER_ID = 8350956429
_env_owner = os.getenv("OWNER_ID", "").strip()
if _env_owner and _env_owner != str(OWNER_ID):
    log.warning("OWNER_ID in the environment is ignored: the Permanent Owner ID is fixed.")

ENV_ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
ENV_ADMIN_IDS.discard(OWNER_ID)

DATA_FILE = os.getenv("DATA_FILE", "data.json")

# Telegram supports coloured buttons through the official `style` field.
# Set BUTTON_STYLES=false to disable it (e.g. if a custom proxy rejects the field).
BUTTON_STYLES_ENABLED = os.getenv("BUTTON_STYLES", "true").strip().lower() not in ("0", "false", "no", "off")

SCHEMA_VERSION = 2
MAX_SUPPORT_MAP = 20000          # keeps data.json from growing forever
BROADCAST_DELAY = 0.05           # ~20 msgs/sec, below Telegram's ~30 msgs/sec limit
MAX_LABEL_LEN = 60
MAX_TEXT_LEN = 3800

COLORS = ("default", "blue", "green", "red")
COLOR_STYLE = {"default": None, "blue": "primary", "green": "success", "red": "danger"}
COLOR_LABEL = {
    "default": "⚪ Default",
    "blue": "🔵 Blue",
    "green": "🟢 Green",
    "red": "🔴 Red",
}

DEFAULTS = {
    "schema": SCHEMA_VERSION,
    "channels": [],
    "next_channel_id": 1,
    "verify_text": "বট ব্যবহার করতে নিচের সব চ্যানেলে Join করুন। Join সম্পন্ন হলে Verify চাপুন।",
    "welcome_text": "স্বাগতম! আমাদের বট ব্যবহার করার জন্য ধন্যবাদ।",
    "signal_text": "নিচের বাটনে ক্লিক করে Signal নিন।",
    "signal_url": "https://example.com",
    "signal_color": "default",
    "labels": {
        "verify": "✅ Verify",
        "join_prefix": "➕ Join",
        "signal": "📡 Signal",
        "support": "💬 Live Support",
        "start_signal": "🚀 START SIGNAL",
    },
    "managed_admins": [],
    "support_map": {},
    "users": {},
    "stats": {"support_messages": 0, "broadcasts": 0, "last_broadcast": None},
}


# --------------------------------------------------------------------------
# Persistent storage + migration
# --------------------------------------------------------------------------
def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_chat_id(value):
    """Numeric ids stored as strings become ints; @usernames stay strings."""
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def _read_raw(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            return raw
        raise ValueError("data file root is not an object")
    except Exception:
        log.exception("Could not read %s. The broken file is kept as a backup.", path)
        try:
            os.replace(path, f"{path}.corrupt-{int(time.time())}")
        except OSError:
            log.exception("Could not back up the corrupt data file.")
        return {}


def migrate(raw):
    """Merge stored data into the current schema (safe for old data.json files)."""
    d = copy.deepcopy(DEFAULTS)

    for key, value in raw.items():
        if key in ("labels", "stats", "channels", "managed_admins", "support_map", "users"):
            continue
        d[key] = value

    labels = raw.get("labels")
    if isinstance(labels, dict):
        d["labels"].update({k: v for k, v in labels.items() if isinstance(v, str) and v.strip()})

    stats = raw.get("stats")
    if isinstance(stats, dict):
        d["stats"].update(stats)

    for key in ("verify_text", "welcome_text", "signal_text", "signal_url"):
        if not isinstance(d.get(key), str) or not d[key].strip():
            d[key] = DEFAULTS[key]
    if d.get("signal_color") not in COLORS:
        d["signal_color"] = "default"

    # Channels: add stable ids, button_text and colour to legacy entries.
    channels = []
    used_ids = set()
    old_channels = raw.get("channels") if isinstance(raw.get("channels"), list) else []
    for ch in old_channels:
        if not isinstance(ch, dict) or "chat_id" not in ch or not ch.get("join_url"):
            continue
        cid = ch.get("id")
        if not isinstance(cid, int) or cid in used_ids or cid < 1:
            cid = None
        else:
            used_ids.add(cid)
        channels.append({
            "id": cid,
            "chat_id": _normalize_chat_id(ch["chat_id"]),
            "title": str(ch.get("title") or ch["chat_id"]),
            "join_url": str(ch["join_url"]),
            "button_text": str(ch.get("button_text") or ""),
            "color": ch.get("color") if ch.get("color") in COLORS else "default",
        })
    try:
        next_id = int(raw.get("next_channel_id") or 1)
    except (TypeError, ValueError):
        next_id = 1
    next_id = max(next_id, (max(used_ids) + 1) if used_ids else 1)
    for ch in channels:
        if ch["id"] is None:
            ch["id"] = next_id
            next_id += 1
    d["channels"] = channels
    d["next_channel_id"] = next_id

    # Admins
    admins = []
    for x in raw.get("managed_admins", []) if isinstance(raw.get("managed_admins"), list) else []:
        try:
            xi = int(x)
        except (TypeError, ValueError):
            continue
        if xi != OWNER_ID and xi not in admins:
            admins.append(xi)
    d["managed_admins"] = sorted(admins)

    # Support reply mapping
    support_map = {}
    if isinstance(raw.get("support_map"), dict):
        for k, v in raw["support_map"].items():
            try:
                support_map[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
    d["support_map"] = support_map

    # Users (new): keep stored ones, seed from the old support history.
    users = {}
    if isinstance(raw.get("users"), dict):
        for k, v in raw["users"].items():
            if str(k).lstrip("-").isdigit() and isinstance(v, dict):
                users[str(k)] = v
    for uid in set(support_map.values()):
        users.setdefault(str(uid), {"first_seen": None, "verified": True, "migrated": True})
    d["users"] = users

    d["schema"] = SCHEMA_VERSION
    return d


def load_data():
    raw = _read_raw(DATA_FILE)
    if raw and raw.get("schema") != SCHEMA_VERSION:
        try:
            shutil.copyfile(DATA_FILE, f"{DATA_FILE}.bak-before-v{SCHEMA_VERSION}")
            log.info("Old data file backed up before migration.")
        except OSError:
            log.exception("Could not back up the old data file.")
    return migrate(raw)


data = load_data()


def save_data():
    directory = os.path.dirname(os.path.abspath(DATA_FILE))
    os.makedirs(directory, exist_ok=True)
    temp = DATA_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, DATA_FILE)


# --------------------------------------------------------------------------
# Permissions
# --------------------------------------------------------------------------
def managed_admin_ids():
    return {int(x) for x in data.get("managed_admins", [])}


def admin_ids():
    return ENV_ADMIN_IDS | managed_admin_ids() | {OWNER_ID}


def is_owner(user_id):
    return user_id == OWNER_ID


def is_admin(user_id):
    return user_id in admin_ids()


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def btn(text, *, callback_data=None, url=None, color="default"):
    """Create an inline button; optionally with Telegram's official button style."""
    style = COLOR_STYLE.get(color)
    if style and BUTTON_STYLES_ENABLED:
        return InlineKeyboardButton(text, callback_data=callback_data, url=url, api_kwargs={"style": style})
    return InlineKeyboardButton(text, callback_data=callback_data, url=url)


def kb(rows):
    return InlineKeyboardMarkup(rows)


def back_kb(callback, label="🔙 Back"):
    return kb([[btn(label, callback_data=callback)]])


def short(text, limit=300):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "…"


async def send(context, chat_id, text, **kwargs):
    return await context.bot.send_message(chat_id=chat_id, text=text, **kwargs)


async def render(context, chat_id, message_id, text, markup=None):
    """Edit the given message in place; fall back to a new message if editing is impossible."""
    if message_id:
        try:
            await context.bot.edit_message_text(
                text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup
            )
            return message_id
        except BadRequest as exc:
            if "not modified" in str(exc).lower():
                return message_id
            log.info("Edit failed (%s); sending a new message instead.", exc)
        except TelegramError:
            log.exception("Edit failed; sending a new message instead.")
    msg = await send(context, chat_id, text, reply_markup=markup)
    return msg.message_id


def find_channel(cid):
    for ch in data["channels"]:
        if ch["id"] == cid:
            return ch
    return None


def channel_button_label(ch):
    return ch.get("button_text") or f"{data['labels']['join_prefix']} {ch['title']}"


def valid_http_url(value):
    if len(value) > 2000 or any(c.isspace() for c in value):
        return False
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


# --------------------------------------------------------------------------
# User tracking
# --------------------------------------------------------------------------
def register_user(user, chat):
    if not user or user.is_bot or not chat or chat.type != "private":
        return
    key = str(user.id)
    rec = data["users"].get(key)
    changed = False
    if rec is None:
        data["users"][key] = {
            "first_seen": now_iso(),
            "name": (user.full_name or "")[:64],
            "username": user.username or "",
            "verified": False,
        }
        changed = True
    else:
        if rec.get("blocked"):
            rec["blocked"] = False
            changed = True
        if rec.get("first_seen") is None and not rec.get("migrated"):
            rec["first_seen"] = now_iso()
            changed = True
    if changed:
        save_data()


def mark_verified(user_id):
    rec = data["users"].setdefault(str(user_id), {"first_seen": now_iso(), "verified": False})
    if not rec.get("verified"):
        rec["verified"] = True
        rec["verified_at"] = now_iso()
        save_data()


async def track_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Runs before every other handler (group -1). Never blocks other handlers."""
    if update.message or update.callback_query:
        try:
            register_user(update.effective_user, update.effective_chat)
        except Exception:
            log.exception("User tracking failed.")


async def my_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Remember users who block / unblock the bot."""
    cmu = update.my_chat_member
    if not cmu or cmu.chat.type != "private":
        return
    rec = data["users"].get(str(cmu.chat.id))
    if rec is None:
        return
    blocked = cmu.new_chat_member.status in ("kicked", "left")
    if bool(rec.get("blocked")) != blocked:
        rec["blocked"] = blocked
        save_data()


# --------------------------------------------------------------------------
# User side: verification, welcome, signal, support
# --------------------------------------------------------------------------
def main_keyboard():
    return kb([[
        btn(data["labels"]["signal"], callback_data="user_signal", color=data["signal_color"]),
        btn(data["labels"]["support"], callback_data="user_support"),
    ]])


def verify_keyboard():
    rows = []
    for ch in data["channels"]:
        rows.append([btn(channel_button_label(ch), url=ch["join_url"], color=ch.get("color", "default"))])
    rows.append([btn(data["labels"]["verify"], callback_data="verify_membership")])
    return kb(rows)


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


async def send_verification(context, chat_id):
    if not data.get("channels"):
        await send(context, chat_id, "এখনো কোনো Verification Channel যোগ করা হয়নি। অ্যাডমিনের সাথে যোগাযোগ করুন।")
        return
    await send(context, chat_id, data["verify_text"], reply_markup=verify_keyboard())


async def send_welcome(context, chat_id):
    await send(context, chat_id, data["welcome_text"], reply_markup=main_keyboard())


async def send_signal(context, chat_id):
    url = data.get("signal_url", "")
    if not url.startswith(("https://", "http://")):
        await send(context, chat_id, "Signal Link এখনো সঠিকভাবে সেট করা হয়নি।")
        return
    markup = kb([[btn(data["labels"]["start_signal"], url=url, color=data["signal_color"])]])
    await send(context, chat_id, data["signal_text"], reply_markup=markup)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("support_mode", None)
    context.user_data.pop("open_signal_after_verify", None)
    context.user_data.pop("admin_state", None)
    context.user_data.pop("bc_draft", None)
    chat_id = update.effective_chat.id
    if await is_joined_everywhere(update.effective_user.id, context):
        mark_verified(update.effective_user.id)
        await send_welcome(context, chat_id)
    else:
        await send_verification(context, chat_id)


async def start_signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if await is_joined_everywhere(update.effective_user.id, context):
        mark_verified(update.effective_user.id)
        await send_signal(context, chat_id)
    else:
        context.user_data["open_signal_after_verify"] = True
        await send_verification(context, chat_id)


async def handle_user_callback(update, context):
    q = update.callback_query
    uid = q.from_user.id
    chat_id = uid
    if q.data == "verify_membership":
        if await is_joined_everywhere(uid, context):
            mark_verified(uid)
            await send_welcome(context, chat_id)
            if context.user_data.pop("open_signal_after_verify", None):
                await send_signal(context, chat_id)
        else:
            await send(
                context, chat_id,
                "সব চ্যানেলে Join সম্পন্ন হয়নি। Join করে আবার Verify চাপুন।",
                reply_markup=verify_keyboard(),
            )
    elif q.data == "user_signal":
        if not await is_joined_everywhere(uid, context):
            await send_verification(context, chat_id)
        else:
            await send_signal(context, chat_id)
    elif q.data == "user_support":
        if not await is_joined_everywhere(uid, context):
            await send_verification(context, chat_id)
            return
        context.user_data["support_mode"] = True
        await send(context, chat_id, "আপনার মেসেজ বা ছবি পাঠান। সেটি সরাসরি সাপোর্ট অ্যাডমিনদের কাছে যাবে।")


async def forward_support_message(update, context):
    msg = update.effective_message
    user = update.effective_user
    if not admin_ids():
        await msg.reply_text("সাপোর্ট অ্যাডমিন সেট করা নেই।")
        return
    delivered = 0
    for admin_id in admin_ids():
        try:
            forwarded = await context.bot.forward_message(
                chat_id=admin_id, from_chat_id=msg.chat_id, message_id=msg.message_id
            )
            data["support_map"][f"{admin_id}:{forwarded.message_id}"] = user.id
            delivered += 1
        except Exception:
            log.exception("Could not forward support message to admin %s", admin_id)
    # keep the mapping bounded (dicts keep insertion order)
    overflow = len(data["support_map"]) - MAX_SUPPORT_MAP
    if overflow > 0:
        for key in list(data["support_map"])[:overflow]:
            del data["support_map"][key]
    if delivered:
        data["stats"]["support_messages"] = int(data["stats"].get("support_messages", 0)) + 1
    save_data()
    if delivered:
        await msg.reply_text("✅ আপনার মেসেজ সাপোর্ট টিমের কাছে পাঠানো হয়েছে।")
    else:
        await msg.reply_text("সাপোর্ট মেসেজ পাঠানো যায়নি। অ্যাডমিনকে জানান।")


# --------------------------------------------------------------------------
# Admin: menus
# --------------------------------------------------------------------------
def main_menu():
    text = "🛠 Admin Panel\n\nনিচের মেনু থেকে একটি অপশন বেছে নিন।"
    markup = kb([
        [btn("🔐 Verify Button", callback_data="a:verify")],
        [btn("📢 Verification Channel Manage", callback_data="a:ch")],
        [btn("📝 Verification Message", callback_data="a:vmsg"),
         btn("🎉 Welcome Message", callback_data="a:wmsg")],
        [btn("📡 Signal Settings", callback_data="a:sig")],
        [btn("📨 Broadcast", callback_data="a:bc")],
        [btn("👮 Admin Management", callback_data="a:adm")],
        [btn("📊 Bot Statistics", callback_data="a:stats")],
        [btn("❌ Close Admin Panel", callback_data="a:close")],
    ])
    return text, markup


async def channel_status(context, ch):
    try:
        me = await asyncio.wait_for(context.bot.get_chat_member(ch["chat_id"], context.bot.id), timeout=10)
        if me.status in ("administrator", "creator"):
            return "✅ Active"
        return "⚠️ Bot is not admin"
    except Exception:
        return "❌ No access"


async def channels_menu(context):
    channels = data["channels"]
    if not channels:
        text = "📢 Verification Channels\n\nএখনো কোনো Channel যোগ করা হয়নি।"
        return text, kb([[btn("➕ Add Channel", callback_data="ch:add")],
                         [btn("🔙 Back", callback_data="a:main")]])
    statuses = await asyncio.gather(*(channel_status(context, ch) for ch in channels))
    lines = ["📢 Verification Channels\n"]
    rows = []
    for i, (ch, status) in enumerate(zip(channels, statuses), start=1):
        lines.append(f"{i}. {ch['title']} — {status}")
        rows.append([btn(f"{ch['title']} • {status}", callback_data=f"ch:s:{ch['id']}")])
    lines.append("\nসেটিংস দেখতে একটি Channel বেছে নিন।")
    rows.append([btn("➕ Add Channel", callback_data="ch:add")])
    rows.append([btn("🔙 Back", callback_data="a:main")])
    return "\n".join(lines), kb(rows)


async def channel_menu(context, ch):
    status = await channel_status(context, ch)
    text = (
        f"⚙️ Channel Settings\n\n"
        f"নাম: {ch['title']}\n"
        f"Chat ID: {ch['chat_id']}\n"
        f"Join Link: {ch['join_url']}\n"
        f"Status: {status}\n"
        f"Button Text: {channel_button_label(ch)}\n"
        f"Button Color: {COLOR_LABEL[ch.get('color', 'default')]}"
    )
    markup = kb([
        [btn("✏️ Change Button Text", callback_data=f"ch:t:{ch['id']}")],
        [btn("🎨 Button Color", callback_data=f"ch:c:{ch['id']}")],
        [btn("🗑 Delete Channel", callback_data=f"ch:d:{ch['id']}")],
        [btn("🔙 Back", callback_data="a:ch")],
    ])
    return text, markup


COLOR_NOTE = (
    "ℹ️ Telegram অফিসিয়ালি বাটনের জন্য শুধু ৪টি স্টাইল সাপোর্ট করে: 🔵 Blue, 🟢 Green, 🔴 Red এবং ⚪ Default। "
    "যেকোনো কাস্টম রঙ (যেমন hex code) দেওয়া সম্ভব নয়। রঙ দেখতে ইউজারের Telegram অ্যাপ আপডেটেড হতে হবে; "
    "পুরোনো অ্যাপে বাটন ডিফল্ট রঙেই দেখাবে।"
)


def color_menu(current, cb_prefix, back_cb):
    """cb_prefix e.g. 'ch:cs:3' or 'sg:cs' -> callback '<prefix>:<color>'"""
    note = COLOR_NOTE
    if not BUTTON_STYLES_ENABLED:
        note += "\n\n⚠️ এই বটে BUTTON_STYLES=false সেট করা আছে, তাই রঙ এখন প্রয়োগ হবে না।"
    row1 = [btn(("✅ " if current == c else "") + COLOR_LABEL[c].split(" ", 1)[1],
                callback_data=f"{cb_prefix}:{c}", color=c) for c in COLORS]
    markup = kb([row1[:2], row1[2:], [btn("🔙 Back", callback_data=back_cb)]])
    return f"🎨 Button Color\n\nবর্তমান: {COLOR_LABEL[current]}\n\n{note}", markup


def signal_menu():
    labels = data["labels"]
    text = (
        "📡 Signal Settings\n\n"
        f"Signal Button: {labels['signal']}\n"
        f"START SIGNAL Button: {labels['start_signal']}\n"
        f"Button Color: {COLOR_LABEL[data['signal_color']]}\n"
        f"START SIGNAL URL: {data['signal_url']}\n"
        f"Signal Message: {short(data['signal_text'], 200)}"
    )
    markup = kb([
        [btn("✏️ Change Signal Button Text", callback_data="sg:label")],
        [btn("🎨 Signal Button Color", callback_data="sg:color")],
        [btn("📝 Change Signal Message", callback_data="sg:msg")],
        [btn("🔗 Change START SIGNAL URL", callback_data="sg:url")],
        [btn("🚀 Change START SIGNAL Button Text", callback_data="sg:slabel")],
        [btn("🔙 Back", callback_data="a:main")],
    ])
    return text, markup


def admin_mgmt_menu():
    text = "👮 Admin Management\n\n(শুধু Permanent Owner এই মেনু ব্যবহার করতে পারেন)"
    markup = kb([
        [btn("➕ Add Admin", callback_data="am:add")],
        [btn("➖ Remove Admin", callback_data="am:rm")],
        [btn("📋 Admin List", callback_data="am:list")],
        [btn("🔙 Back", callback_data="a:main")],
    ])
    return text, markup


def stats_text():
    users = data["users"].values()
    total = len(data["users"])
    verified = sum(1 for u in users if u.get("verified"))
    blocked = sum(1 for u in users if u.get("blocked"))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    new24 = 0
    for u in users:
        fs = u.get("first_seen")
        if not fs:
            continue
        try:
            if datetime.fromisoformat(fs) >= cutoff:
                new24 += 1
        except ValueError:
            continue
    st = data["stats"]
    lines = [
        "📊 Bot Statistics\n",
        f"👥 Total Bot Users: {total}",
        f"✅ Verified Users: {verified}",
        f"🚫 Blocked the bot (জানা): {blocked}",
        f"🆕 নতুন ইউজার (গত ২৪ ঘণ্টা): {new24}",
        f"📢 Verification Channels: {len(data['channels'])}",
        f"👮 Managed Admins: {len(data['managed_admins'])}",
    ]
    if ENV_ADMIN_IDS:
        lines.append(f"🔧 ENV Admins (ADMIN_IDS): {len(ENV_ADMIN_IDS)}")
    lines.append(f"💬 Support Messages পাওয়া গেছে: {int(st.get('support_messages', 0))}")
    lines.append(f"📨 মোট Broadcast: {int(st.get('broadcasts', 0))}")
    lb = st.get("last_broadcast")
    if lb:
        lines.append(
            f"\nশেষ Broadcast ({lb.get('at', '?')}):\n"
            f"সফল {lb.get('sent', 0)} / মোট {lb.get('total', 0)}, ব্যর্থ {lb.get('failed', 0)}"
            f"{' (বাতিল করা হয়েছিল)' if lb.get('cancelled') else ''}"
        )
    lines.append(
        "\nℹ️ ইউজার সংখ্যা শুধু সেই ইউজারদের, যারা এই আপডেটের পর বটের সাথে ইন্টারঅ্যাক্ট করেছে "
        "অথবা আগের Support ইতিহাসে আছে।"
    )
    return "\n".join(lines)


def admin_list_text():
    managed = sorted(managed_admin_ids())
    env_only = sorted(ENV_ADMIN_IDS - set(managed))
    lines = ["📋 অতিরিক্ত অ্যাডমিন (Permanent Owner দেখানো হয় না)\n"]
    if not managed and not env_only:
        lines.append("কোনো অতিরিক্ত অ্যাডমিন নেই।")
    for uid in managed:
        lines.append(str(uid))
    for uid in env_only:
        lines.append(f"{uid}  (ADMIN_IDS env থেকে)")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Admin: pending-input prompts
# --------------------------------------------------------------------------
def begin_state(context, act, **extra):
    state = {"act": act}
    state.update(extra)
    context.user_data["admin_state"] = state
    return state


def prompt_for(state):
    """Return (text, back_callback) for a pending state."""
    act = state["act"]
    labels = data["labels"]
    if act == "verify_label":
        return (f"🔐 Verify Button\n\nবর্তমান লেখা: {labels['verify']}\n\n"
                "ইউজারের Verify বাটনের জন্য নতুন লেখা পাঠান।\nউদাহরণ: ✅ VERIFY NOW", "a:main")
    if act == "verify_msg":
        return (f"📝 Verification Message\n\nবর্তমান মেসেজ:\n{short(data['verify_text'])}\n\n"
                "নতুন Verification Message পাঠান। এটি ইউজারের Join Button-গুলোর উপরে দেখাবে।", "a:main")
    if act == "welcome_msg":
        return (f"🎉 Welcome Message\n\nবর্তমান মেসেজ:\n{short(data['welcome_text'])}\n\n"
                "নতুন Welcome Message পাঠান। Verification সম্পন্ন হলে ইউজার এটি দেখবে।", "a:main")
    if act == "sg_label":
        return (f"✏️ Signal Button Text\n\nবর্তমান লেখা: {labels['signal']}\n\nSignal বাটনের নতুন লেখা পাঠান।", "a:sig")
    if act == "sg_slabel":
        return (f"🚀 START SIGNAL Button Text\n\nবর্তমান লেখা: {labels['start_signal']}\n\n"
                "START SIGNAL বাটনের নতুন লেখা পাঠান।", "a:sig")
    if act == "sg_msg":
        return (f"📝 Signal Message\n\nবর্তমান মেসেজ:\n{short(data['signal_text'])}\n\n"
                "নতুন Signal Message পাঠান। এটি Signal Button-এর উপরে দেখাবে।", "a:sig")
    if act == "sg_url":
        return (f"🔗 START SIGNAL URL\n\nবর্তমান URL: {data['signal_url']}\n\n"
                "নতুন URL পাঠান (https:// বা http:// দিয়ে শুরু)।", "a:sig")
    if act == "ch_text":
        ch = find_channel(state.get("cid"))
        current = channel_button_label(ch) if ch else "-"
        return (f"✏️ Channel Button Text\n\nবর্তমান লেখা: {current}\n\n"
                "এই Channel-এর Join বাটনের নতুন লেখা পাঠান।", f"ch:s:{state.get('cid')}")
    if act == "ch_add":
        return ("➕ Add Channel\n\nএই ফরম্যাটে পাঠান:\n@channelusername | https://t.me/channelusername\n\n"
                "প্রাইভেট চ্যানেলের জন্য:\n-1001234567890 | https://t.me/+invitecode\n\n"
                "⚠️ বটকে আগে ওই Channel-এর Admin বানাতে হবে।", "a:ch")
    if act == "add_admin":
        return ("➕ Add Admin\n\nনতুন অ্যাডমিনের Telegram Numeric User ID পাঠান।\n"
                "(নতুন অ্যাডমিনকে অন্তত একবার বটে /start দিতে হবে, নইলে সে সাপোর্ট মেসেজ পাবে না।)", "a:adm")
    if act == "bc_compose":
        return ("📨 Broadcast\n\nযে মেসেজটি সবাইকে পাঠাতে চান সেটি পাঠান — Text, Photo, Video, Document ইত্যাদি "
                "Telegram-এর সমর্থিত যেকোনো মেসেজ। পাঠানোর আগে আপনি প্রিভিউ দেখে নিশ্চিত করতে পারবেন।", "a:main")
    return ("এই সেটিংটি পাওয়া যায়নি।", "a:main")


async def ask(context, chat_id, mid, act, **extra):
    state = begin_state(context, act, **extra)
    text, back = prompt_for(state)
    await render(context, chat_id, mid, text, back_kb(back))


# --------------------------------------------------------------------------
# Admin: callback router
# --------------------------------------------------------------------------
ADMIN_PREFIXES = {"a", "ch", "sg", "am", "bc"}
USER_CALLBACKS = {"verify_membership", "user_signal", "user_support"}
OUTDATED = "এই মেনুটি পুরোনো হয়ে গেছে। /admin চেপে নতুন প্যানেল খুলুন।"


async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    d = q.data or ""
    if d in USER_CALLBACKS:
        await q.answer()
        await handle_user_callback(update, context)
    elif d.split(":", 1)[0] in ADMIN_PREFIXES:
        await handle_admin_callback(update, context)
    else:  # e.g. buttons from the previous bot version
        await q.answer(OUTDATED, show_alert=True)


async def handle_admin_callback(update, context):
    q = update.callback_query
    uid = q.from_user.id
    d = q.data
    parts = d.split(":")
    ns = parts[0]

    # --- permission checks (every single action) ---
    if not is_admin(uid):
        await q.answer("⛔ আপনার অনুমতি নেই।", show_alert=True)
        return
    if (ns == "am" or d == "a:adm") and not is_owner(uid):
        await q.answer("⛔ শুধু Permanent Owner এই অপশন ব্যবহার করতে পারেন।", show_alert=True)
        return
    if q.message is None:
        await q.answer(OUTDATED, show_alert=True)
        return

    await q.answer()
    # Any menu button cancels whatever input was pending.
    context.user_data.pop("admin_state", None)
    if d not in ("bc:cancel",) and not d.startswith("bc:go:"):
        pass
    chat_id = uid
    mid = q.message.message_id

    try:
        if ns == "a":
            await admin_main_actions(context, chat_id, mid, parts)
        elif ns == "ch":
            await admin_channel_actions(context, chat_id, mid, parts)
        elif ns == "sg":
            await admin_signal_actions(context, chat_id, mid, parts)
        elif ns == "am":
            await admin_mgmt_actions(context, chat_id, mid, parts, uid)
        elif ns == "bc":
            await admin_broadcast_actions(context, chat_id, mid, parts, uid)
    except TelegramError:
        log.exception("Admin callback failed: %s", d)
        await send(context, chat_id, "⚠️ একটি সমস্যা হয়েছে। /admin দিয়ে আবার চেষ্টা করুন।")


async def admin_main_actions(context, chat_id, mid, parts):
    action = parts[1] if len(parts) > 1 else ""
    if action == "main":
        context.user_data.pop("bc_draft", None)
        text, markup = main_menu()
        await render(context, chat_id, mid, text, markup)
    elif action == "verify":
        await ask(context, chat_id, mid, "verify_label")
    elif action == "ch":
        text, markup = await channels_menu(context)
        await render(context, chat_id, mid, text, markup)
    elif action == "vmsg":
        await ask(context, chat_id, mid, "verify_msg")
    elif action == "wmsg":
        await ask(context, chat_id, mid, "welcome_msg")
    elif action == "sig":
        text, markup = signal_menu()
        await render(context, chat_id, mid, text, markup)
    elif action == "bc":
        running = context.application.bot_data.get("broadcast")
        if running and running.get("running"):
            await render(context, chat_id, mid,
                         "⏳ একটি Broadcast এখন চলছে। শেষ হওয়া বা বাতিল হওয়া পর্যন্ত অপেক্ষা করুন।",
                         kb([[btn("🛑 Cancel Broadcast", callback_data="bc:cancel")],
                             [btn("🔙 Back", callback_data="a:main")]]))
        else:
            await ask(context, chat_id, mid, "bc_compose")
    elif action == "adm":
        text, markup = admin_mgmt_menu()
        await render(context, chat_id, mid, text, markup)
    elif action == "stats":
        await render(context, chat_id, mid, stats_text(), back_kb("a:main"))
    elif action == "close":
        context.user_data.pop("bc_draft", None)
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid)
        except TelegramError:
            await render(context, chat_id, mid, "✅ Admin Panel বন্ধ করা হয়েছে। আবার খুলতে /admin লিখুন।", None)
    else:
        await render(context, chat_id, mid, OUTDATED, back_kb("a:main"))


async def admin_channel_actions(context, chat_id, mid, parts):
    action = parts[1] if len(parts) > 1 else ""

    if action == "add":
        await ask(context, chat_id, mid, "ch_add")
        return

    try:
        cid = int(parts[2])
    except (IndexError, ValueError):
        text, markup = await channels_menu(context)
        await render(context, chat_id, mid, text, markup)
        return

    ch = find_channel(cid)
    if ch is None:
        text, markup = await channels_menu(context)
        await render(context, chat_id, mid, "⚠️ ওই Channel আর নেই (হয়তো আগেই Delete হয়েছে)।\n\n" + text, markup)
        return

    if action == "s":
        text, markup = await channel_menu(context, ch)
        await render(context, chat_id, mid, text, markup)
    elif action == "t":
        await ask(context, chat_id, mid, "ch_text", cid=cid)
    elif action == "c":
        text, markup = color_menu(ch.get("color", "default"), f"ch:cs:{cid}", f"ch:s:{cid}")
        await render(context, chat_id, mid, text, markup)
    elif action == "cs":
        color = parts[3] if len(parts) > 3 else ""
        if color in COLORS:
            ch["color"] = color
            save_data()
        text, markup = color_menu(ch.get("color", "default"), f"ch:cs:{cid}", f"ch:s:{cid}")
        await render(context, chat_id, mid, "✅ রঙ সংরক্ষিত হয়েছে।\n\n" + text, markup)
    elif action == "d":
        await render(
            context, chat_id, mid,
            f"🗑 Delete Channel\n\n\"{ch['title']}\" Channel মুছে ফেলবেন? শুধু এই Channel মুছবে, অন্য Channel ও তাদের সেটিংস ঠিক থাকবে।",
            kb([[btn("✅ হ্যাঁ, Delete করুন", callback_data=f"ch:dy:{cid}")],
                [btn("🔙 না, ফিরে যান", callback_data=f"ch:s:{cid}")]]),
        )
    elif action == "dy":
        data["channels"] = [c for c in data["channels"] if c["id"] != cid]
        save_data()
        text, markup = await channels_menu(context)
        await render(context, chat_id, mid, f"✅ Channel Delete হয়েছে: {ch['title']}\n\n" + text, markup)


async def admin_signal_actions(context, chat_id, mid, parts):
    action = parts[1] if len(parts) > 1 else ""
    if action == "label":
        await ask(context, chat_id, mid, "sg_label")
    elif action == "slabel":
        await ask(context, chat_id, mid, "sg_slabel")
    elif action == "msg":
        await ask(context, chat_id, mid, "sg_msg")
    elif action == "url":
        await ask(context, chat_id, mid, "sg_url")
    elif action == "color":
        text, markup = color_menu(data["signal_color"], "sg:cs", "a:sig")
        await render(context, chat_id, mid, text, markup)
    elif action == "cs":
        color = parts[2] if len(parts) > 2 else ""
        if color in COLORS:
            data["signal_color"] = color
            save_data()
        text, markup = color_menu(data["signal_color"], "sg:cs", "a:sig")
        await render(context, chat_id, mid, "✅ রঙ সংরক্ষিত হয়েছে (Signal ও START SIGNAL বাটন)।\n\n" + text, markup)
    else:
        text, markup = signal_menu()
        await render(context, chat_id, mid, text, markup)


async def admin_mgmt_actions(context, chat_id, mid, parts, uid):
    if not is_owner(uid):  # defence in depth
        return
    action = parts[1] if len(parts) > 1 else ""
    if action == "add":
        await ask(context, chat_id, mid, "add_admin")
    elif action == "list":
        await render(context, chat_id, mid, admin_list_text(), back_kb("a:adm"))
    elif action == "rm":
        if len(parts) == 2:
            admins = sorted(managed_admin_ids())
            if not admins:
                text = "➖ Remove Admin\n\nমুছে ফেলার মতো কোনো অতিরিক্ত অ্যাডমিন নেই।"
                if ENV_ADMIN_IDS:
                    text += "\n(ADMIN_IDS env-এর অ্যাডমিন env থেকেই বাদ দিতে হবে।)"
                await render(context, chat_id, mid, text, back_kb("a:adm"))
                return
            rows = [[btn(f"➖ {a}", callback_data=f"am:rm:{a}")] for a in admins]
            rows.append([btn("🔙 Back", callback_data="a:adm")])
            await render(context, chat_id, mid, "➖ Remove Admin\n\nযাকে বাদ দিতে চান তার ID-তে ট্যাপ করুন।", kb(rows))
        else:
            target = parts[2]
            if not target.isdigit() or int(target) not in managed_admin_ids():
                await render(context, chat_id, mid, "⚠️ এই ID managed admin list-এ নেই।", back_kb("a:adm"))
                return
            await render(
                context, chat_id, mid,
                f"{target} কে Admin থেকে বাদ দেবেন?",
                kb([[btn("✅ হ্যাঁ, Remove করুন", callback_data=f"am:rmy:{target}")],
                    [btn("🔙 না, ফিরে যান", callback_data="am:rm")]]),
            )
    elif action == "rmy":
        target = parts[2] if len(parts) > 2 else ""
        if not target.isdigit():
            await render(context, chat_id, mid, OUTDATED, back_kb("a:adm"))
            return
        target_id = int(target)
        if target_id == OWNER_ID:
            await render(context, chat_id, mid, "Permanent Owner-কে Remove করা যাবে না।", back_kb("a:adm"))
            return
        if target_id not in managed_admin_ids():
            await render(context, chat_id, mid, "⚠️ এই ID managed admin list-এ নেই।", back_kb("a:adm"))
            return
        data["managed_admins"] = sorted(managed_admin_ids() - {target_id})
        save_data()
        await render(context, chat_id, mid, f"✅ Admin Remove হয়েছে: {target_id}", back_kb("a:adm"))


# --------------------------------------------------------------------------
# Broadcast
# --------------------------------------------------------------------------
def _retry_seconds(exc):
    ra = exc.retry_after
    return ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)


async def copy_to_user(bot, uid, src_chat, src_msg):
    """Returns 'ok', 'blocked' or 'failed'. Never raises."""
    for _ in range(3):
        try:
            await bot.copy_message(chat_id=uid, from_chat_id=src_chat, message_id=src_msg)
            return "ok"
        except RetryAfter as exc:
            await asyncio.sleep(_retry_seconds(exc) + 1)
        except Forbidden:
            return "blocked"
        except BadRequest:
            return "failed"
        except (TimedOut, NetworkError):
            await asyncio.sleep(2)
        except TelegramError:
            return "failed"
        except Exception:
            log.exception("Unexpected broadcast error for %s", uid)
            return "failed"
    return "failed"


def _progress_text(total, done, sent, blocked, failed):
    return (
        "📨 Broadcast চলছে...\n\n"
        f"মোট: {total}\nপাঠানো হয়েছে: {sent}\nব্যর্থ: {blocked + failed} (Blocked: {blocked}, অন্যান্য: {failed})\n"
        f"অগ্রগতি: {done}/{total}"
    )


async def run_broadcast(context, state, chat_id, mid, src_chat, src_msg, targets):
    bot = context.bot
    total = len(targets)
    sent = blocked = failed = done = 0
    cancel_markup = kb([[btn("🛑 Cancel Broadcast", callback_data="bc:cancel")]])
    last_edit = 0.0
    try:
        for uid in targets:
            if state["cancel"].is_set():
                break
            result = await copy_to_user(bot, uid, src_chat, src_msg)
            rec = data["users"].get(str(uid))
            if result == "ok":
                sent += 1
                if rec and rec.get("blocked"):
                    rec["blocked"] = False
            elif result == "blocked":
                blocked += 1
                if rec is not None:
                    rec["blocked"] = True
            else:
                failed += 1
            done += 1
            now = time.monotonic()
            if now - last_edit >= 3:
                last_edit = now
                try:
                    await bot.edit_message_text(
                        text=_progress_text(total, done, sent, blocked, failed),
                        chat_id=chat_id, message_id=mid, reply_markup=cancel_markup,
                    )
                except TelegramError:
                    pass
            await asyncio.sleep(BROADCAST_DELAY)
    except Exception:
        log.exception("Broadcast crashed")
    finally:
        cancelled = state["cancel"].is_set()
        data["stats"]["broadcasts"] = int(data["stats"].get("broadcasts", 0)) + 1
        data["stats"]["last_broadcast"] = {
            "at": now_iso(), "total": total, "sent": sent,
            "failed": blocked + failed, "cancelled": cancelled,
        }
        try:
            save_data()
        except Exception:
            log.exception("Could not save broadcast statistics")
        state["running"] = False
        title = "🛑 Broadcast বাতিল করা হয়েছে" if cancelled else "✅ Broadcast সম্পন্ন"
        summary = (
            f"{title}\n\nমোট টার্গেট: {total}\nপ্রসেস করা হয়েছে: {done}\n"
            f"✅ সফল: {sent}\n❌ ব্যর্থ: {blocked + failed}\n"
            f"   • Bot Block/Deactivated: {blocked}\n   • অন্যান্য কারণ: {failed}"
        )
        try:
            await bot.edit_message_text(text=summary, chat_id=chat_id, message_id=mid,
                                        reply_markup=back_kb("a:main", "🔙 Admin Panel"))
        except TelegramError:
            try:
                await bot.send_message(chat_id=chat_id, text=summary,
                                       reply_markup=back_kb("a:main", "🔙 Admin Panel"))
            except TelegramError:
                log.exception("Could not deliver broadcast summary")


async def admin_broadcast_actions(context, chat_id, mid, parts, uid):
    action = parts[1] if len(parts) > 1 else ""
    app_data = context.application.bot_data

    if action == "cancel":
        st = app_data.get("broadcast")
        if st and st.get("running"):
            st["cancel"].set()
        else:
            await render(context, chat_id, mid, "এখন কোনো Broadcast চলছে না।", back_kb("a:main"))
        return

    if action == "no":
        context.user_data.pop("bc_draft", None)
        text, markup = main_menu()
        await render(context, chat_id, mid, text, markup)
        return

    if action == "go":
        draft = context.user_data.get("bc_draft")
        token = parts[2] if len(parts) > 2 else ""
        if not draft or str(draft["msg_id"]) != token:
            await render(context, chat_id, mid, "⚠️ এই Broadcast ড্রাফটটি আর বৈধ নেই। আবার শুরু করুন।", back_kb("a:main"))
            return
        st = app_data.get("broadcast")
        if st and st.get("running"):
            await render(context, chat_id, mid, "⏳ আরেকটি Broadcast এখন চলছে।", back_kb("a:main"))
            return
        targets = [int(u) for u in data["users"].keys()]
        if not targets:
            await render(context, chat_id, mid, "⚠️ কোনো ইউজার পাওয়া যায়নি।", back_kb("a:main"))
            return
        context.user_data.pop("bc_draft", None)
        state = {"running": True, "cancel": asyncio.Event()}
        app_data["broadcast"] = state
        await render(context, chat_id, mid, _progress_text(len(targets), 0, 0, 0, 0),
                     kb([[btn("🛑 Cancel Broadcast", callback_data="bc:cancel")]]))
        context.application.create_task(
            run_broadcast(context, state, chat_id, mid, draft["chat_id"], draft["msg_id"], targets),
            name="broadcast",
        )


# --------------------------------------------------------------------------
# Admin: text input handling
# --------------------------------------------------------------------------
CH_USERNAME_RE = re.compile(r"^@[A-Za-z][A-Za-z0-9_]{3,31}$")
CH_ID_RE = re.compile(r"^-100\d{6,}$")
JOIN_URL_RE = re.compile(r"^https?://(t|telegram)\.me/\S+$", re.IGNORECASE)


async def add_channel_from_text(context, value):
    """Returns (ok, message)."""
    parts = [p.strip() for p in value.split("|", 1)]
    if len(parts) != 2 or not JOIN_URL_RE.match(parts[1]):
        return False, "ফরম্যাট ঠিক হয়নি। আবার পাঠান:\n@channelusername | https://t.me/channelusername"
    ident, join_url = parts
    if CH_USERNAME_RE.match(ident):
        target = ident
    elif CH_ID_RE.match(ident):
        target = int(ident)
    else:
        return False, "চ্যানেলের username @ দিয়ে অথবা numeric -100... ID দিয়ে দিন।"

    try:
        chat = await context.bot.get_chat(target)
    except TelegramError as exc:
        return False, f"❌ Channel পাওয়া যায়নি অথবা বটের অ্যাক্সেস নেই ({exc})।\nবটকে Channel-এ যোগ করে Admin বানান, তারপর আবার পাঠান।"
    if chat.type not in ("channel", "supergroup", "group"):
        return False, "❌ এটি Channel/Group নয়।"
    try:
        me = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError as exc:
        return False, f"❌ বটের Channel Access যাচাই করা যায়নি ({exc})।"
    if me.status not in ("administrator", "creator"):
        return False, "❌ বট এই Channel-এর Admin নয়। আগে বটকে Admin বানান, তারপর আবার পাঠান।"

    username = (getattr(chat, "username", None) or "").lower()
    for existing in data["channels"]:
        ex = str(existing["chat_id"]).lower()
        if ex == str(chat.id) or (username and ex == f"@{username}"):
            return False, "⚠️ এই Channel আগে থেকেই যোগ করা আছে।"

    cid = int(data["next_channel_id"])
    data["next_channel_id"] = cid + 1
    data["channels"].append({
        "id": cid,
        "chat_id": chat.id,
        "title": chat.title or str(ident),
        "join_url": join_url,
        "button_text": "",
        "color": "default",
    })
    save_data()
    return True, f"✅ Verification Channel যোগ হয়েছে: {chat.title or ident}"


async def handle_admin_input(update, context):
    """Handle a pending admin state. Returns True if the message was consumed."""
    state = context.user_data.get("admin_state")
    if not state:
        return False
    msg = update.effective_message
    uid = update.effective_user.id
    chat_id = update.effective_chat.id

    if not is_admin(uid):  # permission revoked while a state was pending
        context.user_data.pop("admin_state", None)
        return False

    act = state.get("act")

    # ---- broadcast draft: accepts any message type ----
    if act == "bc_compose":
        context.user_data.pop("admin_state", None)
        try:
            await context.bot.copy_message(chat_id=chat_id, from_chat_id=msg.chat_id, message_id=msg.message_id)
        except TelegramError as exc:
            await msg.reply_text(f"❌ এই ধরনের মেসেজ Broadcast করা যাবে না ({exc})। অন্য মেসেজ পাঠান।",
                                 reply_markup=back_kb("a:main"))
            begin_state(context, "bc_compose")
            return True
        context.user_data["bc_draft"] = {"chat_id": msg.chat_id, "msg_id": msg.message_id}
        count = len(data["users"])
        await send(
            context, chat_id,
            f"👆 এটাই প্রিভিউ। মেসেজটি {count} জন ইউজারকে পাঠানো হবে। নিশ্চিত?",
            reply_markup=kb([
                [btn("✅ Send Now", callback_data=f"bc:go:{msg.message_id}")],
                [btn("❌ Cancel", callback_data="bc:no")],
            ]),
        )
        return True

    # ---- everything else is plain text ----
    value = (msg.text or msg.caption or "").strip()
    _, back = prompt_for(state)
    if not value:
        await msg.reply_text("⚠️ শুধু টেক্সট পাঠান।", reply_markup=back_kb(back))
        return True

    async def fail(text):
        await msg.reply_text(text, reply_markup=back_kb(back))
        return True

    async def done(text, back_cb, label="🔙 Back"):
        context.user_data.pop("admin_state", None)
        await msg.reply_text(text, reply_markup=back_kb(back_cb, label))
        return True

    if act in ("verify_label", "sg_label", "sg_slabel", "ch_text"):
        if len(value) > MAX_LABEL_LEN or "\n" in value:
            return await fail(f"⚠️ বাটনের লেখা এক লাইনে এবং সর্বোচ্চ {MAX_LABEL_LEN} অক্ষরের মধ্যে হতে হবে।")
        if act == "verify_label":
            data["labels"]["verify"] = value
            save_data()
            return await done(f"✅ Verify Button-এর লেখা আপডেট হয়েছে: {value}", "a:main")
        if act == "sg_label":
            data["labels"]["signal"] = value
            save_data()
            return await done(f"✅ Signal Button-এর লেখা আপডেট হয়েছে: {value}", "a:sig")
        if act == "sg_slabel":
            data["labels"]["start_signal"] = value
            save_data()
            return await done(f"✅ START SIGNAL Button-এর লেখা আপডেট হয়েছে: {value}", "a:sig")
        ch = find_channel(state.get("cid"))
        if ch is None:
            return await done("⚠️ Channel পাওয়া যায়নি (হয়তো Delete হয়েছে)।", "a:ch")
        ch["button_text"] = value
        save_data()
        return await done(f"✅ Channel Button-এর লেখা আপডেট হয়েছে: {value}", f"ch:s:{ch['id']}")

    if act in ("verify_msg", "welcome_msg", "sg_msg"):
        if len(value) > MAX_TEXT_LEN:
            return await fail(f"⚠️ মেসেজ সর্বোচ্চ {MAX_TEXT_LEN} অক্ষরের হতে পারবে।")
        if act == "verify_msg":
            data["verify_text"] = value
            save_data()
            return await done("✅ Verification Message আপডেট হয়েছে।", "a:main")
        if act == "welcome_msg":
            data["welcome_text"] = value
            save_data()
            return await done("✅ Welcome Message আপডেট হয়েছে।", "a:main")
        data["signal_text"] = value
        save_data()
        return await done("✅ Signal Message আপডেট হয়েছে।", "a:sig")

    if act == "sg_url":
        if not valid_http_url(value):
            return await fail("⚠️ সঠিক https:// অথবা http:// লিংক দিন।")
        data["signal_url"] = value
        save_data()
        return await done("✅ START SIGNAL URL আপডেট হয়েছে।", "a:sig")

    if act == "ch_add":
        ok, text = await add_channel_from_text(context, value)
        if not ok:
            return await fail(text)
        return await done(text, "a:ch")

    if act == "add_admin":
        if not is_owner(uid):
            context.user_data.pop("admin_state", None)
            await msg.reply_text("⛔ শুধু Permanent Owner Admin যোগ করতে পারেন।")
            return True
        if not value.isdigit():
            return await fail("⚠️ শুধু Telegram Numeric User ID পাঠান।")
        new_id = int(value)
        if new_id == OWNER_ID:
            return await fail("এই ID Permanent Owner-এর।")
        if new_id in admin_ids():
            return await fail("⚠️ এই ID আগে থেকেই Admin।")
        data["managed_admins"] = sorted(managed_admin_ids() | {new_id})
        save_data()
        return await done(f"✅ Admin যোগ হয়েছে: {new_id}", "a:adm")

    context.user_data.pop("admin_state", None)
    await msg.reply_text("এই সেটিংটি পাওয়া যায়নি।")
    return True


async def handle_admin_support_reply(update, context):
    """An admin replying to a forwarded support message -> copy to the original user."""
    msg = update.effective_message
    user_id = update.effective_user.id
    if not msg.reply_to_message:
        return False
    key = f"{user_id}:{msg.reply_to_message.message_id}"
    target_user = data["support_map"].get(key)
    if not target_user:
        return False
    try:
        await context.bot.copy_message(
            chat_id=int(target_user), from_chat_id=msg.chat_id, message_id=msg.message_id
        )
        await msg.reply_text("✅ আপনার উত্তর ইউজারের কাছে পাঠানো হয়েছে।")
    except Exception as exc:
        await msg.reply_text(f"উত্তর পাঠানো যায়নি: {exc}")
    return True


async def user_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user:
        return

    if is_admin(user.id):
        if await handle_admin_support_reply(update, context):
            return
        if await handle_admin_input(update, context):
            return
        # An admin without pending input may still use Live Support like a normal user.
        if not context.user_data.get("support_mode"):
            return

    if context.user_data.get("support_mode"):
        await forward_support_message(update, context)
        return

    await msg.reply_text("বটের মেনু দেখতে /start লিখুন।")


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("এই কমান্ড শুধু অ্যাডমিনদের জন্য।")
        return
    context.user_data.pop("admin_state", None)
    context.user_data.pop("bc_draft", None)
    chat_id = update.effective_chat.id
    # Remove the old reply-keyboard from the previous bot version (if still shown).
    try:
        tmp = await send(context, chat_id, "⚙️", reply_markup=ReplyKeyboardRemove())
        await tmp.delete()
    except TelegramError:
        pass
    text, markup = main_menu()
    await send(context, chat_id, text, reply_markup=markup)


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    context.user_data.pop("admin_state", None)
    context.user_data.pop("bc_draft", None)
    await update.effective_message.reply_text("✅ চলমান ইনপুট বাতিল করা হয়েছে। /admin দিয়ে প্যানেল খুলুন।")


# Legacy commands (kept so nothing from the previous version is lost) -------
async def _legacy_ask(update, context, act, **extra):
    if not is_admin(update.effective_user.id):
        return
    state = begin_state(context, act, **extra)
    text, back = prompt_for(state)
    await update.effective_message.reply_text(text, reply_markup=back_kb(back))


async def set_signal_text(update, context): await _legacy_ask(update, context, "sg_msg")
async def set_signal_url(update, context): await _legacy_ask(update, context, "sg_url")
async def label_signal(update, context): await _legacy_ask(update, context, "sg_label")
async def label_start_signal(update, context): await _legacy_ask(update, context, "sg_slabel")
async def add_channel_cmd(update, context): await _legacy_ask(update, context, "ch_add")


async def label_support(update, context):
    if not is_admin(update.effective_user.id):
        return
    begin_state(context, "label_support")
    await update.effective_message.reply_text(
        f"Live Support বাটনের নতুন লেখা পাঠান। (বর্তমান: {data['labels']['support']})",
        reply_markup=back_kb("a:main"),
    )


async def label_join(update, context):
    if not is_admin(update.effective_user.id):
        return
    begin_state(context, "label_join")
    await update.effective_message.reply_text(
        f"Join বাটনের prefix পাঠান। (বর্তমান: {data['labels']['join_prefix']})\n"
        "যে Channel-এ আলাদা Button Text সেট করা আছে, সেগুলোতে এটি প্রযোজ্য হবে না।",
        reply_markup=back_kb("a:main"),
    )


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
        await update.effective_message.reply_text(f"চ্যানেল Remove হয়েছে: {removed['title']}")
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
    new_id = int(context.args[0])
    if new_id == OWNER_ID:
        await update.effective_message.reply_text("এটি Permanent Owner ID।")
        return
    data["managed_admins"] = sorted(managed_admin_ids() | {new_id})
    save_data()
    await update.effective_message.reply_text(f"Admin যোগ হয়েছে: {new_id}")


async def removeadmin_cmd(update, context):
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("শুধু Permanent Owner পারবেন।")
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("ব্যবহার: /removeadmin USER_ID")
        return
    target = int(context.args[0])
    if target == OWNER_ID:
        await update.effective_message.reply_text("Permanent Owner Remove করা যাবে না।")
        return
    if target not in managed_admin_ids():
        await update.effective_message.reply_text("এই ID managed admin list-এ নেই।")
        return
    data["managed_admins"] = sorted(managed_admin_ids() - {target})
    save_data()
    await update.effective_message.reply_text(f"Admin Remove হয়েছে: {target}")


async def admins_cmd(update, context):
    if not is_owner(update.effective_user.id):
        return
    await update.effective_message.reply_text(admin_list_text())


# Legacy label commands need two extra input states handled here -------------
_orig_handle_admin_input = handle_admin_input


async def handle_admin_input_ext(update, context):
    state = context.user_data.get("admin_state")
    if state and state.get("act") in ("label_support", "label_join"):
        if not is_admin(update.effective_user.id):
            context.user_data.pop("admin_state", None)
            return False
        msg = update.effective_message
        value = (msg.text or msg.caption or "").strip()
        if not value or len(value) > MAX_LABEL_LEN or "\n" in value:
            await msg.reply_text(f"⚠️ এক লাইনে, সর্বোচ্চ {MAX_LABEL_LEN} অক্ষরের লেখা পাঠান।",
                                 reply_markup=back_kb("a:main"))
            return True
        key = "support" if state["act"] == "label_support" else "join_prefix"
        data["labels"][key] = value
        save_data()
        context.user_data.pop("admin_state", None)
        await msg.reply_text("✅ বাটনের লেখা আপডেট হয়েছে।", reply_markup=back_kb("a:main"))
        return True
    return await _orig_handle_admin_input(update, context)


handle_admin_input = handle_admin_input_ext


async def error_handler(update, context):
    log.error("Unhandled exception while processing an update", exc_info=context.error)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
def build_application():
    app = Application.builder().token(TOKEN).build()
    private = filters.ChatType.PRIVATE

    app.add_handler(TypeHandler(Update, track_user), group=-1)

    app.add_handler(CommandHandler("start", start, filters=private))
    app.add_handler(CommandHandler("start_sig", start_signal, filters=private))
    app.add_handler(CommandHandler("admin", admin_panel, filters=private))
    app.add_handler(CommandHandler("cancel", cancel_cmd, filters=private))
    app.add_handler(CommandHandler("set_signal_text", set_signal_text, filters=private))
    app.add_handler(CommandHandler("set_signal_url", set_signal_url, filters=private))
    app.add_handler(CommandHandler("label_signal", label_signal, filters=private))
    app.add_handler(CommandHandler("label_support", label_support, filters=private))
    app.add_handler(CommandHandler("label_start_signal", label_start_signal, filters=private))
    app.add_handler(CommandHandler("label_join", label_join, filters=private))
    app.add_handler(CommandHandler("addchannel", add_channel_cmd, filters=private))
    app.add_handler(CommandHandler("removechannel", remove_channel_cmd, filters=private))
    app.add_handler(CommandHandler("channels", list_channels, filters=private))
    app.add_handler(CommandHandler("addadmin", addadmin_cmd, filters=private))
    app.add_handler(CommandHandler("removeadmin", removeadmin_cmd, filters=private))
    app.add_handler(CommandHandler("admins", admins_cmd, filters=private))

    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(ChatMemberHandler(my_chat_member_update, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & private & ~filters.COMMAND, user_message
    ))
    app.add_error_handler(error_handler)
    return app


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN সেট করা নেই। .env ফাইলে BotFather token দিন।")
    save_data()  # persists the migrated structure right away
    app = build_application()
    log.info("Bot starting (data file: %s, button styles: %s)", DATA_FILE, BUTTON_STYLES_ENABLED)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
