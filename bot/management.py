"""Owner-only changes. Resolve IDs against the current Telegram set before each edit."""

import time
from contextlib import suppress

from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiohttp import ClientError

from .dialog import Job, btn, keyboard, menu, open_pack
from .i18n import tr
from .seventv import SevenTVError


class Management:
    def by_id(self, owner, ident, hidden=False):
        for pack in self.db.list_packs(owner.owner_key, hidden=hidden):
            if pack.id == ident:
                return pack
        raise SevenTVError(tr("expired"))

    def owned(self, owner, f):
        if owner.owner_user_id != f.user:
            raise SevenTVError(tr("denied"))
        pack = self.db.get_pack_by_name(owner.owner_key, f.source)
        if not pack:
            raise SevenTVError(tr("missing_pack"))
        return pack

    async def card(self, msg, user, owner, pack):
        remote = await self.lib.refresh(pack)
        items = remote.stickers
        f = self.flow_type(user.id, source=pack.name)
        self.renew(f)
        rows = [
            [open_pack(pack), f.button(tr("share"), "share")],
            [btn(tr("select"), f"use:{pack.id}"), f.button(tr("file"), "file")],
            [f.button(tr("import"), "import"), btn(tr("refresh"), f"card:{pack.id}")],
            [f.button("TikTok", "tiktok")],
        ]
        if user.id == owner.owner_user_id:
            rows += [
                [f.button(tr("ai_pack"), "ai_pack")],
                [f.button(tr("rename"), "rename"), f.button(tr("clean"), "clean")],
                [f.button(tr("hide"), "hide"), f.button(tr("delete_pack"), "delete_pack")],
            ]
        rows.append([btn(tr("my_packs"), "packs:0")])
        await msg.answer(
            f"{pack.title}\n{len(items)}/120 · {tr('free',120-len(items))}\n" + self.counts(items),
            reply_markup=keyboard(*rows),
        )

    async def pack_button(self, msg, user, owner, action, value):
        if not value.isdigit():
            return
        if action == "hidden":
            page = int(value)
            packs = self.db.list_packs(owner.owner_key, hidden=True)
            rows = [[btn(p.title[:64], f"restore:{p.id}")] for p in packs[page * 8 : page * 8 + 8]]
            if page:
                rows.append([btn(tr("back"), f"hidden:{page-1}")])
            if len(packs) > page * 8 + 8:
                rows.append([btn(tr("next"), f"hidden:{page+1}")])
            return await msg.answer(tr("restore_prompt"), reply_markup=keyboard(*rows, menu()))
        pack = self.by_id(owner, int(value), hidden=action == "restore")
        if action == "card":
            return await self.card(msg, user, owner, pack)
        if user.id != owner.owner_user_id:
            return await msg.answer(tr("owner_only"))
        if action == "hide":
            self.db.hide(pack)
            return await msg.answer(tr("hidden_ok"), reply_markup=keyboard(menu()))
        if action == "restore":
            await self.lib.refresh(pack)
            self.db.hide(pack, False)
            if not self.db.get_active_pack(owner.owner_key):
                self.db.set_active_pack(owner.owner_key, pack.id)
            return await self.card(msg, user, owner, pack)

    async def manage_one(self, msg, f, pack):
        self.renew(f)
        rows = [
            [f.button(tr("edit_emoji"), "edit_emoji"), f.button(tr("move"), "move")],
            [f.button(tr("add_one"), "dest"), f.button(tr("whole"), "whole")],
            [f.button(tr("remove_one"), "remove_one")],
            self.dismiss(f),
        ]
        await msg.answer(tr("belongs", pack.title), reply_markup=keyboard(*rows))

    async def current_item(self, owner, f):
        pack = self.owned(owner, f)
        remote = await self.lib.refresh(pack)
        s = next((s for s in remote.stickers if s.file_unique_id == f.items[0].file_unique_id), None)
        if not s:
            raise SevenTVError(tr("expired"))
        return pack, remote, s

    async def change_emoji(self, msg, owner, f, text):
        pack, _, s = await self.current_item(owner, f)
        self.drop(f)
        await self.lib.bot.set_sticker_emoji_list(sticker=s.file_id, emoji_list=[text])
        await self.lib.refresh(pack)
        await msg.answer(tr("emoji_changed", text), reply_markup=keyboard([open_pack(pack)]))

    async def rename(self, msg, owner, f, text):
        pack = self.owned(owner, f)
        title = " ".join(text.split())
        if not 1 <= len(title) <= 50:
            return await msg.answer(tr("invalid_name"))
        self.drop(f)
        await self.lib.bot.set_sticker_set_title(name=pack.name, title=title)
        await self.card(msg, msg.from_user, owner, pack)

    async def finish_move(self, owner, f, last):
        # A partial failure leaves two copies, never zero.
        try:
            dest = await self.lib.refresh(last.pack)
            if last.pack.name == f.source or not any(s.file_id == last.file_id for s in dest.stickers):
                return tr("kept")
            pack, remote, s = await self.current_item(owner, f)
            if len(remote.stickers) <= 1:
                return tr("kept")
            await self.lib.bot.delete_sticker_from_set(sticker=s.file_id)
        except (TelegramAPIError, SevenTVError):
            return tr("kept")
        with suppress(TelegramAPIError):
            await self.lib.refresh(pack)
        return tr("moved")

    async def collect(self, msg, owner, f, item):
        pack = self.owned(owner, f)
        if (item.set_name or "").lower() != pack.name.lower():
            return await msg.answer(tr("wrong_pack", pack.title))
        if item.file_unique_id in f.selected:
            del f.selected[item.file_unique_id]
        else:
            f.selected[item.file_unique_id] = item
        await self.selection(msg, f, pack)

    async def selection(self, msg, f, pack, page=0):
        self.renew(f)
        self.inputs[f.user] = (f, "collect")
        rows = []
        items = list(f.selected.values())
        for i in range(page * 6, min(len(items), page * 6 + 6)):
            rows.append([f.button(tr("uncheck", i + 1, items[i].emoji or "⭐"), f"uncheck.{i}")])
        nav = []
        if page:
            nav.append(f.button(tr("back"), f"list.{page-1}"))
        if len(items) > page * 6 + 6:
            nav.append(f.button(tr("next"), f"list.{page+1}"))
        if nav:
            rows.append(nav)
        if items:
            rows.append([f.button(tr("review", len(items)), "review")])
        await msg.answer(
            tr("collect", pack.title, len(items)), reply_markup=keyboard(*rows, self.dismiss(f))
        )

    async def duplicates(self, msg, owner, f, pack):
        seen = set()
        for other in self.db.list_packs(owner.owner_key):
            if other.id == pack.id:
                continue
            await self.lib.refresh(other)
            for row in self.db.snapshot(other):
                seen.add(await self.row_hash(row))
        remote = await self.lib.refresh(pack)
        mapping = {s.file_unique_id: s for s in remote.stickers}
        for row in self.db.snapshot(pack):
            digest = await self.row_hash(row)
            uid = row["file_unique_id"]
            if digest in seen:
                f.selected[uid] = mapping[uid]
            seen.add(digest)
        if not f.selected:
            return await msg.answer(tr("no_dupes"))
        await msg.answer(tr("dupes_found", len(f.selected), pack.title))
        await self.selection(msg, f, pack)

    async def pack_emoji(self, msg, owner, f, pack, apply):
        cfg = self.lib.cfg
        if self.db.setting("disable_ai"):
            return await msg.answer(tr("ai_disabled"))
        if not cfg.deepseek_key:
            return await msg.answer(tr("ai_off"))
        items = (await self.lib.refresh(pack)).stickers
        signature = (pack.title, tuple((s.file_unique_id, s.emoji) for s in items))
        total = len(items)
        if not apply:
            self.renew(f)
            f.signature = signature
            return await msg.answer(
                tr("ai_warn", pack.title, total, self.db.ai_remaining(f.user, self.db.limits(f.user, cfg)[0])),
                reply_markup=keyboard([f.button(tr("ai_confirm"), "ai_apply")], self.dismiss(f)),
            )
        self.drop(f)
        if f.signature != signature:
            return await msg.edit_text(tr("changed"))
        job = Job(f.user)
        self.dialog.jobs[owner.owner_key] = job
        updated = 0
        reason = ""
        next_update = 0
        try:
            for index, item in enumerate(items):
                if job.stopped:
                    break
                if time.monotonic() >= next_update:
                    await msg.edit_text(tr("ai_progress", index, total, updated),
                                        reply_markup=keyboard([btn(tr("stop"), "cancel")]))
                    next_update = time.monotonic() + 4
                if job.stopped:
                    break
                try:
                    symbols, error = await self.lib.ai.suggest(f.user, item=item)
                    if job.stopped:
                        break
                    if error:
                        reason = error
                        if error in ("ai_auth", "ai_off", "ai_network", "ai_disabled"):
                            break
                        continue
                    await self.lib.bot.set_sticker_emoji_list(sticker=item.file_id, emoji_list=symbols)
                    updated += 1
                except TelegramRetryAfter:
                    reason = "ai_telegram"
                    break
                except (TelegramAPIError, ClientError, OSError):
                    reason = "ai_telegram"
            with suppress(TelegramAPIError, ClientError, OSError):
                await self.lib.refresh(pack)
            text = tr("ai_summary", pack.title, updated, total - updated)
            if job.stopped:
                text += "\n" + tr("ai_stopped")
            elif reason:
                text += "\n" + tr(reason)
            markup = keyboard([open_pack(pack)], menu())
            try:
                await msg.edit_text(text, reply_markup=markup)
            except TelegramAPIError:
                await msg.answer(text, reply_markup=markup)
        finally:
            self.dialog.jobs.pop(owner.owner_key, None)

    async def manage_button(self, msg, user, owner, f, op):
        pack = self.db.get_pack_by_name(owner.owner_key, f.source)
        if pack is None:
            return await msg.answer(tr("missing_pack"))
        if op == "share":
            return await msg.answer(f"https://t.me/addstickers/{pack.name}")
        if op in ("file", "import", "tiktok"):
            self.db.set_active_pack(owner.owner_key, pack.id)
            self.dialog.drafts.pop(user.id, None)
            self.dialog.naming.pop(user.id, None)
            self.clear_input(user.id)
            if op == "tiktok":
                return await msg.answer(tr("tt_prompt"))
            return await self.instructions(msg, op == "file")
        self.owned(owner, f)
        if op in ("ai_pack", "ai_apply"):
            return await self.pack_emoji(msg, owner, f, pack, op == "ai_apply")
        if op in ("rename", "edit_emoji"):
            self.renew(f)
            self.inputs[user.id] = (f, op)
            return await msg.answer(
                tr("ask_emoji" if op == "edit_emoji" else "ask_rename"),
                reply_markup=keyboard(self.dismiss(f)),
            )
        if op == "move":
            _, remote, _ = await self.current_item(owner, f)
            if len(remote.stickers) <= 1:
                return await msg.answer(tr("last_sticker"))
            f.moving = True
            return await self.destinations(msg, owner, f)
        if op == "hide":
            self.drop(f)
            self.db.hide(pack)
            return await msg.edit_text(tr("hidden_ok"), reply_markup=keyboard(menu()))
        if op == "clean":
            self.renew(f)
            return await msg.answer(
                tr("clean_hint", pack.title),
                reply_markup=keyboard(
                    [f.button(tr("bulk"), "collect")], [f.button(tr("dupes"), "dupes")], self.dismiss(f)
                ),
            )
        if op == "dupes":
            return await self.duplicates(msg, owner, f, pack)
        if op in ("collect",) or op.startswith(("uncheck.", "list.")):
            if op.startswith("uncheck."):
                del f.selected[list(f.selected)[int(op[8:])]]
            return await self.selection(msg, f, pack, int(op[5:]) if op.startswith("list.") else 0)

        remote = await self.lib.refresh(pack)
        live = {s.file_unique_id: s for s in remote.stickers}
        signature = (pack.name, pack.title, tuple(live))
        if op in ("delete_pack", "warning"):
            if op == "warning" and f.signature != signature:
                return await msg.answer(tr("changed"))
            self.renew(f)
            f.signature = signature
            final = op == "warning"
            return await msg.answer(
                tr("last_warning" if final else "warning", pack.title, len(live), pack.name),
                reply_markup=keyboard(
                    [
                        f.button(
                            tr("delete_forever" if final else "continue"), "erase" if final else "warning"
                        )
                    ],
                    self.dismiss(f),
                ),
            )
        if op == "remove_one":
            f.selected = {f.items[0].file_unique_id: f.items[0]}
        if op in ("review", "remove_one"):
            if not f.selected or not f.selected.keys() <= live.keys():
                return await msg.answer(tr("changed"))
            if len(live) <= len(f.selected):
                return await msg.answer(tr("last_sticker"))
            self.renew(f)
            f.signature = signature
            return await msg.answer(
                tr("remove_check", pack.title, len(f.selected), len(live) - len(f.selected)),
                reply_markup=keyboard([f.button(tr("remove"), "remove")], self.dismiss(f)),
            )
        if op not in ("erase", "remove") or f.signature != signature:
            return await msg.answer(tr("changed"))
        self.drop(f)
        if op == "erase":
            await self.lib.bot.delete_sticker_set(name=pack.name)
            self.db.forget(pack)
            return await msg.edit_text(tr("erased", pack.title), reply_markup=keyboard(menu()))
        removed = 0
        try:
            for uid in f.selected:
                await self.lib.bot.delete_sticker_from_set(sticker=live[uid].file_id)
                removed += 1
        except TelegramAPIError:
            pass
        finally:
            with suppress(TelegramAPIError):
                await self.lib.refresh(pack)
        await msg.edit_text(
            tr("removed", removed, len(f.selected)), reply_markup=keyboard([open_pack(pack)], menu())
        )
