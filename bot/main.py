import asyncio
import hashlib
import hmac
import logging

from vkbottle import Bot

from bot.config import DATABASE_URL, TOKEN
from bot.database.engine import (
    create_engine_and_sessionmaker,
    init_models,
)
from bot.handlers.wishlist_handlers import register_handlers
from bot.session import register_database_middleware

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)

engine, session_factory = create_engine_and_sessionmaker(DATABASE_URL)

register_database_middleware(bot, session_factory)
register_handlers(bot)


if __name__ == "__main__":
    try:
        print("Инициализация базы данных...")
        asyncio.run(init_models(engine))

        print("Бот запущен...")
        bot.run()

    except (KeyboardInterrupt, SystemExit):
        print("Бот выключен")