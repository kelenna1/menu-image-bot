# Menu Image Search Telegram Bot

This bot takes a photo of a restaurant menu, extracts dish names, searches the web for dish photos, uses AI to pick the best match per item, and sends you back the best pictures in Telegram (one photo per dish).

## Setup

1. Open a terminal in this folder: `menu-image-bot`
2. Configure environment variables:
   - Copy `.env.example` to `.env`
   - Fill in `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, and `GOOGLE_CX`
3. Run the bot:
   - `.\.venv\Scripts\python.exe -m bot.main`

## Telegram usage

1. Start the bot: `/start`
2. Send a clear photo that shows the dish list (items should be readable).
3. The bot will respond with photos for each detected item.

## Required third-party setup

- **Google Custom Search (CSE)** with `searchType=image`
  - You need `GOOGLE_API_KEY` and `GOOGLE_CX` from Google.

