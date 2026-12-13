#!/bin/bash
# .env ফাইল থেকে ভ্যালু লোড করে বট চালায়
set -a; source .env; set +a
python3 bot.py
