# TRADER HIMEL Telegram Bot

## Included workflow
1. User sends `/start`.
2. Bot checks membership in every channel currently configured.
3. If the user is not a member, bot displays all Join buttons and a Verify button.
4. After all joins are confirmed, bot sends the editable Welcome Message and Signal / Live Support buttons.
5. Signal shows editable text and a `START SIGNAL` URL button.
6. Live Support forwards user messages, photos, and other supported message types to all admins. An admin replies directly to the forwarded message; the bot copies that reply to the original user.

## Owner and admins
- Permanent Owner ID: `8350956429`.
- Only the Permanent Owner can add/remove managed admins.
- Owner cannot be removed and is intentionally hidden from `/admins`.
- Extra admins are stored in `data.json`.
- Any admin can reply to support messages by replying to the forwarded message in the bot chat.

## Setup
1. Create a bot using `@BotFather`.
2. Copy `.env.example` to `.env`.
3. Set `BOT_TOKEN`. `OWNER_ID` is already set to `8350956429`.
4. Add the bot as administrator in every verification channel. The bot must be able to check membership.
5. Install Python 3.10+ and run:
   `pip install -r requirements.txt`
   `python bot.py`

## Admin Panel
Send `/admin` as an admin. Menu buttons allow editing Verification Message, Welcome Message, Signal text/link, and labels. Channel management supports any number of channels.

### Channel format
In Admin Panel choose `📢 Channel Manage` then `➕ Add Channel`, or use `/addchannel`.
Send:
`@channelusername | https://t.me/channelusername`

For a private channel, use its numeric chat ID and invite link:
`-1001234567890 | https://t.me/+invitecode`

Remove by index using `/removechannel 1`; list using `/channels`.

### Other admin commands
- `/set_signal_text` — edit text above START SIGNAL
- `/set_signal_url` — edit START SIGNAL destination
- `/label_signal`
- `/label_support`
- `/label_start_signal`
- `/label_join`
- `/addadmin USER_ID` — Owner only
- `/removeadmin USER_ID` — Owner only
- `/admins` — Owner only; hides Owner ID

## Telegram limitations
Telegram Bot API does not provide a way to set the actual background color of ordinary inline or reply keyboard buttons. The bot can customize button text, emoji, and layout, but the Telegram client controls button colors. The button settings in this starter project therefore change labels, not actual Telegram button colors.

## Hosting and persistence
Upload the project to GitHub, but never upload `.env` or your bot token. Set environment variables in your host dashboard. `data.json` stores channel settings, messages, labels, admins, and support reply mappings. Use a host with persistent storage/disk; otherwise settings may reset on redeploy/restart.
