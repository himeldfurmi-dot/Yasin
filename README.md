# Telegram Verification + Signal + Live Support Bot

## Included
- `/start` and `/start_sig` entry commands
- Two-channel membership verification with Join buttons and Verify button
- After verification: Live Chat Support and Signal buttons
- Signal link and text editable by admin
- Verification and welcome messages editable by admin
- Add/remove verification channels and change Join button labels
- Basic user-to-admin live support handoff and admin `/reply` command
- Settings saved in `data.json`

## Setup
1. Create a bot with **@BotFather** and copy its token.
2. Copy `.env.example` to `.env`.
3. Add the token, your Telegram numeric user ID as `OWNER_ID`, and two channel usernames/IDs.
4. Add the bot as an **administrator in both channels**. Membership verification may fail if the bot cannot inspect channel membership.
5. Install Python 3.10+ and run:

   ```bash
   pip install -r requirements.txt
   python bot.py
   ```

## Admin commands
- `/admin` — show admin commands
- `/setverify Your verification text`
- `/setwelcome Your welcome text`
- `/setsignalurl https://example.com`
- `/setsignaltext Your signal instructions`
- `/addchannel @channelusername`
- `/removechannel @channelusername`
- `/channels`
- `/setlabel @channelusername Join button title`
- `/reply USER_ID Your reply`

For support replies, the bot forwards incoming support text to configured admins and shows the user's Telegram ID. Admin replies with `/reply USER_ID message`.

## GitHub / hosting
Upload these files to a private or public GitHub repository. Do **not** upload `.env` or your bot token. On a hosting service, add the environment variables from `.env.example` in its dashboard. The included `render.yaml` is a starter configuration for a worker service. A host with persistent disk/storage is recommended because `data.json` stores admin-edited settings.

## Important Telegram limitations
Telegram Bot API does not let bots choose the inline button's background color (red/primary/etc.) per button. Button text/labels and layout are configurable, but the client controls button appearance. Channel logos also cannot be embedded as custom inline-button icons; use emoji in button labels instead.

## Notes
- `/start_sig` opens the Signal flow directly (after verification). A deep link can be `https://t.me/YOUR_BOT_USERNAME?start=sig`.
- Set `OWNER_ID` to your own numeric Telegram user ID. Keep it private.
- This is a starter project. Test with a second Telegram account before sharing publicly.
