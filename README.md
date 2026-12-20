# Adhkar Telegram bot

Posts to a Telegram channel 5 times a day (Moscow time): morning adhkar, dhikr of the day, evening adhkar (after Asr), hadith of the day, sleep adhkar. Arabic + Russian. Runs free on GitHub Actions.

Setup: see `SETUP - طريقة التشغيل.md`. Secrets needed: `TELEGRAM_BOT_TOKEN`, `CHANNEL_ID`.
Test locally without sending: `DRY_RUN=1 python bot.py` (or `python bot.py morning` to force one post).
Content: `content/library.py` (texts verified on dorar.net) and `images/`.
