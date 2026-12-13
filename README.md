# Telegram Video Management Bot

A configurable Aiogram 3 + SQLite Telegram bot project.

## Included
- `/start` welcome and four-button user menu.
- Daily videos: admin can collect 1–20 videos, optionally require channel membership, configure verification text and channels.
- Top videos: admin can collect 2–50 videos and configure channels; users unlock by **joining every configured channel OR completing 3 successful referrals**.
- 24/7 support: user messages/media are forwarded to admins; admins reply to the forwarded message to reply to the user.
- Add Manage: ad placement/removal package requests, payment instructions, screenshot/TRX submission, admin approve/reject.
- Admin panel: welcome text, payment method/number, daily/top video management, statistics, admin management, broadcast, request review.
- Ad-removal entitlement bypasses both daily/top verification until expiry.
- When a video batch or verification-channel configuration changes, the relevant section version increments and users must verify/unlock again.
- Bot-sent video messages are scheduled for deletion after 24 hours. If the user presses the menu again, the bot sends a fresh copy with a new 24-hour timer.

## Setup
1. Create a bot with BotFather.
2. Copy `.env.example` to `.env` and fill in `BOT_TOKEN`.
3. `OWNER_ID` is preconfigured as `8350956429`. You can keep this value in Railway Variables; the owner account is created on first startup.
4. Install Python 3.11+ dependencies:
   `pip install -r requirements.txt`
5. Run:
   `python main.py`

## Channel verification setup
- Add the bot to each verification channel as an administrator.
- The bot needs permission to invite/add members if you want it to approve join requests, but ordinary membership checking via `getChatMember` generally requires the bot to be an administrator.
- Enter channel username such as `@yourchannel` or numeric chat ID such as `-1001234567890`.
- Users must join **all** channels configured for that section.

## Important limitations
- Telegram bots cannot delete files users downloaded, saved, copied, or forwarded elsewhere. The 24-hour cleanup only deletes messages sent by this bot in the chat.
- A bot cannot reliably verify that a person has invited three real people unless referrals are tracked through unique `/start ref_ID` deep links and the referred user starts the bot. This project counts a referral only after the referred account starts the bot and is not the referrer.
- Payments are manually reviewed. This project does not claim to verify a bank/mobile-wallet transaction automatically.
- For broadcast and large video batches, Telegram rate limits apply. Run on a reliable host and monitor logs.
- Use only videos and advertisements you have rights to distribute. Configure your own legal/compliant advertising rules.

## Admin commands
- `/admin` opens the admin panel for the owner and added admins.
- The first owner configured through `OWNER_ID` cannot be removed.
- Admins can add another admin by Telegram numeric ID.


## Railway deployment (important)
1. Upload this project to a GitHub repository and connect the repository to Railway.
2. In Railway -> Variables, set `BOT_TOKEN`. `OWNER_ID` is already set to `8350956429` in the project and can be left as-is.
3. Ensure the service Start Command is `python main.py` (also supplied in `railway.json`).
4. Use **one replica only** because Telegram long polling should run in one process.
5. Check Railway -> Deployments -> View Logs. On startup the log should say `Bot authenticated` and `Starting long polling`.
6. Do not run the same bot token in another Railway service, Termux session, or local computer at the same time.
7. If you previously deployed a webhook-based app with this token, this version clears the webhook before polling.

If Railway logs show `BOT_TOKEN is missing`, add the variable. If logs show `Conflict: terminated by other getUpdates request`, stop the other running instance using the same token.


## Railway Python version
No `runtime.txt` is included. Railway/Nixpacks will select a supported Python 3.11+ runtime, avoiding a hard pin to an unavailable patch release.
