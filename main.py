from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import socket
import sys
from getpass import getpass
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.methods import GetUpdates
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramNotFound, TelegramUnauthorizedError
from aiogram.types import BotCommandScopeChat, ErrorEvent
from dotenv import dotenv_values, set_key

from bot import __version__
from bot.config import load_config
from bot.admin import watch_balance
from bot.dialog import COMMANDS, Dialog, commands
from bot.i18n import use_language
from bot.packs import Library
from bot.seventv import SevenTVClient
from bot.storage import Storage

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"


def ask_token() -> str:
    print("Откройте @BotFather в Telegram и скопируйте токен своего бота.")
    print("Вставьте его ниже и нажмите Enter. Ввод скрыт. После проверки токен сохранится в .env.")
    while True:
        token = getpass("Токен (пустая строка — выход): ").strip()
        if not token:
            raise SystemExit(0)
        if re.fullmatch(r"[0-9]+:[\w-]{25,}", token, re.ASCII):
            return token
        print("Ожидается токен целиком, включая цифры перед двоеточием.")


def save_token(token: str):
    if not ENV.exists():
        template = (ROOT / ".env.example").read_text(encoding="utf-8-sig")
        with ENV.open("x", encoding="utf-8") as file:
            file.write(template)
    set_key(str(ENV), "BOT_TOKEN", token, quote_mode="never", encoding="utf-8-sig")


async def on_error(event: ErrorEvent):
    logging.error("Ошибка обработки сообщения (%s)", type(event.exception).__name__)


async def notify_ready(make_request, bot, method):
    """Only declare a systemd service ready once Telegram accepts polling."""
    result = await make_request(bot, method)
    if isinstance(method, GetUpdates) and (address := os.environ.get("NOTIFY_SOCKET")):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect("\0" + address[1:] if address.startswith("@") else address)
            sock.sendall(b"READY=1")
        os.environ.pop("NOTIFY_SOCKET", None)
    return result


async def run(interactive: bool):
    token = os.environ.get("BOT_TOKEN") or dotenv_values(ENV, encoding="utf-8-sig").get("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or ""
    save = False
    while True:
        if not re.fullmatch(r"[0-9]+:[\w-]{25,}", token, re.ASCII) or token.startswith("1234567890:AAFxxx"):
            if not interactive:
                raise RuntimeError("Укажите BOT_TOKEN в .env или запустите run.bat.")
            token = ask_token()
            save = True
        proxy = os.getenv("TG_PROXY")
        async with Bot(token, session=AiohttpSession(proxy=proxy) if proxy else None) as bot:
            if sys.platform == "linux" and os.environ.get("NOTIFY_SOCKET"):
                bot.session.middleware.register(notify_ready)
            try:
                me = await bot.get_me()
            except (TelegramUnauthorizedError, TelegramNotFound):
                if not interactive:
                    raise RuntimeError("Telegram отклонил BOT_TOKEN. Проверьте .env.") from None
                print("Telegram отклонил токен. Проверьте его в @BotFather.")
                token = ""
                continue
            if save:
                save_token(token)
            cfg = load_config(ENV)
            if not shutil.which(cfg.ffmpeg_path):
                print("FFmpeg не найден. Для анимаций укажите FFMPEG_PATH в .env.")
            if cfg.shared_pack_mode and not cfg.allowed_user_ids:
                print("Внимание! В общий набор может добавлять стикеры любой пользователь.")
            db = Storage(cfg.db_path)
            if (await bot.get_webhook_info()).url:
                raise RuntimeError("У этого бота активен webhook. Используйте отдельного бота или отключите webhook.")
            api = SevenTVClient()
            try:
                dp = Dispatcher()
                dp.errors.register(on_error)
                dialog = Dialog(Library(bot, me.username, cfg, db, api))
                dp.include_router(dialog.router)
                try:
                    await bot.set_my_commands(COMMANDS)
                    if cfg.admin_user_id and cfg.is_user_allowed(cfg.admin_user_id):
                        with use_language(db.get_language(cfg.admin_user_id)):
                            await bot.set_my_commands(commands(True), scope=BotCommandScopeChat(chat_id=cfg.admin_user_id))
                except TelegramAPIError:
                    print("Не удалось обновить меню. Текстовые команды доступны.")
                print(f"StickyConverterBot {__version__} запущен. Откройте https://t.me/{me.username} и нажмите «Старт».")
                print("Оставьте это окно открытым. Для остановки нажмите Ctrl+C.")
                monitor = asyncio.create_task(watch_balance(dialog.lib))
                try:
                    await dp.start_polling(bot, close_bot_session=False, allowed_updates=dp.resolve_used_update_types())
                finally:
                    tasks = [monitor]
                    if dialog.panel.task:
                        tasks.append(dialog.panel.task)
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                await api.close()
            return


def main():
    os.chdir(ROOT)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        asyncio.run(run("--setup" in sys.argv))
    except (KeyboardInterrupt, EOFError):
        return 0
    except TelegramNetworkError:
        print("Нет связи с api.telegram.org. Проверьте интернет и запустите бота снова.")
    except RuntimeError as exc:
        print(exc)
    except ValueError:
        print("Проверьте .env. В ALLOWED_USER_IDS допустимы только числовые ID через запятую.")
    except Exception as exc:
        print(f"Запуск не удался ({type(exc).__name__}). Проверьте .env и доступность Telegram.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
