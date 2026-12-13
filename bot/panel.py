"""Private admin screens and confirmations."""

import asyncio
import os
import re
from decimal import Decimal
import secrets
import shutil
import time
from contextlib import suppress
from datetime import datetime, timedelta, timezone

import httpx
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import __version__
from .admin import KINDS, balance, currency, display_cost, enabled, threshold, threshold_key
from .admin_store import SOURCES
from .i18n import local as L, tr


def b(label, action):
    return InlineKeyboardButton(text=label, callback_data="admin:" + action)


def keyboard(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_post(bot, uid, post):
    """Render the same immutable Telegram content for preview and delivery."""
    if post.text:
        return await bot.send_message(
            uid, post.text, entities=post.entities, parse_mode=None, disable_web_page_preview=True
        )
    caption = dict(caption=post.caption, caption_entities=post.caption_entities, parse_mode=None)
    visual = dict(has_spoiler=post.has_media_spoiler, show_caption_above_media=post.show_caption_above_media)
    if post.photo:
        return await bot.send_photo(uid, post.photo[-1].file_id, **caption, **visual)
    if post.animation:
        return await bot.send_animation(uid, post.animation.file_id, **caption, **visual)
    if post.video:
        return await bot.send_video(uid, post.video.file_id, **caption, **visual)
    return await bot.send_document(uid, post.document.file_id, **caption)


def toggle(label, key, active):
    return b(
        ("🟢 " if active else "⚪ ") + label + " · " + tr("on" if active else "off"),
        f"{key}:{int(not active)}",
    )


def names():
    return dict(zip(SOURCES, ("7TV", "TikTok", "Telegram", L("Files", "Файлы"))))


def label(p):
    return (
        ("⛔ " if p["blocked"] else "💎 " if p["vip"] else "")
        + ("@" + p["username"] if p["username"] else p["name"] or "ID")[:28]
        + f" · {p['uid']}"
    )


def back():
    return [b("‹ " + tr("admin"), "home")]


def money_rows(db, screen):
    unit = currency(db)
    return [
        [b(("✓ " if unit == code else "") + code, f"currency:{code}:{screen}") for code in ("CNY", "USD")],
        [b(L("Balance threshold", "Порог баланса") + f" · {threshold(db, unit):.2f} {unit}",
           "ask:threshold:" + unit)],
    ]


def pages(action, offset, more):
    row = ([b("‹", f"{action}:{offset-1}")] if offset else []) + (
        [b("›", f"{action}:{offset+1}")] if more else []
    )
    return [row] if row else []


class Panel:
    def __init__(self, lib):
        self.lib = lib
        self.since = time.monotonic()
        self.pending = self.preview = self.task = None
        self.stop = False

    @property
    def db(self):
        return self.lib.db

    def home(self):
        db = self.db
        unit = currency(db)
        revision = os.getenv("STICKY_REVISION", "")[:8]
        build = f" · {revision}" if revision else ""
        age = time.monotonic() - self.since
        age = f"{int(age//86400)}{L('d','д')} {int(age//3600%24):02}:{int(age//60%60):02}:{int(age%60):02}"
        users, new, packs, created, stickers, added = db.totals()
        status = (
            L("🟠 Maintenance", "🟠 Технические работы")
            if db.setting("maintenance")
            else L("🟢 Online", "🟢 В сети")
        )
        text = (
            f"🛡 Sticky {__version__}{build} · {tr('admin')}\n{status} · {age}\n\n"
            + L("Totals · today (UTC)", "Всего · сегодня (UTC)")
            + f"\n👥 {L('Users','Пользователи')}  {users}  (+{new})"
            f"\n📦 {L('Packs','Наборы')}  {packs}  (+{created})"
            f"\n🎨 {L('Stickers','Стикеры')}  {stickers}  (+{added})"
            f"\n\nDeepSeek Flash · {tr('today')}\n{L('Requests','Запросов')} {db.usage()[0][0]} · ≈ {unit} {display_cost(db.ai_cost(1),unit):.6f}"
        )
        return text, [
            [b(L("📊 Statistics", "📊 Статистика"), "stats"), b(L("👥 Users", "👥 Пользователи"), "users")],
            [b("🧠 DeepSeek · Usage", "usage"), b(L("🔔 Alerts", "🔔 Уведомления"), "alerts")],
            [
                b(L("📢 Broadcast", "📢 Рассылка"), "broadcast"),
                b(L("⚙️ Controls", "⚙️ Управление"), "settings"),
            ],
            [b(L("📋 Events", "📋 Журнал"), "journal"), b(L("🩺 Diagnostics", "🩺 Диагностика"), "health")],
            [b("↻ " + tr("refresh"), "home")],
        ]

    def stats(self):
        db = self.db
        active = [
            db.scalar("SELECT count(distinct uid) FROM visits WHERE day>=date('now',?)", (f"-{d} days",))
            for d in (0, 6, 29)
        ]
        daily = dict(
            db.rows("SELECT day,count(*) FROM visits WHERE day>=date('now','-6 days') GROUP BY day")
        )
        peak = max(daily.values(), default=1)
        lines = [
            L("📊 Active users · 1 / 7 / 30 days", "📊 Активные пользователи · 1 / 7 / 30 дней"),
            "  /  ".join(map(str, active)),
            "",
            L("Daily users · UTC", "Пользователи по дням · UTC"),
        ]
        for n in range(6, -1, -1):
            day = datetime.now(timezone.utc).date() - timedelta(days=n)
            value = daily.get(day.isoformat(), 0)
            lines.append(f"{day:%d.%m}  {'▰'*max(bool(value),round(value*10/peak))} {value}")
        lines.append(L("\nStickers added · 30 days", "\nДобавлено стикеров · 30 дней"))
        totals = dict(
            db.rows(
                "SELECT source,sum(amount) FROM uploads WHERE day>=date('now','-29 days') GROUP BY source"
            )
        )
        lines += [f"{v} · {totals.get(k,0)}" for k, v in names().items()]
        lines.append(L("\nActivity since panel installation.", "\nАктивность с установки панели."))
        return "\n".join(lines), []

    async def usage(self):
        db, cfg = self.db, self.lib.cfg
        unit = currency(db)
        lines = [tr("usage_title"), tr("balance", await balance(cfg.deepseek_key, unit))]
        for period, row in zip(("today", "yesterday", "week", "month"), db.usage()):
            lines.append(tr("usage_row", tr(period), *row))
        lines.append(
            L(f"Estimated {unit} · today / 7d / 30d", f"Оценка в {unit} · сегодня / 7д / 30д")
            + "\n"
            + " / ".join(f"{display_cost(db.ai_cost(d),unit):.6f}" for d in (1, 7, 30))
        )
        lines.append(
            L(
                f"Top users · requests and estimated {unit}, 30 days",
                f"Топ по запросам · запросы и оценка в {unit} за 30 дней",
            )
        )
        rows = []
        for r in db.rows(
            """SELECT p.*,sum(d.used) AS calls,sum(d.cost) AS price FROM daily_ai d
                 JOIN people p USING(uid) WHERE day>=date('now','-29 days') GROUP BY uid
                 HAVING calls>0 ORDER BY calls DESC LIMIT 5"""
        ):
            rows.append([b(f"{label(r)[:34]} · {r['calls']} · ~{display_cost(r['price'],unit):.5f}"[:64], f"user:{r['uid']}")])
        rows += money_rows(db, "usage")
        rows += [
            [b(L("🔔 Balance alerts", "🔔 Уведомления о балансе"), "alerts")],
            [toggle("DeepSeek Flash", "switch:ai", not db.setting("disable_ai"))],
            [
                b(
                    L("Daily requests", "Запросов в сутки")
                    + f" · {db.setting('ai_limit',cfg.ai_daily_limit)}",
                    "ask:ai_limit",
                )
            ],
            [b(tr("refresh"), "usage")],
        ]
        return "\n\n".join(lines), rows

    def users(self, page):
        people = self.db.rows(
            "SELECT * FROM people ORDER BY last_seen DESC,uid LIMIT 9 OFFSET ?", (page * 8,)
        )
        rows = [[b(L("🔎 Search by ID or @username", "🔎 Найти по ID или @нику"), "ask:find")]]
        rows += [[b(label(p), f"user:{p['uid']}")] for p in people[:8]]
        return L("👥 Users · recent first", "👥 Пользователи · сначала активные"), rows + pages(
            "users", page, len(people) > 8
        )

    def user(self, uid, page=0):
        db, cfg = self.db, self.lib.cfg
        unit = currency(db)
        p = db.person(uid)
        if not p:
            return L("User not found", "Пользователь не найден"), [[b("‹", "users")]]
        ai, limit = db.limits(uid, cfg)
        used = db.scalar("SELECT used FROM daily_ai WHERE uid=? AND day=date('now')", (uid,))
        total = db.scalar("SELECT coalesce(sum(amount),0) FROM uploads WHERE uid=?", (uid,))
        packs = db.rows(
            """SELECT name,title FROM packs JOIN owners USING(owner_key)
                           WHERE owner_user_id=? ORDER BY id DESC LIMIT 6 OFFSET ?""",
            (uid, page * 5),
        )
        text = (
            f"👤 {label(p)}\n{p['name']}\n{L('Last active','Последняя активность')} · {p['last_seen'] or '—'} UTC\n"
            f"{L('Added since tracking','Добавлено с начала учёта')} · {total}\n"
            f"{tr('today')} · 🖼 {db.uploaded(uid)}/{limit or '∞'} · 🧠 {used}/{ai}\n"
            f"DeepSeek · {tr('today')} ≈ {unit} {display_cost(db.ai_cost(1,uid),unit):.6f} · {tr('month')} ≈ {unit} {display_cost(db.ai_cost(30,uid),unit):.6f}\n"
            + L("VIP triples inherited limits.", "VIP утраивает базовые лимиты.")
        )
        rows = [
            [
                InlineKeyboardButton(
                    text="📦 " + r["title"][:55], url="https://t.me/addstickers/" + r["name"]
                )
            ]
            for r in packs[:5]
        ]
        rows += pages(f"user:{uid}", page, len(packs) > 5)
        rows.append(
            [
                b(L("AI limit", "Лимит ИИ"), f"ask:ai:{uid}"),
                b(L("Sticker limit", "Лимит стикеров"), f"ask:stickers:{uid}"),
            ]
        )
        buttons = [toggle("VIP", f"person:{uid}:vip", p["vip"])]
        if uid != cfg.admin_user_id:
            buttons.append(
                b(
                    L("Unblock", "Разблокировать") if p["blocked"] else L("Block", "Заблокировать"),
                    f"person:{uid}:blocked:{int(not p['blocked'])}",
                )
            )
        rows += [buttons, [b(L("‹ Users", "‹ Пользователи"), "users")]]
        return text, rows

    def journal(self, page):
        rows = self.db.rows("SELECT * FROM journal ORDER BY id DESC LIMIT 11 OFFSET ?", (page * 10,))
        lines = [L("📋 Events · UTC", "📋 Журнал · UTC")]
        for r in rows[:10]:
            lines.append(f"{r['stamp'][5:16]} · {r['uid']} · {L(*KINDS[r['kind']])} ×{r['amount']}")
            if r["slug"]:
                lines.append("https://t.me/addstickers/" + r["slug"])
        return "\n".join(lines), pages("journal", page, len(rows) > 10) + [[b(tr("refresh"), "journal")]]

    def alerts(self):
        db, uid = self.db, self.lib.cfg.admin_user_id
        rows = [[toggle(L(*v), k, enabled(db, uid, k))] for k, v in KINDS.items()]
        rows += money_rows(db, "alerts")
        rows.append([b("🧠 DeepSeek · Usage", "usage")])
        return (
            L(
                "🔔 Private notifications · tap to toggle\nHigh activity = 20 updates in 60 seconds.",
                "🔔 Личные уведомления · нажми для переключения\nВысокая активность — 20 действий за минуту.",
            ),
            rows,
        )

    def settings(self):
        db = self.db
        rows = [[toggle(L("Maintenance", "Техработы"), "switch:maintenance", db.setting("maintenance"))]]
        for k, v in {**names(), "ai": "DeepSeek Flash"}.items():
            rows.append([toggle(v, "switch:" + k, not db.setting("disable_" + k))])
        rows += [
            [
                b(
                    L("Stickers per day", "Стикеров в сутки") + f" · {db.setting('sticker_limit') or '∞'}",
                    "ask:sticker_limit",
                )
            ],
            [
                b(
                    L("Requests per day", "Запросов в сутки")
                    + f" · {db.setting('ai_limit',self.lib.cfg.ai_daily_limit)}",
                    "ask:ai_limit",
                )
            ],
        ]
        return (
            L(
                "⚙️ Global controls\nMaintenance keeps admin access.",
                "⚙️ Общие настройки\nПри техработах администратор сохраняет доступ.",
            ),
            rows,
        )

    async def health(self):
        async def probe(url):
            try:
                async with httpx.AsyncClient(timeout=5, proxy=os.getenv("TG_PROXY") or None) as client:
                    res = await client.get(url)
                    return f"HTTP {res.status_code}"
            except httpx.HTTPError:
                return "⚠️"

        cfg = self.lib.cfg
        seven, tiktok, amount = await asyncio.gather(
            probe("https://api.7tv.app/v3/emote-sets/global"),
            probe("https://www.tiktok.com/"),
            balance(cfg.deepseek_key, currency(self.db)),
        )
        lines = ["Telegram ✅", "SQLite ✅", f"7TV · {seven}", f"TikTok · {tiktok}", f"DeepSeek · {amount}"]
        for exe in (cfg.ffmpeg_path, "ffprobe", "curl"):
            lines.append(f"{exe} · " + ("✅" if shutil.which(exe) else "⚠️"))
        lines.append(
            L(
                "HTTP checks only. Imports may still fail.",
                "HTTP-проверка доступности сайтов не гарантирует импорт.",
            )
        )
        return "\n".join(lines), [[b(tr("refresh"), "health")]]

    def ask(self, field, target):
        prompts = {
            "find": L("Send ID or @username.", "Пришли ID или @ник."),
            "broadcast": L(
                "Send text or one photo, GIF, video or file with an optional caption. "
                "You'll see a preview before sending.",
                "Пришли текст или одно фото, GIF, видео или файл. Можно добавить подпись. "
                "Перед отправкой покажу пост и число получателей.",
            ),
            "threshold": L(
                f"Send a positive amount in {target}, e.g. 5 or 2.50. Alerts trigger below this amount.",
                f"Пришли сумму в {target}, например 5 или 2,50. Уведомление придёт, если баланс станет ниже этой суммы.",
            ),
            "ai": L(
                "AI requests per day. 0 disables new requests.",
                "Запросов ИИ в сутки. 0 отключает новые запросы.",
            ),
            "stickers": L(
                "Stickers per day. 0 means unlimited.", "Стикеров в сутки. 0 снимает ограничение."
            ),
        }
        key = {"ai_limit": "ai", "sticker_limit": "stickers"}.get(field, field)
        text = prompts[key]
        if target and field != "threshold":
            text += f"\nID {target} · " + L("Send - to inherit.", "Пришли - для возврата к общему лимиту.")
        self.pending = (field, target, time.monotonic() + 600)
        return text, []

    async def preview_post(self, msg, expires):
        retry = ("broadcast", None, expires)
        if msg.media_group_id or not (msg.text or msg.photo or msg.animation or msg.video or msg.document):
            self.pending = retry
            await msg.answer(
                L("Send a single message with text, a photo, GIF, video or file. Albums aren't supported.",
                  "Пришли одно сообщение с текстом, фото, GIF, видео или файлом. Альбомы пока не поддерживаются."),
                reply_markup=keyboard([back()]),
            )
            return
        audience = self.db.audience(self.lib.cfg)
        if not audience:
            await msg.answer(
                L("No eligible recipients. The administrator is excluded.",
                  "Некому отправить рассылку. Администратор не входит в список получателей."),
                reply_markup=keyboard([back()]),
            )
            return
        try:
            await send_post(self.lib.bot, msg.chat.id, msg)
        except (TelegramAPIError, asyncio.TimeoutError):
            self.pending = retry
            await msg.answer(
                L("Couldn't preview this post. Try a shorter caption or another file.",
                  "Не удалось показать пост. Попробуй сократить подпись или прислать другой файл."),
                reply_markup=keyboard([back()]),
            )
            return
        nonce = secrets.token_hex(8)
        title = L("Preview above · recipients", "Предпросмотр выше · получателей")
        rows = [[b(L("Confirm send", "Подтвердить отправку"), "send:" + nonce)],
                [b(L("Replace post", "Заменить пост"), "broadcast")]]
        await self.show(msg, (f"{title} · {len(audience)}", rows), False)
        self.preview = (nonce, msg, audience, time.monotonic() + 600)

    async def input(self, msg):
        cfg, db = self.lib.cfg, self.db
        if msg.from_user.id != cfg.admin_user_id or msg.chat.id != cfg.admin_user_id:
            return False
        if self.preview and (time.monotonic() >= self.preview[3] or (msg.text or "").strip() == "/cancel"):
            self.preview = None
        if not self.pending:
            return False
        field, target, expires = self.pending
        self.pending = None
        text = (msg.text or "").strip()
        if text.startswith("/"):
            return False
        if time.monotonic() > expires or (not text and field != "broadcast"):
            await msg.answer(tr("expired"), reply_markup=keyboard([back()]))
            return True
        if field == "broadcast":
            await self.preview_post(msg, expires)
            return True
        if field == "find":
            uid = (
                int(text)
                if text.isdecimal() and len(text) <= 16
                else db.scalar(
                    "SELECT uid FROM people WHERE username=? COLLATE NOCASE ORDER BY last_seen DESC LIMIT 1",
                    (text.lstrip("@"),),
                )
            )
            result = self.user(uid)
        elif field == "threshold":
            if target != currency(db):
                result = self.alerts()
            elif re.fullmatch(r"[0-9]{1,7}([.,][0-9]{1,2})?", text) and Decimal(text.replace(",", ".")) > 0:
                amount = Decimal(text.replace(",", "."))
                db.set_setting(threshold_key(target), int(amount * 100))
                db.set_setting(f"warned_{cfg.admin_user_id}_{target}", 0)
                title, rows = self.alerts()
                state = tr("on" if enabled(db, cfg.admin_user_id, "low") else "off")
                result = (f"✓ {amount:.2f} {target} · {L(*KINDS['low'])} · {state}\n\n" + title, rows)
            else:
                result = self.ask(field, target)
        elif (
            (target and text == "-")
            or (
                text.isdecimal()
                and len(text) <= 7
                and int(text) <= 1000000
            )
        ):
            if target:
                db.edit_person(target, field, None if text == "-" else int(text))
                result = self.user(target)
            else:
                db.set_setting(field, int(text))
                result = self.settings()
        else:
            result = self.ask(field, target)
        await self.show(msg, result, False)
        return True

    async def show(self, msg, result, edit=True, root=False):
        text, rows = result
        show = msg.edit_text if edit else msg.answer
        await show(
            text, reply_markup=keyboard(rows + ([] if root else [back()])), disable_web_page_preview=True
        )

    async def handle(self, msg, user, action="home", edit=True):
        cfg, db = self.lib.cfg, self.db
        if user.id != cfg.admin_user_id or msg.chat.id != user.id:
            return
        self.pending = None
        op, *parts = action.split(":")
        uid = user.id
        if op != "send":
            self.preview = None
        if op == "home":
            result = self.home()
        elif op == "usage":
            result = await self.usage()
        elif op == "health":
            result = await self.health()
        elif op in ("alerts", "stats", "settings"):
            result = getattr(self, op)()
        elif op in ("users", "journal") and (
            not parts or len(parts) == 1 and parts[0].isdigit() and len(parts[0]) <= 7
        ):
            result = getattr(self, op)(int(parts[0]) if parts else 0)
        elif op == "user" and len(parts) in (1, 2) and all(v.isdigit() and len(v) <= 16 for v in parts):
            result = self.user(*map(int, parts))
        elif (
            op == "person"
            and len(parts) == 3
            and parts[0].isdecimal()
            and len(parts[0]) <= 16
            and parts[1] in ("vip", "blocked")
            and parts[2] in ("0", "1")
        ):
            target = int(parts[0])
            if not (target == uid and parts[1] == "blocked"):
                db.edit_person(target, parts[1], int(parts[2]))
            result = self.user(target)
        elif (
            op == "switch"
            and len(parts) == 2
            and parts[0] in (*SOURCES, "ai", "maintenance")
            and parts[1] in ("0", "1")
        ):
            key, val = parts
            if key == "maintenance":
                db.set_setting(key, int(val))
            else:
                db.set_setting("disable_" + key, 1 - int(val))
            result = self.settings()
        elif op == "currency" and len(parts) == 2 and parts[0] in ("CNY", "USD") and parts[1] in ("alerts", "usage"):
            if currency(db) != parts[0]:
                db.set_setting("use_usd", int(parts[0] == "USD"))
                db.set_setting(f"warned_{uid}_{parts[0]}", 0)
            result = await self.usage() if parts[1] == "usage" else self.alerts()
        elif op == "ask" and parts == ["threshold", currency(db)]:
            result = self.ask("threshold", parts[1])
        elif op in KINDS and parts in (["0"], ["1"]):
            if op in ("starts", "stickers"):
                db.alerts(uid, (op, parts[0]))
            else:
                db.set_setting(f"alert_{uid}_{op}", int(parts[0]))
                if op == "low" and parts[0] == "1":
                    db.set_setting(f"warned_{uid}_{currency(db)}", 0)
            result = self.alerts()
        elif (
            op == "ask"
            and len(parts) == 1
            and parts[0] in ("ai_limit", "sticker_limit", "find")
        ):
            result = self.ask(parts[0], None)
        elif (
            op == "ask"
            and len(parts) == 2
            and parts[0] in ("ai", "stickers")
            and parts[1].isdecimal()
            and len(parts[1]) <= 16
            and db.person(int(parts[1]))
        ):
            result = self.ask(parts[0], int(parts[1]))
        elif op == "broadcast":
            if self.task and not self.task.done():
                result = (L("Sending…", "Идёт отправка…"), [[b(tr("stop"), "stop")]])
            else:
                result = self.ask("broadcast", None)
        elif (
            op == "send"
            and self.preview
            and parts == [self.preview[0]]
            and self.preview[3] > time.monotonic()
            and (not self.task or self.task.done())
        ):
            _, post, audience, _ = self.preview
            self.preview = None
            self.stop = False
            await self.show(msg, (L("Sending…", "Идёт отправка…"), [[b(tr("stop"), "stop")]]))
            self.task = asyncio.create_task(self.deliver(msg, post, audience))
            return
        elif op == "stop":
            self.stop = True
            return
        else:
            result = (tr("expired"), [])
        await self.show(msg, result, edit, op == "home")

    async def deliver(self, msg, post, audience):
        sent = failed = 0
        cfg = self.lib.cfg
        for uid in audience:
            if self.stop:
                break
            if not cfg.is_user_allowed(uid) or self.db.person(uid)["blocked"]:
                continue
            try:
                await send_post(self.lib.bot, uid, post)
                sent += 1
            except TelegramRetryAfter as exc:
                failed += 1
                for _ in range(exc.retry_after):
                    if self.stop:
                        break
                    await asyncio.sleep(1)
            except (TelegramAPIError, asyncio.TimeoutError):
                failed += 1
            await asyncio.sleep(0.08)
        report = L("Delivered {} · Errors {} · Skipped {}", "Доставлено {} · Ошибок {} · Пропущено {}")
        with suppress(TelegramAPIError):
            text = report.format(sent, failed, len(audience) - sent - failed)
            await msg.answer(text, reply_markup=keyboard([back()]))
