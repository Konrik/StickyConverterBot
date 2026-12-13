from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from weakref import WeakValueDictionary

import emoji
from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

from . import admin
from .panel import Panel
from .converter import ConversionError
from .i18n import tr, use_language
from .packs import Collection, Library
from .seventv import SET_URL_RE, EmoteInfo, SevenTVError, extract_emote_requests
from .storage import OwnerSettings, PackRecord

log = logging.getLogger(__name__)


def commands(is_admin=False) -> list[BotCommand]:
    return [
        BotCommand(command=cmd, description=tr(cmd))
        for cmd in (
            "start",
            "language",
            "packs",
            "new",
            "file",
            "tiktok",
            "import",
            "emoji",
            "mode",
            "cancel",
            "help",
            *(("admin",) if is_admin else ()),
        )
    ]


COMMANDS = commands()


def btn(label: str, action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=label, callback_data=action)


def keyboard(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


def open_pack(pack: PackRecord) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=tr("open_pack", pack.title)[:64], url=f"https://t.me/addstickers/{pack.name}"
    )


def menu():
    return [btn(tr("my_packs"), "packs:0"), btn(tr("new_pack"), "new")]


def cancel_button():
    return keyboard([btn(tr("cancel_button"), "cancel")])


async def choose_language(msg: Message):
    await msg.answer(
        "Choose your language\nВыберите язык",
        reply_markup=keyboard([btn("English", "lang:en"), btn("Русский", "lang:ru")]),
    )


@dataclass
class Job:
    user_id: int
    stopped: bool = False


@dataclass
class Naming:
    suggestion: str
    nonce: str
    links: list[tuple[str, str | None]] | None = None
    set_id: str | None = None


def suggested_title(user: User) -> str:
    author = f"@{user.username}" if user.username else user.first_name
    return f"7TV Stickers by {author}"[:50].strip()


def reason(exc: Exception) -> str:
    if isinstance(exc, (SevenTVError, ConversionError)):
        return str(exc)[:180]
    if isinstance(exc, TelegramRetryAfter):
        return tr("retry", exc.retry_after)
    if isinstance(exc, TelegramBadRequest):
        err = exc.message.lower().replace("_", " ")
        if "emoji" in err:
            return tr("emoji_rejected")
        if "stickerset invalid" in err or "sticker set not found" in err:
            return tr("missing_pack")
        return tr("rejected")
    if isinstance(exc, TelegramAPIError):
        return tr("offline")
    return tr("failed")


class Dialog:
    def __init__(self, library: Library):
        from .studio import Studio

        self.lib = library
        self.panel = Panel(library)
        self.bursts = {}
        self.studio = Studio(self)
        self.locks = WeakValueDictionary()
        self.jobs: dict[str, Job] = {}
        self.manual_links = {}
        self.drafts: dict[int, Collection] = {}
        self.naming: dict[int, Naming] = {}
        self.router = Router()
        self.router.message.register(self.message, F.chat.type == "private")
        self.router.callback_query.register(self.button, F.message.chat.type == "private")

    async def packs(self, msg: Message, owner: OwnerSettings, user: User, page: int = 0):
        packs = self.lib.db.list_packs(owner.owner_key)[::-1]
        hidden = self.lib.db.list_packs(owner.owner_key, hidden=True)
        if not packs and not hidden:
            return await self.first_pack(msg, user)
        start = page * 6
        rows = []
        for pack in packs[start : start + 6]:
            try:
                await self.lib.refresh(pack)
            except TelegramBadRequest as exc:
                if (
                    "stickerset_invalid" not in exc.message.lower()
                    and "not found" not in exc.message.lower()
                ):
                    raise
                rows.append([btn(tr("unavailable_pack", pack.title)[:64], f"hide:{pack.id}")])
                continue
            row = [btn(f"{pack.title} · {self.lib.db.pack_size(pack.name)}/120"[:64], f"card:{pack.id}")]
            if pack.is_active:
                row.append(btn(tr("active"), f"card:{pack.id}"))
            else:
                row.append(btn(tr("select"), f"use:{pack.id}"))
            rows.append(row)
        moves = []
        if page:
            moves.append(btn(tr("back"), f"packs:{page-1}"))
        if start + 6 < len(packs):
            moves.append(btn(tr("next"), f"packs:{page+1}"))
        if moves:
            rows.append(moves)
        rows.append([btn(tr("new_pack"), "new"), btn(tr("file"), "file")])
        rows.append([btn(tr("import"), "tg"), btn("TikTok", "tiktok")])
        if hidden:
            rows.append([btn(tr("hidden"), "hidden:0")])
        await msg.answer(tr("choose_pack"), reply_markup=keyboard(*rows))

    async def first_pack(self, msg: Message, user: User):
        draft = self.drafts.get(user.id)
        if draft:
            await msg.answer(tr("draft", draft.title), reply_markup=cancel_button())
            return
        await self.ask_name(msg, user, first=True)

    async def ask_name(
        self, msg: Message, user: User, *, first=False, links=None, set_id=None, invalid=False
    ):
        uid = user.id
        self.drafts.pop(uid, None)
        state = self.naming.get(uid)
        if state is None:
            state = Naming(suggested_title(user), secrets.token_hex(6))
            self.naming[uid] = state
        if links or set_id:
            state.links, state.set_id = links, set_id
        question = tr("first_name") if first else tr("new_name")
        if invalid:
            question = tr("invalid_name")
        if state.links or state.set_id:
            question += tr("saved_link")
        elif self.studio.inputs.get(uid, (None, None))[1] == "name":
            question += tr("saved_media")
        await msg.answer(
            question + tr("name_hint"),
            reply_markup=keyboard(
                [btn(state.suggestion, f"suggest:{state.nonce}")], [btn(tr("cancel_button"), "cancel")]
            ),
        )

    async def name_pack(self, msg: Message, user: User, owner: OwnerSettings, title: str):
        uid = user.id
        title = " ".join(title.split())
        if not 1 <= len(title) <= 50:
            return await self.ask_name(msg, user, invalid=True)
        state = self.naming.pop(uid, None)
        self.drafts[uid] = Collection(secrets.token_hex(10), title)
        if await self.studio.named(msg, user, owner, self.drafts[uid]):
            return
        if state and state.links:
            return await self.add_links(msg, uid, owner, state.links)
        if state and state.set_id:
            return await self.import_set(msg, uid, owner, state.set_id, confirmed=False)
        await msg.answer(
            tr("named", title),
            reply_markup=keyboard(
                [btn(tr("file"), "file"), btn(tr("import"), "tg")],
                [btn("TikTok", "tiktok"), btn(tr("cancel_button"), "cancel")]
            ),
        )

    async def add_links(self, msg: Message, uid: int, owner: OwnerSettings, links):
        if self.lib.db.emoji_mode(uid) == "manual" and any(not e for _, e in links):
            self.manual_links[uid] = (time.monotonic() + 1800, links)
            return await msg.answer(tr("manual_prompt"), reply_markup=cancel_button())
        key = owner.owner_key
        self.jobs[key] = Job(uid)
        try:
            target = self.drafts.get(uid) or self.lib.active(owner)
            status = await msg.answer(tr("preparing_many") if len(links) > 1 else tr("preparing"))
            await self.batch(status, owner, target, links)
        finally:
            self.jobs.pop(key, None)

    async def cancel(self, msg: Message, uid: int):
        self.manual_links.pop(uid, None)
        job = self.jobs.get(self.lib.cfg.owner_key_for(uid))
        if job and job.user_id == uid:
            job.stopped = True
            await msg.answer(tr("stopping"))
        else:
            self.studio.cancel(uid)
            self.drafts.pop(uid, None)
            self.naming.pop(uid, None)
            await msg.answer(tr("cancelled"), reply_markup=keyboard(menu()))

    async def welcome(self, msg: Message, user: User, owner: OwnerSettings, *, show_help=False):
        current = self.lib.db.get_active_pack(owner.owner_key)
        if current:
            with suppress(TelegramAPIError):
                await self.lib.refresh(current)
        if not show_help and owner.owner_key not in self.jobs:
            if not current or user.id in self.drafts:
                return await self.first_pack(msg, user)
            if user.id in self.naming:
                return await self.ask_name(msg, user)
        note = tr("current", current.title) if current else ""
        if self.lib.cfg.shared_pack_mode:
            note += tr("shared")
        if show_help:
            note += tr("commands")
        await msg.answer(
            tr("guide") + note + tr("media_hint"),
            reply_markup=keyboard(menu(), [btn(tr("file"), "file"), btn(tr("import"), "tg")], [btn("TikTok", "tiktok")]),
            disable_web_page_preview=True,
        )

    async def dispatch(self, event, handler, *args):
        uid = event.from_user.id
        msg = event.message if isinstance(event, CallbackQuery) else event
        key = self.lib.cfg.owner_key_for(uid)
        db, cfg = self.lib.db, self.lib.cfg
        if not isinstance(msg, Message) or msg.chat.id != uid:
            return
        if not cfg.is_user_allowed(uid):
            return await handler(event, *args)
        denied = db.denial(uid, cfg)
        if denied:
            if isinstance(event, CallbackQuery):
                return await event.answer(tr(denied), show_alert=True)
            return await msg.answer(tr(denied))
        counts = Counter()
        if db.visit(event.from_user):
            counts["new"] += 1
        now = time.monotonic()
        start, amount = self.bursts.get(uid,(now,0))
        if now-start>=60:
            start,amount = now,0
        self.bursts[uid] = (start,amount+1)
        if amount==19:
            counts["burst"] += 1
        if len(self.bursts)>1000:
            self.bursts = {k:v for k,v in self.bursts.items() if now-v[0]<60}
        counter_token = admin.counters.set(counts)
        lock = self.locks.setdefault(key, asyncio.Lock())
        events = {}
        token = admin.activity.set(events)
        try:
            if (
                getattr(event, "data", None) == "cancel" or getattr(event, "text", "") == "/cancel"
            ) and key in self.jobs:
                return await handler(event, *args)
            async with lock:
                # Another operation may have blocked the user while this update waited.
                if db.denial(uid, cfg):
                    return
                self.studio.expire()
                await handler(event, *args)
        except (SevenTVError, ConversionError, TelegramAPIError) as exc:
            if isinstance(exc, ConversionError):
                counts["errors"] += 1
            if isinstance(msg, Message):
                if isinstance(exc, TelegramBadRequest) and "message is not modified" in exc.message.lower():
                    return
                await msg.answer(reason(exc))
        finally:
            admin.activity.reset(token)
            started = (isinstance(event, Message) and bool((event.text or "").strip())
                       and event.text.split(maxsplit=1)[0].split("@")[0].lower() == "/start"
                       and self.lib.cfg.is_user_allowed(uid))
            admin.counters.reset(counter_token)
            if started:
                counts["starts"] += 1
            await admin.notify(self.lib, event.from_user, counts, events)

    async def button(self, call: CallbackQuery):
        with use_language(self.lib.db.get_language(call.from_user.id)):
            await self.dispatch(call, self.handle_button)

    async def handle_button(self, call: CallbackQuery):
        uid, msg = call.from_user.id, call.message
        if not isinstance(msg, Message) or msg.chat.id != uid or not self.lib.cfg.is_user_allowed(uid):
            await call.answer(tr("denied"), show_alert=True)
            return
        action, _, value = (call.data or "").partition(":")
        if action == "admin":
            if uid != self.lib.cfg.admin_user_id:
                return await call.answer(tr("denied"), show_alert=True)
            await call.answer()
            return await self.panel.handle(msg, call.from_user, value)
        owner = self.lib.owner(uid)
        if action == "lang" and value in ("en", "ru"):
            self.lib.db.set_language(uid, value)
            with use_language(value):
                await call.answer()
                with suppress(TelegramAPIError):
                    await msg.edit_text(tr("language_set"))
                with suppress(TelegramAPIError):
                    await self.lib.bot.set_my_commands(commands(uid == self.lib.cfg.admin_user_id),
                                                       scope=BotCommandScopeChat(chat_id=uid))
                await self.welcome(msg, call.from_user, owner)
            return
        if action != "cancel" and owner.owner_key in self.jobs:
            await call.answer(tr("wait"), show_alert=True)
            return
        await call.answer()
        # A second tap can arrive while Telegram acknowledges the first callback.
        if action != "cancel" and owner.owner_key in self.jobs:
            return
        if action == "cancel":
            await self.cancel(msg, uid)
            with suppress(TelegramAPIError):
                await msg.edit_reply_markup(reply_markup=None)
        elif action == "em" and value in ("auto", "fixed", "manual"):
            if value == "auto" and self.lib.db.setting("disable_ai"):
                return await msg.answer(tr("ai_disabled"))
            if value == "auto" and not self.lib.cfg.deepseek_key:
                return await msg.answer(tr("ai_off"))
            self.lib.db.set_emoji_mode(uid, value)
            self.manual_links.pop(uid, None)
            await msg.edit_text(tr("mode_saved", tr("em_" + value)))
        elif action == "tiktok":
            await msg.answer(tr("tt_prompt"))
        elif action in {"file", "tg", "card", "hide", "hidden", "restore", "x"}:
            await self.studio.button(msg, call.from_user, owner, action, value)
        elif action == "new":
            self.studio.clear_input(uid)
            await self.ask_name(msg, call.from_user)
        elif action == "suggest":
            state = self.naming.get(uid)
            if not state or state.nonce != value:
                await msg.answer(tr("expired"))
                return
            await self.name_pack(msg, call.from_user, owner, state.suggestion)
            with suppress(TelegramAPIError):
                await msg.edit_reply_markup(reply_markup=None)
        elif action == "packs" and value.isdigit():
            await self.packs(msg, owner, call.from_user, int(value))
        elif action == "use" and value.isdigit():
            pack = next((p for p in self.lib.db.list_packs(owner.owner_key) if p.id == int(value)), None)
            if pack:
                self.drafts.pop(uid, None)
                self.naming.pop(uid, None)
                self.studio.clear_input(uid)
                await self.lib.refresh(pack)
                self.lib.db.set_active_pack(owner.owner_key, pack.id)
                await msg.answer(tr("selected", pack.title), reply_markup=keyboard([open_pack(pack)]))
        elif action == "import" and value.isalnum() and len(value) <= 32:
            if uid in self.naming or (
                uid not in self.drafts and not self.lib.db.get_active_pack(owner.owner_key)
            ):
                return await self.ask_name(msg, call.from_user, first=True, set_id=value)
            await self.import_set(msg, uid, owner, value, confirmed=True)
        elif action == "mode" and value in ("speedup", "trim") and owner.owner_user_id == uid:
            self.lib.db.update_owner_settings(owner.owner_key, long_anim_mode=value)
            await msg.answer(tr("will_speed") if value == "speedup" else tr("will_trim"))

    async def message(self, msg: Message):
        if not msg.from_user:
            return
        language = self.lib.db.get_language(msg.from_user.id)
        with use_language(language):
            await self.dispatch(msg, self.handle_message, language)

    async def handle_message(self, msg: Message, language: str | None):
        uid = msg.from_user.id
        if not self.lib.cfg.is_user_allowed(uid):
            await msg.answer(tr("restricted", uid))
            return
        if await self.panel.input(msg):
            return
        pending = self.manual_links.pop(uid, None)
        if msg.photo or msg.document or msg.animation or msg.video or msg.sticker:
            return await self.studio.receive(msg, self.lib.owner(uid))
        text = (msg.text or msg.caption or "").strip()
        for entity in msg.entities or msg.caption_entities or []:
            if entity.type == "text_link" and entity.url:
                text += "\n" + entity.url
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@")[0] if parts else ""
        arg = parts[1].strip() if len(parts) == 2 else ""
        if cmd == "/admin":
            if uid != self.lib.cfg.admin_user_id or msg.chat.id != uid:
                return await msg.answer(tr("denied"))
            return await self.panel.handle(msg,msg.from_user,edit=False)
        if cmd == "/language" or (cmd == "/start" and language is None):
            return await choose_language(msg)
        owner = self.lib.owner(uid)
        key = owner.owner_key
        if cmd in ("/start", "/help"):
            return await self.welcome(msg, msg.from_user, owner, show_help=cmd == "/help")
        if cmd == "/cancel":
            return await self.cancel(msg, uid)
        if key in self.jobs:
            await msg.answer(tr("busy"))
            return
        if cmd == "/packs":
            return await self.packs(msg, owner, msg.from_user)
        if cmd == "/tiktok" and not arg:
            return await msg.answer(tr("tt_prompt"))
        if cmd in ("/file", "/import"):
            return await self.studio.instructions(msg, cmd == "/file")
        if cmd == "/new":
            self.studio.clear_input(uid)
            if arg:
                return await self.name_pack(msg, msg.from_user, owner, arg)
            return await self.ask_name(msg, msg.from_user)
        if cmd == "/emoji" and not arg:
            db = self.lib.db
            return await msg.answer(
                tr("emoji_settings", tr("em_" + db.emoji_mode(uid)), owner.default_emoji,
                   db.ai_remaining(uid, db.limits(uid,self.lib.cfg)[0])),
                reply_markup=keyboard(*[[btn(tr("em_" + m), "em:" + m)] for m in ("auto", "fixed", "manual")]),
            )
        if cmd in ("/mode", "/emoji") and uid != owner.owner_user_id:
            await msg.answer(tr("owner_only"))
            return
        if cmd == "/mode":
            mode = tr("speed_mode") if owner.long_anim_mode == "speedup" else tr("trim_mode")
            await msg.answer(
                tr("mode_prompt", mode),
                reply_markup=keyboard(
                    [btn(tr("speed_button"), "mode:speedup"), btn(tr("trim_button"), "mode:trim")]
                ),
            )
            return
        if cmd == "/emoji":
            if not emoji.is_emoji(arg):
                await msg.answer(tr("emoji_prompt", owner.default_emoji))
                return
            self.lib.db.update_owner_settings(key, default_emoji=arg)
            self.lib.db.set_emoji_mode(uid, "fixed")
            await msg.answer(tr("emoji_set", arg))
            return

        if await self.studio.text(msg, owner, text):
            return
        if pending and emoji.is_emoji(text) and pending[0] > time.monotonic():
            return await self.add_links(msg, uid, owner, [(s, e or text) for s, e in pending[1]])
        links = extract_emote_requests(text)
        sets = SET_URL_RE.findall(text)
        first = uid not in self.drafts and not self.lib.db.get_active_pack(key)
        if len(sets) > 1 or (sets and links):
            await msg.answer(tr("one_set"))
        elif len(links) > 10:
            await msg.answer(tr("limit"))
        elif (links or sets) and (first or uid in self.naming):
            await self.ask_name(
                msg, msg.from_user, first=first, links=links, set_id=sets[0] if sets else None
            )
        elif sets:
            await self.import_set(msg, uid, owner, sets[0], confirmed=False)
        elif links:
            await self.add_links(msg, uid, owner, links)
        elif uid in self.naming and text and not text.startswith("/") and "7tv.app/" not in text.lower():
            await self.name_pack(msg, msg.from_user, owner, text)
        elif first or uid in self.naming:
            await self.ask_name(msg, msg.from_user, first=first)
        else:
            await msg.answer(tr("example"), reply_markup=keyboard(menu()))

    async def import_set(
        self, msg: Message, uid: int, owner: OwnerSettings, set_id: str, confirmed: bool
    ):
        self.lib.check_upload(uid, "7tv")
        key = owner.owner_key
        self.jobs[key] = Job(uid)
        try:
            if confirmed:
                await msg.edit_text(tr("loading"))
            try:
                canonical, title, items = await self.lib.api.fetch_set(set_id)
            except SevenTVError as exc:
                await msg.answer(str(exc))
                return
            existing = self.lib.db.collection_parts(key, "set-" + canonical)
            if existing:
                title = existing[0].title
            elif uid in self.drafts:
                title = self.drafts[uid].title
            if not confirmed:
                await msg.answer(
                    tr("preview", title, len(items)),
                    reply_markup=keyboard(
                        [
                            btn(tr("import_button"), f"import:{canonical}"),
                            btn(tr("cancel_button"), "cancel"),
                        ]
                    ),
                )
                return
            await self.batch(
                msg, owner, Collection("set-" + canonical, title), [(item, None) for item in items]
            )
        finally:
            self.jobs.pop(key, None)

    async def batch(
        self,
        msg: Message,
        owner: OwnerSettings,
        target: Collection,
        entries: list[tuple[str | EmoteInfo, str | None]],
    ):
        job = self.jobs[owner.owner_key]
        parts = await self.lib.refresh_target(owner, target)
        if parts:
            target = Collection(target.key, parts[0].title, target.preferred)
        last_added = None
        counts = Counter()
        packs = {}
        failures = []
        ai_error = ""
        long_mode = None
        total = len(entries)
        last_update = 0
        for index, (source, symbol) in enumerate(entries):
            if job.stopped:
                break
            if total > 1 and time.monotonic() - last_update > 5:
                with suppress(TelegramAPIError):
                    await msg.edit_text(
                        tr("progress", target.title, index, total, counts["created"] + counts["added"]),
                        reply_markup=keyboard([btn(tr("stop"), "cancel")]),
                    )
                last_update = time.monotonic()
            try:
                result = await self.lib.add(owner, target, source, symbol, uid=job.user_id)
            except Exception as exc:
                if isinstance(exc, ConversionError):
                    admin.count_event("errors")
                if self.lib.db.upload_guard(job.user_id,self.lib.cfg,"7tv"):
                    failures.append(reason(exc))
                    break
                log.warning("Ошибка обработки %s (%s)", index + 1, type(exc).__name__)
                name = source.name if isinstance(source, EmoteInfo) else tr("link", index + 1)
                failures.append(f"{name} — {reason(exc)}")
                if isinstance(exc, TelegramRetryAfter) or len(failures) >= 5 and not packs:
                    break
                continue
            self.drafts.pop(job.user_id, None)
            counts[result.status] += 1
            ai_error = result.ai_error or ai_error
            packs[result.pack.name] = result.pack
            if result.file_id:
                if total > 1 and isinstance(source, str):
                    await self.studio.send_result(msg, result.file_id)
                else:
                    last_added = result.file_id
            long_mode = result.long_mode

        if total == 1 and packs:
            pack = next(iter(packs.values()))
            if counts["created"]:
                text = tr("created", pack.title)
            elif counts["duplicate"]:
                text = tr("duplicate", pack.title)
            else:
                text = tr("added", pack.title)
            if long_mode:
                text += tr("sped_up" if long_mode == "speedup" else "trimmed")
        elif total == 1:
            text = failures[0] if failures else tr("upload_cancelled")
        else:
            processed = sum(counts.values()) + len(failures)
            heading = tr("done") if processed == total else tr("stopped", processed, total)
            text = tr(
                "summary",
                heading,
                target.title,
                counts["created"] + counts["added"],
                counts["duplicate"],
                len(failures),
            )
            if failures:
                text += "\n" + "\n".join(failures[:3]) + tr("resend")
        if ai_error:
            text += "\n" + tr(ai_error) + " " + tr("ai_fallback", owner.default_emoji)
        rows = [[open_pack(p)] for p in list(packs.values())[:6]]
        if len(packs) > 6:
            text += tr("more")
        rows.append(menu())
        try:
            await msg.edit_text(text, reply_markup=keyboard(*rows))
        except TelegramAPIError:
            await msg.answer(text, reply_markup=keyboard(*rows))
        if last_added:
            await self.studio.send_result(msg, last_added)
