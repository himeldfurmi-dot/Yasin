Telegram Video Bot - সেটআপ

1) Python 3.10+ ইনস্টল থাকতে হবে
2) pip install -r requirements.txt
3) .env.example কপি করে .env নাম দিন, তারপর BOT_TOKEN ও OWNER_ID বসান
   (টোকেন: @BotFather থেকে, আইডি: @userinfobot থেকে)
4) চালান: ./run.sh   (অথবা: BOT_TOKEN=... OWNER_ID=... python3 bot.py)
5) বটে /admin লিখে এডমিন প্যানেল খুলুন

গুরুত্বপূর্ণ:
- ভেরিফিকেশন চ্যানেলে বটকে "Add New Members" পারমিশনসহ এডমিন করুন
- ডাটা bot.db ফাইলে সেভ হয় (ব্যাকআপ রাখুন)
