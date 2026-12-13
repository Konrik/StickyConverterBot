from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_user_ids(raw: str | None) -> frozenset[int]:
    if not raw or not raw.strip():
        return frozenset()
    result: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        result.add(int(part))
    return frozenset(result)


def _sanitize_prefix(raw: str | None) -> str:
    value = (raw or "stvpack").strip().lower()
    value = re.sub(r"[^a-z0-9_]", "", value)
    if not value or not value[0].isalpha():
        value = "s" + value
    return re.sub("_+", "_", value[:20]).rstrip("_")


@dataclass(frozen=True)
class Config:
    bot_token: str
    allowed_user_ids: frozenset[int]
    default_pack_title: str
    pack_prefix: str
    default_emoji: str
    default_long_anim_mode: str  # "speedup" | "trim"
    shared_pack_mode: bool
    ffmpeg_path: str
    db_path: Path
    deepseek_key: str = field(default="", repr=False)
    ai_daily_limit: int = 150
    admin_user_id: int | None = None

    def owner_key_for(self, user_id: int) -> str:
        return "shared" if self.shared_pack_mode else str(user_id)

    def is_user_allowed(self, user_id: int) -> bool:
        if not self.allowed_user_ids:
            return True
        return user_id in self.allowed_user_ids


def load_config(env_path: str | Path | None = None) -> Config:
    load_dotenv(dotenv_path=env_path, encoding="utf-8-sig")

    bot_token = (os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not bot_token or bot_token.startswith("1234567890:AAFxxx"):
        raise RuntimeError(
            "Не задан BOT_TOKEN в файле .env. "
            "Скопируйте .env.example в .env и впишите токен от @BotFather."
        )

    long_mode = (os.getenv("DEFAULT_LONG_ANIM_MODE") or "speedup").strip().lower()
    if long_mode not in {"speedup", "trim"}:
        long_mode = "speedup"

    default_emoji = (os.getenv("DEFAULT_EMOJI") or "⭐").strip() or "⭐"
    pack_title = (os.getenv("DEFAULT_PACK_TITLE") or "7TV Stickers").strip()[:50] or "7TV Stickers"
    db_path = Path(os.getenv("DB_PATH") or "data/bot.db")

    try:
        daily = int(os.getenv("DEEPSEEK_DAILY_LIMIT") or "150")
        if daily < 0:
            raise ValueError
    except ValueError:
        raise RuntimeError("Укажите в DEEPSEEK_DAILY_LIMIT целое число от 0.") from None

    admin = (os.getenv("ADMIN_USER_ID") or "").strip()
    if admin and (not admin.isdecimal() or len(admin) > 16 or not 0 < int(admin) < 2**52):
        raise RuntimeError("В ADMIN_USER_ID укажите один числовой Telegram ID или оставьте поле пустым.")

    return Config(
        bot_token=bot_token,
        allowed_user_ids=_parse_user_ids(os.getenv("ALLOWED_USER_IDS")),
        default_pack_title=pack_title,
        pack_prefix=_sanitize_prefix(os.getenv("PACK_PREFIX")),
        default_emoji=default_emoji,
        default_long_anim_mode=long_mode,
        shared_pack_mode=_parse_bool(os.getenv("SHARED_PACK_MODE"), default=False),
        ffmpeg_path=(os.getenv("FFMPEG_PATH") or "ffmpeg").strip() or "ffmpeg",
        db_path=db_path,
        deepseek_key=(os.getenv("DEEPSEEK_API_KEY") or "").strip(),
        ai_daily_limit=daily,
        admin_user_id=int(admin) if admin else None,
    )
