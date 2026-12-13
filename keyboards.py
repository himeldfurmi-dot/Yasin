from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton

def main_menu(daily="To Days Video", top="Top Video", support="24/7 Support", manage="Add Manage"):
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=daily), KeyboardButton(text=top)],
        [KeyboardButton(text=support), KeyboardButton(text=manage)],
    ], resize_keyboard=True)

def admin_menu():
    rows = [
        [("Welcome Message", "a:welcome"), ("Button Names", "a:buttons")],
        [("Payment Settings", "a:payment"), ("To Days Video Manage", "a:daily")],
        [("Top Video Manage", "a:top"), ("Bot Statistics", "a:stats")],
        [("Admin Management", "a:admins"), ("Broadcast", "a:broadcast")],
        [("Advertisement Requests", "a:requests")],
        [("Back to User Menu", "a:back")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t,d in row] for row in rows
    ])

def verify_keyboard(channels, section):
    rows = []
    for i, ch in enumerate(channels, 1):
        url = ch if ch.startswith("https://") else (
            "https://t.me/" + ch.lstrip("@") if ch.startswith("@") else None
        )
        if url:
            rows.append([InlineKeyboardButton(text=f"Join channel {i}", url=url)])
    rows.append([InlineKeyboardButton(text="I Joined — Verify", callback_data=f"verify:{section}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def top_choice_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Join Channels", callback_data="top:channels")],
        [InlineKeyboardButton(text="Refer 3 Friends", callback_data="top:ref")],
        [InlineKeyboardButton(text="Back", callback_data="top:back")],
    ])

def package_keyboard(kind):
    if kind == "ad":
        items = [("1 day — ৳50","ad:1:50"),("3 days — ৳130","ad:3:130"),("7 days — ৳299","ad:7:299"),
                 ("15 days — ৳550","ad:15:550"),("1 month — ৳1000","ad:30:1000")]
    else:
        items = [("7 days — ৳80","remove:7:80"),("15 days — ৳155","remove:15:155"),
                 ("1 month — ৳300","remove:30:300"),("3 months — ৳600","remove:90:600"),
                 ("6 months — ৳1000","remove:180:1000"),("1 year — ৳2000","remove:365:2000"),
                 ("Lifetime — ৳5000","remove:36500:5000")]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d)] for t,d in items
    ] + [[InlineKeyboardButton(text="Back", callback_data="manage:back")]])

def request_review_keyboard(req_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Accept", callback_data=f"req:accept:{req_id}"),
        InlineKeyboardButton(text="Reject", callback_data=f"req:reject:{req_id}")
    ]])
