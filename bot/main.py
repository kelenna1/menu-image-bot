import asyncio

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from .config import Settings
from .telegram_handler import build_router


async def main() -> None:
    load_dotenv()
    settings = Settings.from_env()

    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher()
    dp.include_router(build_router(settings))

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

