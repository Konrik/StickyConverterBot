"""Private, expiring confirmations for media, Telegram imports and pack actions."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import secrets
import time
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass, field

import emoji
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, Sticker

from .dialog import Job, btn, keyboard, menu, open_pack, reason
from .admin import count_event
from . import tiktok_comment as tiktok
from .converter import ConversionError
from .i18n import tr
from .management import Management
from .media import FILE_LIMIT, convert_file
from .packs import Collection, sticker_format
from .seventv import SevenTVError, extract_first_emoji

PACK_URL = re.compile(
    r"(?<![\w./-])(?:https?://)?(?:t\.me|telegram\.me)/addstickers/([a-z][a-z0-9_]{0,63})(?!\w)", re.I
)


@dataclass
class Flow:
    user: int
    expires: float = field(default_factory=lambda: time.monotonic() + 1800)
    token: str = ""
    allowed: set = field(default_factory=set)
    target: Collection | None = None
    source: str = ""
    source_name: str = ""
    items: list[Sticker] = field(default_factory=list)
    original: str = ""
    tiktok_urls: tuple[str, ...] = ()
    duration: float = 0
    start: float = 0
    mode: str = ""
    symbol: str = ""
    automatic: list[str] = field(default_factory=list)
    ai_error: str = ""
    hashes: dict = field(default_factory=dict)
    moving: bool = False
    selected: dict = field(default_factory=dict)
    signature: tuple = ()
    waiting_for_name: bool = False

    def button(self, label, action):
        self.allowed.add(action)
        return btn(label[:64], f"x:{self.token}:{action}")


def counts(items):
    formats = Counter(sticker_format(s) for s in items)
    return tr("breakdown", formats["static"], formats["animated"], formats["video"])


def split_counts(sizes, amount):
    result = list(sizes)
    for i, size in enumerate(sizes):
        delta = min(max(0, 120 - size), amount)
        result[i] += delta
        amount -= delta
    while amount:
        result.append(min(120, amount))
        amount -= result[-1]
    return result


class Studio(Management):
    flow_type = Flow
    counts = staticmethod(counts)

    def __init__(self, dialog):
        self.dialog = dialog
        self.lib = dialog.lib
        self.db = self.lib.db
        self.flows = {}
        self.tiktok_slots = asyncio.Semaphore(2)
        self.inputs = {}

    def expire(self):
        for f in list(self.flows.values()):
            if f.expires <= time.monotonic():
                self.drop(f)

    def drop(self, f):
        self.flows.pop(f.token, None)
        if self.inputs.get(f.user, (None,))[0] is f:
            self.clear_input(f.user)

    def clear_input(self, uid):
        self.inputs.pop(uid, None)

    def cancel(self, uid):
        for f in list(self.flows.values()):
            if f.user == uid:
                self.drop(f)

    def renew(self, f):
        self.drop(f)
        f.token = secrets.token_hex(7)
        f.allowed.clear()
        self.flows[f.token] = f

    def dismiss(self, f):
        return [f.button(tr("cancel_button"), "dismiss")]

    async def instructions(self, msg, file):
        await msg.answer(tr("file_prompt" if file else "import_prompt"))

    async def send_result(self, msg, file_id):
        # A failed chat preview must not turn a successful addition into a retry.
        with suppress(TelegramAPIError):
            await msg.answer_sticker(file_id)

    async def named(self, msg, user, owner, target):
        flow, action = self.inputs.get(user.id, (None, None))
        if action != "name":
            return False
        self.clear_input(user.id)
        waiting = [f for f in self.flows.values() if f.user == user.id and f.waiting_for_name]
        for item in waiting:
            item.target = target
            item.waiting_for_name = False
            await self.preview(msg, owner, item)
        return True

    async def name(self, msg, user, f):
        self.renew(f)
        f.waiting_for_name = True
        if self.inputs.get(user.id, (None, None))[1] == "name":
            return
        self.inputs[user.id] = (f, "name")
        self.dialog.naming.pop(user.id, None)
        await self.dialog.ask_name(
            msg, user, first=not self.db.get_active_pack(self.lib.cfg.owner_key_for(user.id))
        )

    async def receive(self, msg, owner):
        user = msg.from_user
        uid = user.id
        if msg.sticker:
            return await self.incoming_sticker(msg, owner)
        file = msg.photo[-1] if msg.photo else msg.animation or msg.video or msg.document
        if (file.file_size or 0) > FILE_LIMIT:
            return await msg.answer(tr("large_upload"))
        f = Flow(
            uid,
            original=file.file_id,
            mode=owner.long_anim_mode,
            symbol=extract_first_emoji(msg.caption or "") or "",
        )
        await self.prepare_upload(msg, owner, f)

    async def prepare_upload(self, msg, owner, f):
        user = msg.from_user
        uid = user.id
        target = self.dialog.drafts.get(uid)
        if not target and uid not in self.dialog.naming and self.db.get_active_pack(owner.owner_key):
            target = self.lib.active(owner)
        f.target = target
        await self.render(msg, f)
        if not target:
            return await self.name(msg, user, f)
        await self.preview(msg, owner, f)

    async def render(self, msg, f):
        self.lib.check_upload(f.user, "tiktok" if f.tiktok_urls else "files")
        async with self.lib.conversions:
            if f.tiktok_urls:
                media = await asyncio.to_thread(tiktok.prepare, f.tiktok_urls, self.lib.cfg.ffmpeg_path, f.mode, f.start)
            else:
                data = await self.lib.content(f.original)
                media = await asyncio.to_thread(convert_file, data, self.lib.cfg.ffmpeg_path, f.mode, f.start)
        f.automatic, f.ai_error = [], ""
        if not f.symbol and self.db.emoji_mode(f.user) == "auto":
            f.automatic, f.ai_error = await self.lib.ai.suggest(
                f.user, raw=media.data, video=media.format == "video"
            )
        sent = await msg.answer_sticker(
            BufferedInputFile(media.data, filename=media.filename), emoji=f.symbol or None
        )
        if not sent.sticker:
            raise SevenTVError(tr("bad_upload"))
        f.items = [sent.sticker]
        f.hashes = {sent.sticker.file_unique_id: hashlib.sha256(media.data).hexdigest()}
        f.duration = media.original_duration

    async def incoming_sticker(self, msg, owner):
        s = msg.sticker
        uid = msg.from_user.id
        if s.type != "regular":
            return await msg.answer(tr("regular_only"))
        flow, action = self.inputs.get(uid, (None, None))
        if action == "collect":
            return await self.collect(msg, owner, flow, s)
        f = Flow(uid, source=s.set_name or "", items=[s])
        if s.set_name:
            own = self.db.get_pack_by_name(owner.owner_key, s.set_name)
            if own and uid == owner.owner_user_id:
                remote = await self.lib.refresh(own)
                match = next((v for v in remote.stickers if v.file_unique_id == s.file_unique_id), None)
                if match:
                    f.items = [match]
                    f.source = own.name
                    return await self.manage_one(msg, f, own)
        self.renew(f)
        rows = [[f.button(tr("add_one"), "dest")]]
        if s.set_name:
            rows.append([f.button(tr("whole"), "whole")])
        await msg.answer(tr("sticker_choice"), reply_markup=keyboard(*rows, self.dismiss(f)))

    async def load_set(self, msg, owner, f):
        self.lib.check_upload(f.user, "telegram")
        try:
            remote = await self.lib.bot.get_sticker_set(name=f.source)
        except TelegramBadRequest:
            return await msg.answer(tr("bad_set"))
        if remote.sticker_type != "regular" or not remote.stickers:
            return await msg.answer(tr("regular_only"))
        f.items = list(remote.stickers)
        f.source, f.source_name = remote.name, remote.title
        await self.destinations(msg, owner, f)

    async def destinations(self, msg, owner, f, page=0):
        self.renew(f)
        rows = []
        draft = self.dialog.drafts.get(f.user)
        if draft and not self.db.collection_parts(owner.owner_key, draft.key):
            rows.append([f.button(draft.title, "draft")])
        packs = self.db.list_packs(owner.owner_key)[::-1]
        if f.moving:
            packs = [p for p in packs if p.name != f.source]
        for p in packs[page * 6 : page * 6 + 6]:
            try:
                await self.lib.refresh(p)
            except TelegramBadRequest:
                continue
            rows.append([f.button(f"{p.title} · {self.db.pack_size(p.name)}/120", f"to.{p.id}")])
        nav = []
        if page:
            nav.append(f.button(tr("back"), f"page.{page-1}"))
        if (page + 1) * 6 < len(packs):
            nav.append(f.button(tr("next"), f"page.{page+1}"))
        if nav:
            rows.append(nav)
        rows += [[f.button(tr("new_pack"), "new")], self.dismiss(f)]
        text = tr("destination")
        if f.source_name:
            text = f"{f.source_name} · {len(f.items)}\n{counts(f.items)}\n\n" + text
        await msg.answer(text, reply_markup=keyboard(*rows))

    async def tiktok_upload(self, msg, owner, link, symbol):
        self.lib.check_upload(msg.from_user.id, "tiktok")
        status = await msg.answer(tr("tt_loading"))
        try:
            async with self.tiktok_slots:
                groups = await asyncio.to_thread(tiktok.find, link)
        except tiktok.TikTokError as exc:
            await status.edit_text(tr(exc.args[0]))
            return
        failed = 0
        for urls in groups:
            f = Flow(msg.from_user.id, original="tiktok", tiktok_urls=urls,
                     mode=owner.long_anim_mode, symbol=symbol or "")
            try:
                await self.prepare_upload(msg, owner, f)
            except ConversionError:
                count_event("errors")
                failed += 1
        with suppress(TelegramAPIError):
            if failed:
                await status.edit_text(tr("tt_media") if failed == len(groups) else tr("tt_partial", failed))
            else:
                await status.edit_text(tr("tt_ready", len(groups)))

    async def text(self, msg, owner, text):
        uid = msg.from_user.id
        links = tiktok.LINK.findall(text)
        if links:
            if len(links) != 1:
                await msg.answer(tr("tt_one"))
            else:
                link = links[0].rstrip(".,!?)»…")
                await self.tiktok_upload(msg, owner, link, extract_first_emoji(text.replace(link, "")))
            return True
        if text.lower().startswith("/tiktok"):
            await msg.answer(tr("tt_prompt"))
            return True
        match = PACK_URL.search(text)
        if match:
            await self.load_set(msg, owner, Flow(uid, source=match[1]))
            return True
        f, action = self.inputs.get(uid, (None, None))
        if not f or action == "name" or text.startswith("/"):
            return False
        if action in ("emoji", "edit_emoji"):
            if not emoji.is_emoji(text):
                await msg.answer(tr("ask_emoji"))
                return True
            if action == "edit_emoji":
                await self.change_emoji(msg, owner, f, text)
                return True
            f.symbol = text
            f.automatic, f.ai_error = [], ""
        elif action == "clip":
            try:
                if not re.fullmatch(r"(?:\d{1,2}:)?\d{1,3}(?:[.,]\d{1,2})?", text):
                    raise ValueError
                stamp = text.replace(",", ".").split(":")
                start = float(stamp[-1]) + (60 * int(stamp[0]) if len(stamp) == 2 else 0)
                if start >= f.duration or (len(stamp) == 2 and float(stamp[-1]) >= 60):
                    raise ValueError
            except ValueError:
                await msg.answer(tr("bad_time"))
                return True
            f.mode, f.start = "trim", start
            await self.render(msg, f)
        elif action == "rename":
            await self.rename(msg, owner, f, text)
            return True
        else:
            return False
        await self.preview(msg, owner, f)
        return True

    async def plan(self, owner, f, job=None):
        parts = await self.lib.refresh_target(owner, f.target)
        if f.moving:
            parts = [p for p in parts if p.name != f.source]
        rows = [r for p in parts for r in self.db.snapshot(p)]
        existing = {r["file_unique_id"] for r in rows}
        origins = {r["emote_id"] for r in rows}
        hashes = set()
        # A copied Telegram sticker can get a different unique_id.
        for r in rows:
            digest = r["digest"]
            if not digest and not f.original:
                digest = await self.row_hash(r)
            if digest:
                hashes.add(digest)
        pending = []
        for s in f.items:
            if job and job.stopped:
                break
            key = s.file_unique_id
            if key in existing or self.origin(f, s) in origins:
                continue
            if (rows or len(f.items) > 1) and not f.original:
                if key not in f.hashes:
                    f.hashes[key] = await self.lib.fingerprint(s)
                if f.hashes[key] in hashes:
                    continue
                hashes.add(f.hashes[key])
            existing.add(key)
            pending.append(s)
        return parts, pending

    @staticmethod
    def origin(f, s):
        if f.original:
            return "media:" + f.hashes[s.file_unique_id]
        return "tg:" + s.file_unique_id

    async def row_hash(self, row):
        if row["digest"]:
            return row["digest"]
        digest = hashlib.sha256(await self.lib.content(row["file_id"])).hexdigest()
        self.db.cache_digest(row["file_unique_id"], digest)
        return digest

    async def preview(self, msg, owner, f):
        progress = None
        if len(f.items) > 1:
            progress = await msg.answer(
                tr("checking", len(f.items)), reply_markup=keyboard([btn(tr("stop"), "cancel")])
            )
        job = Job(f.user)
        self.dialog.jobs[owner.owner_key] = job
        try:
            parts, pending = await self.plan(owner, f, job)
        finally:
            self.dialog.jobs.pop(owner.owner_key, None)
        if job.stopped:
            self.drop(f)
            if progress:
                await progress.edit_text(tr("upload_cancelled"))
            return
        self.renew(f)
        title = parts[0].title if parts else f.target.title
        sizes = [self.db.pack_size(p.name) for p in parts]
        f.signature = (
            tuple((p.id, p.title) for p in parts),
            tuple(sizes),
            tuple(s.file_unique_id for s in pending),
        )
        rows = []
        text = tr("confirm_add", title, sizes[0] if sizes else 0)
        manual = f.original and not f.symbol and self.db.emoji_mode(f.user) == "manual"
        if f.original:
            if manual:
                self.inputs[f.user] = (f, "emoji")
            text += "\n" + (tr("ask_emoji") if manual else f.symbol or " ".join(f.automatic) or owner.default_emoji)
            if f.ai_error:
                text += "\n" + tr(f.ai_error)
            if f.duration:
                text += " · " + tr("muted")
                if f.duration > 3:
                    text += "\n" + (
                        tr("fast", f.duration)
                        if f.mode == "speedup"
                        else tr("interval", f.start, min(f.start + 3, f.duration), f.duration)
                    )
        else:
            text += "\n" + tr(
                "import_stats", len(pending), len(f.items) - len(pending), sum(120 - n for n in sizes)
            )
        if f.moving:
            text += "\n" + tr("move_note")
        if pending:
            if len(f.items) > 1 or sum(sizes[:1]) + len(pending) > 120:
                text += "\n" + tr("distribution", " + ".join(map(str, split_counts(sizes, len(pending)))))
            if not manual:
                rows.append([f.button(tr("move" if f.moving else "add_confirm"), "go")])
        else:
            text += "\n" + tr("duplicate", title)
        rows.append([f.button(tr("other_pack"), "dest")])
        if f.original:
            row = [f.button(tr("edit_emoji"), "emoji")]
            if f.duration > 3:
                row.append(f.button(tr("clip"), "clip"))
            rows.append(row)
        show = progress.edit_text if progress else msg.answer
        await show(text, reply_markup=keyboard(*rows, self.dismiss(f)))

    async def commit(self, msg, owner, f):
        key = owner.owner_key
        if f.moving and f.user != owner.owner_user_id:
            return await msg.answer(tr("denied"))
        job = Job(f.user)
        self.dialog.jobs[key] = job
        try:
            parts, pending = await self.plan(owner, f)
            sig = (
                tuple((p.id, p.title) for p in parts),
                tuple(self.db.pack_size(p.name) for p in parts),
                tuple(s.file_unique_id for s in pending),
            )
            if sig != f.signature or not pending:
                return await self.preview(msg, owner, f)
            self.drop(f)
            title = parts[0].title if parts else f.target.title
            many = len(f.items) > 1
            added = failed = 0
            error = ""
            last = None
            tick = -math.inf
            for index, item in enumerate(pending):
                if job.stopped:
                    break
                if many and time.monotonic() - tick > 5:
                    with suppress(TelegramAPIError):
                        await msg.edit_text(
                            tr("progress", title, index, len(pending), added),
                            reply_markup=keyboard([btn(tr("stop"), "cancel")]),
                        )
                    tick = time.monotonic()
                try:
                    last = await self.lib.put(
                        owner,
                        f.target,
                        item,
                        sticker_format(item),
                        f.symbol or f.automatic or (item.emoji if not f.original else None) or owner.default_emoji,
                        self.origin(f, item),
                        f.source_name or "Telegram",
                        exclude=f.source if f.moving else None,
                        actor=f.user, channel="tiktok" if f.tiktok_urls else "files" if f.original else "telegram",
                    )
                    added += 1
                    if self.dialog.drafts.get(f.user) == f.target:
                        self.dialog.drafts.pop(f.user, None)
                except SevenTVError as exc:
                    error = str(exc)
                    break
                except TelegramAPIError as exc:
                    count_event("errors")
                    failed += 1
                    error = reason(exc)
                    if isinstance(exc, TelegramRetryAfter) or failed >= 3:
                        break
            if many:
                text = tr(
                    "summary",
                    (
                        tr("done")
                        if added + failed == len(pending)
                        else tr("stopped", added + failed, len(pending))
                    ),
                    title,
                    added,
                    len(f.items) - len(pending),
                    failed,
                )
            else:
                text = tr("upload_cancelled") if not error else ""
            if last:
                if not many:
                    text = tr("added", last.pack.title) + f" · {self.db.pack_size(last.pack.name)}/120"
                if f.moving:
                    text += "\n" + await self.finish_move(owner, f, last)
            if error:
                text += "\n" + error + tr("resend")
            rows = ([[open_pack(last.pack)]] if last else []) + [menu()]
            try:
                await msg.edit_text(text.strip(), reply_markup=keyboard(*rows))
            except TelegramAPIError:
                await msg.answer(text.strip(), reply_markup=keyboard(*rows))
            if last:
                await self.send_result(msg, last.file_id)
        finally:
            self.dialog.jobs.pop(key, None)

    async def button(self, msg, user, owner, action, value):
        uid = user.id
        if action in ("file", "tg"):
            return await self.instructions(msg, action == "file")
        if action != "x":
            return await self.pack_button(msg, user, owner, action, value)
        token, _, op = value.partition(":")
        f = self.flows.get(token)
        if not f or f.user != uid or op not in f.allowed:
            return await msg.answer(tr("expired"))
        if op == "dismiss":
            self.drop(f)
            return await msg.edit_text(tr("cancelled"))
        if op == "whole":
            return await self.load_set(msg, owner, f)
        if op == "dest" or op.startswith("page."):
            return await self.destinations(msg, owner, f, 0 if op == "dest" else int(op[5:]))
        if op == "new":
            return await self.name(msg, user, f)
        if op.startswith("to.") or op == "draft":
            if op == "draft":
                f.target = self.dialog.drafts.get(uid)
                if not f.target:
                    return await msg.answer(tr("expired"))
            else:
                pack = self.by_id(owner, int(op[3:]))
                f.target = Collection(pack.collection, pack.title, pack.id)
            return await self.preview(msg, owner, f)
        if op == "go":
            return await self.commit(msg, owner, f)
        if op in ("emoji", "clip"):
            self.renew(f)
            self.inputs[uid] = (f, op)
            rows = [[f.button(tr("speed_button"), "speed")]] if op == "clip" else []
            return await msg.answer(
                tr("ask_emoji" if op == "emoji" else "ask_clip"),
                reply_markup=keyboard(*rows, self.dismiss(f)),
            )
        if op == "speed":
            f.mode, f.start = "speedup", 0
            await self.render(msg, f)
            return await self.preview(msg, owner, f)
        return await self.manage_button(msg, user, owner, f, op)
