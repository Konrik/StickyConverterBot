"""Private admin dashboard and per-update sticker activity summaries."""

import asyncio
import logging
from contextvars import ContextVar
from html import escape

import httpx
from aiogram.exceptions import TelegramAPIError

from .i18n import tr, use_language, local

activity = ContextVar("activity", default=None)
log = logging.getLogger(__name__)


def added(pack, created):
    events = activity.get()
    if events is not None:
        row = events.setdefault(pack.name, [pack.title, created, 0])
        row[2] += 1


async def balance(key):
    if not key:
        return tr("ai_off")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(
                "https://api.deepseek.com/user/balance", headers={"Authorization": "Bearer " + key}
            )
            response.raise_for_status()
            amounts = [
                f"{item['total_balance']} {item['currency']}" for item in response.json()["balance_infos"]
            ]
            if amounts:
                return " · ".join(amounts)
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        pass
    return tr("balance_unknown")


counters = ContextVar("counters", default=None)
KINDS = {
    "starts": ("Bot starts", "Запуски бота"),
    "new": ("New users", "Новые пользователи"),
    "packs": ("New packs", "Новые наборы"),
    "stickers": ("Stickers", "Добавление стикеров"),
    "ai": ("AI requests", "Запросы ИИ"),
    "errors": ("Processing errors", "Ошибки обработки"),
    "burst": ("High activity", "Высокая активность"),
    "low": ("Low balance", "Низкий баланс"),
}


def count_event(kind):
    current = counters.get()
    if current is not None:
        current[kind] += 1


def enabled(db, uid, kind):
    if kind in ("starts", "stickers"):
        return db.alerts(uid)[kind]
    return db.setting(f"alert_{uid}_{kind}")


async def notify(lib, user, counts, events):
    db = lib.db
    admin = lib.cfg.admin_user_id
    entries = [(kind, n, None) for kind, n in counts.items() if n]
    for slug, (_, created, count) in events.items():
        if created:
            entries.append(("packs", 1, slug))
        entries.append(("stickers", count, slug))
    if not entries:
        return
    db.record_events(user.id, entries)
    if not admin or admin == user.id or not lib.cfg.is_user_allowed(admin):
        return
    # One combined notification per action, including large imports.
    try:
        with use_language(db.get_language(admin)):
            lines = [
                f"{local(*KINDS[kind])} · {amount}"
                for kind, amount in counts.items()
                if amount and enabled(db, admin, kind)
            ]
            show_all = bool(events) and enabled(db, admin, "stickers")
            show_new = bool(events) and enabled(db, admin, "packs")
            shown = [(slug, row) for slug, row in events.items() if show_all or (row[1] and show_new)]
            if not lines and not shown:
                return
            url = f"https://t.me/{user.username}" if user.username else f"tg://user?id={user.id}"
            name = escape(" ".join(user.full_name.split()))
            handle = f" @{user.username}" if user.username else ""
            lines.insert(0, f'<a href="{escape(url)}">{name}</a>{escape(handle)} · <code>{user.id}</code>')
            for slug, (title, created, count) in shown[:12]:
                prefix = tr("new_log_pack") if created else "📦"
                lines.append(
                    f'{prefix} <a href="https://t.me/addstickers/{escape(slug)}">{escape(title)}</a> · +{count}'
                )
            if len(shown) > 12:
                lines.append(f"+{len(shown)-12}")
            await asyncio.wait_for(
                lib.bot.send_message(
                    admin, "\n".join(lines), parse_mode="HTML", disable_web_page_preview=True
                ),
                timeout=6,
            )
    except (TelegramAPIError, asyncio.TimeoutError) as exc:
        log.warning("Admin notification failed (%s)", type(exc).__name__)


async def watch_balance(lib):
    uid, db = lib.cfg.admin_user_id, lib.db
    while uid and lib.cfg.is_user_allowed(uid):
        try:
            if lib.cfg.deepseek_key and enabled(db, uid, "low"):
                with use_language(db.get_language(uid)):
                    amount = await balance(lib.cfg.deepseek_key)
                    usd = next(
                        (float(s.split()[0]) for s in amount.split(" · ") if s.endswith(" USD")), None
                    )
                    threshold = db.setting("low_cents", 100) / 100
                    if usd is not None:
                        key = f"warned_{uid}"
                        if usd >= threshold:
                            db.set_setting(key, 0)
                        elif not db.setting(key):
                            await lib.bot.send_message(
                                uid, "⚠️ DeepSeek · " + local(*KINDS["low"]) + f" · {amount}"
                            )
                            db.set_setting(key, 1)
                            db.record_events(uid, [("low", 1, None)])
        except (ValueError, TelegramAPIError, asyncio.TimeoutError) as exc:
            log.warning("Balance monitor (%s)", type(exc).__name__)
        await asyncio.sleep(900)
