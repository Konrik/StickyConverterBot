from __future__ import annotations

import asyncio
import hashlib
import io
import secrets
from contextlib import suppress
from dataclasses import dataclass, replace

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramAPIError
from aiogram.types import BufferedInputFile, InputSticker, Sticker
from PIL import Image, ImageChops, ImageStat

from .ai_emoji import Suggestions
from .admin import added
from .config import Config
from .converter import convert_emote
from .i18n import tr
from .seventv import EmoteInfo, SevenTVClient, SevenTVError
from .storage import OwnerSettings, PackRecord, Storage


@dataclass(frozen=True)
class Collection:
    key: str
    title: str
    preferred: int | None = None


@dataclass(frozen=True)
class Result:
    pack: PackRecord
    status: str
    long_mode: str | None = None
    file_id: str | None = None
    ai_error: str = ""


def sticker_format(item: Sticker):
    return "video" if item.is_video else "animated" if item.is_animated else "static"


def thumb(raw):
    # Only for linking a legacy upload to its re-encoded Telegram copy.
    # Never use perceptual similarity to remove or skip stickers.
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if max(im.size) > 512:
                return None
            return im.size, im.convert("RGBA").convert("RGBa").resize((64, 64)).convert("RGBA")
    except (OSError, ValueError):
        return None


class Library:
    def __init__(self, bot: Bot, username: str, cfg: Config, db: Storage, api: SevenTVClient):
        self.bot = bot
        self.username = username.lower()
        self.cfg = cfg
        self.db = db
        self.ai = Suggestions(self)
        self.api = api
        self.conversions = asyncio.Semaphore(2)

    def check_upload(self, uid, source):
        error = self.db.upload_guard(uid, self.cfg, source)
        if error:
            raise SevenTVError(tr(error))

    def owner(self, user_id: int) -> OwnerSettings:
        return self.db.get_or_create_owner(
            self.cfg.owner_key_for(user_id),
            user_id,
            self.cfg.default_pack_title,
            self.cfg.default_emoji,
            self.cfg.default_long_anim_mode,
        )

    def active(self, owner: OwnerSettings) -> Collection:
        pack = self.db.get_active_pack(owner.owner_key)
        if pack is None:
            return Collection("default", owner.pack_title)
        return Collection(pack.collection, pack.title, pack.id)

    def parts(self, owner, target):
        parts = self.db.collection_parts(owner.owner_key, target.key)
        return sorted(parts, key=lambda p: p.id != target.preferred)

    async def content(self, file_id):
        stream = await self.bot.download(file_id, destination=io.BytesIO(), timeout=20)
        return stream.getvalue()

    async def fingerprint(self, item):
        raw = await self.content(item.file_id)
        return hashlib.sha256(raw).hexdigest()

    async def sync(self, pack: PackRecord, *, fresh_id=None):
        remote = await self.bot.get_sticker_set(name=pack.name)
        rows = self.db.snapshot(pack)
        old = {r["file_unique_id"]: r for r in rows}
        now = {s.file_unique_id for s in remote.stickers}
        pending = [r for r in rows if not r["synced"] and r["file_unique_id"] not in now]
        missing = [s for s in remote.stickers if s.file_unique_id not in old]
        matched = {}
        hashes = {}
        if fresh_id and len(missing) == 1 and len(pending) == 1 and pending[0]["id"] == fresh_id:
            matched[missing[0].file_unique_id] = pending[0]
        elif pending and missing:
            # The old bot stored uploadStickerFile IDs. Telegram assigns new IDs in a set.
            legacy = {}
            for row in pending:
                try:
                    data = await self.content(row["file_id"])
                except TelegramBadRequest:
                    continue
                legacy[row["id"]] = (row, hashlib.sha256(data).hexdigest(), thumb(data))
            for item in missing:
                data = await self.content(item.file_id)
                uid = item.file_unique_id
                hashes[uid] = hashlib.sha256(data).hexdigest()
                match = next((r for r, h, _ in legacy.values() if h == hashes[uid]), None)
                if match is None and (photo := thumb(data)):
                    similar = [
                        r
                        for r, _, test in legacy.values()
                        if test
                        and photo[0] == test[0]
                        and max(ImageStat.Stat(ImageChops.difference(photo[1], test[1])).mean) < 1
                    ]
                    match = similar[0] if len(similar) == 1 else None
                if match is not None:
                    matched[uid] = match
                    del legacy[match["id"]]

        snapshot = []
        added = None
        for item in remote.stickers:
            uid = item.file_unique_id
            row = old.get(uid) or matched.get(uid)
            if row and row["id"] == fresh_id:
                added = item
            snapshot.append((item, row, hashes.get(uid) or (row["digest"] if row else None)))
        if fresh_id and not added and not missing:
            # Telegram may briefly serve the previous revision. Keep the pending record.
            return remote, None
        self.db.reconcile(pack, remote.title, snapshot)
        return remote, added

    async def refresh(self, pack):
        remote, _ = await self.sync(pack)
        return remote

    async def refresh_target(self, owner, target):
        parts = self.parts(owner, target)
        if target.preferred and not any(p.id == target.preferred for p in parts):
            raise SevenTVError(tr("missing_pack"))
        for part in parts:
            await self.refresh(part)
        return parts

    def short_name(self) -> str:
        suffix = f"_{secrets.token_hex(7)}_by_{self.username}"
        return self.cfg.pack_prefix[: 64 - len(suffix)].rstrip("_") + suffix

    async def add(
        self, owner: OwnerSettings, target: Collection, source: EmoteInfo | str, emoji: str | None, *, uid=None
    ) -> Result:
        """Caller serializes all mutations for one owner, including shared packs."""
        key = owner.owner_key
        source_id = source if isinstance(source, str) else source.id
        existing = self.db.find_emote(key, target.key, source_id)
        if existing:
            return Result(existing, "duplicate")

        uid = uid or owner.owner_user_id
        self.check_upload(uid, "7tv")
        info = await self.api.fetch_emote(source) if isinstance(source, str) else source
        if info.id != source_id:
            existing = self.db.find_emote(key, target.key, info.id)
            if existing:
                return Result(existing, "duplicate")

        async with self.conversions:
            raw, _ = await self.api.download_emote_bytes(info)
            media = await convert_emote(
                raw,
                animated=info.animated,
                ffmpeg_path=self.cfg.ffmpeg_path,
                anim_mode=owner.long_anim_mode,
            )
        symbols, ai_error = [], ""
        if not emoji and uid and self.db.emoji_mode(uid) == "auto":
            symbols, ai_error = await self.ai.suggest(uid, raw=media.data, video=media.format == "video")
        uploaded = await self.bot.upload_sticker_file(
            user_id=owner.owner_user_id,
            sticker_format=media.format,
            sticker=BufferedInputFile(media.data, filename=media.filename),
        )
        result = await self.put(
            owner,
            target,
            uploaded,
            media.format,
            emoji or symbols or owner.default_emoji,
            info.id,
            info.name,
            media.anim_mode if media.was_long else None,
            actor=uid, channel="7tv",
        )
        return replace(result, ai_error=ai_error)

    async def put(
        self, owner, target, source, fmt, symbol, source_id, source_name, long_mode=None, *,
        exclude=None, actor=None, channel="telegram"
    ):
        actor = actor or owner.owner_user_id
        if not exclude:
            self.check_upload(actor, channel)
        key = owner.owner_key
        symbols = symbol if isinstance(symbol, list) else [symbol]
        sticker = InputSticker(sticker=source.file_id, format=fmt, emoji_list=symbols)
        parts = self.parts(owner, target)
        pack = None
        for last in parts:
            if exclude and last.name == exclude:
                continue
            if self.db.pack_size(last.name) >= 120:
                continue
            try:
                await self.bot.add_sticker_to_set(
                    user_id=owner.owner_user_id, name=last.name, sticker=sticker
                )
                pack = last
                break
            except TelegramBadRequest as exc:
                err = exc.message.lower().replace("_", " ")
                if not any(
                    t in err
                    for t in (
                        "stickers too much",
                        "stickerset full",
                        "sticker set is full",
                        "too many stickers",
                    )
                ):
                    raise

        if pack is None:
            number = max((p.part_number for p in parts), default=0) + 1
            title = min(parts, key=lambda p: p.part_number).title if parts else target.title
            if number > 1:
                title = f"{title[:54]} · {number}"
            name = self.short_name()
            await self.bot.create_new_sticker_set(
                user_id=owner.owner_user_id,
                name=name,
                title=title,
                stickers=[sticker],
            )
            pack = self.db.create_pack_record(key, number, name, title, target.key)
            status = "created"
        else:
            if not pack.is_active:
                self.db.set_active_pack(key, pack.id)
            status = "added"

        if not exclude:
            self.db.upload(actor, channel)
            added(pack, status == "created")
        record = self.db.add_sticker_record(
            owner_key=key,
            pack_name=pack.name,
            file_id=source.file_id,
            file_unique_id=source.file_unique_id,
            emote_id=source_id,
            emote_name=source_name,
            animated=fmt != "static",
            was_long=bool(long_mode),
            anim_mode=long_mode or "speedup",
            emoji=symbols[0],
        )
        actual = None
        with suppress(TelegramAPIError):
            for delay in (0, 0.4, 1):
                if delay:
                    await asyncio.sleep(delay)
                _, actual = await self.sync(pack, fresh_id=record.id)
                if actual:
                    break
        return Result(pack, status, long_mode, actual.file_id if actual else source.file_id)
