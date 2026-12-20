import io
import json
import asyncio
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import File, Message, Update, Sticker, StickerSet
from PIL import Image

import main
from bot.config import Config, load_config
from bot.converter import _apply_duration_policy, convert_emote
from bot.dialog import Dialog
from bot.i18n import tr, use_language
from bot.packs import Library
from bot.seventv import EmoteInfo, SevenTVError, extract_emote_requests
from bot.storage import Storage
from bot.studio import split_counts
from bot.media import convert_file, FILE_LIMIT
from bot.converter import ConversionError
from bot import tiktok_comment as tt

A = "01FHPDFPMG000DWASEV07BSCYM"
B = "01FAKVAFMR0002EV4FV3363QF2"
SET = "01JH0VF0VXCK1WM83GC8WFMCDR"
URL = "https://7tv.app/emotes/"
TOKEN = "1234:" + "a" * 35


def item(key):
    return EmoteInfo(key, key, False, "", None, 64, 32)


def sticker(key, name=None, fmt="static", symbol="⭐"):
    return Sticker(
        file_id="file_" + key,
        file_unique_id=key,
        type="regular",
        width=512,
        height=256,
        is_animated=fmt == "animated",
        is_video=fmt == "video",
        emoji=symbol,
        set_name=name,
    )


def message(uid, text):
    return {
        "message_id": 7,
        "date": 1750000000,
        "text": text,
        "chat": {"id": uid, "type": "private"},
        "from": {"id": uid, "is_bot": False, "first_name": "Test"},
    }


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def test_tiktok(self):
        await self.send("/new TT")
        pic = "https://a.tiktokcdn.com/test.webp"
        data, _ = self.api.download_emote_bytes.return_value
        entry = {"cid": "123", "aweme_id":"456", "user":{"uid":"78"},
                 "cmt_sticker_struct":{"animated_url":{"high_resolution_url":{"url_list":[pic]}}}}
        calls = [
            b"Location: https://www.tiktok.com/@a/video/456?share_comment_id=123&comment_author_id=78\r\n",
            json.dumps({"comments":[dict(entry, user={"uid":"99"})],"has_more":1,"cursor":2}),
            json.dumps({"comments":[entry]}), data,
        ]
        with patch.object(tt, "get", side_effect=calls) as get:
            await self.send("https://vt.tiktok.com/AbCd/ 😆")
            self.assertEqual(get.call_args.args[0], pic)
        self.assertEqual(len(self.calls("sendSticker")),1)
        self.assertFalse(self.calls("createNewStickerSet"))
        prompt = self.calls("sendMessage")[-1]
        await self.send(prompt.reply_markup.inline_keyboard[0][0].callback_data,button=True)
        create, = self.calls("createNewStickerSet")
        self.assertEqual(create.stickers[0].emoji_list,["😆"])
        self.assertEqual(create.title,"TT")
        self.assertEqual(len(self.calls("sendSticker")),2)

    async def test_tiktok_nested_sticker(self):
        link = "https://www.tiktok.com/@a/video/456?share_comment_id=123&comment_author_id=78"
        animated = "https://p16.tiktokcdn-eu.com/reply.webp"
        static = "https://p16.ibyteimg.com/reply.png"
        parent_url = "https://p16.ibyteimg.com/parent.png"
        reply = {
            "cid": "123", "aweme_id": "456", "user": {"uid": "78"},
            "cmt_sticker_struct": {
                "static_url": {"high_resolution_url": {"url_list": [static]}},
                "animated_url": {"high_resolution_url": {"url_list": [animated]}},
            },
        }
        parent = {
            "cid": "111", "aweme_id": "456", "user": {"uid": "78"},
            "image_list": [{"origin_url": {"url_list": [parent_url]}}],
            "reply_comment": [None, dict(reply, cid="112"), reply],
        }
        with patch.object(tt, "get", return_value=json.dumps({"comments": [parent]})) as get:
            self.assertEqual(tt.find(link), [(animated, static)])
            self.assertEqual(get.call_count, 1)

    async def test_tiktok_reply_identity_and_hosts(self):
        link = "https://www.tiktok.com/@a/video/456?share_comment_id=123&comment_author_id=78"
        reply = {"cid": "123", "aweme_id": "456", "user": {"uid": "78"},
                 "image_list": [{"origin_url": {"url_list": ["https://a.tiktokcdn.com/other"]}}]}
        wrong = [dict(reply, user={"uid": "99"}), dict(reply, aweme_id="789"), dict(reply, cid="124"),
                 dict(reply, image_list=[{"origin_url": {"url_list": ["https://example.org/a"]}}])]
        data = {"comments": [{"reply_comment": [{"reply_comment": wrong}]}]}
        with patch.object(tt, "get", return_value=json.dumps(data)):
            with self.assertRaisesRegex(tt.TikTokError, "tt_empty"):
                tt.find(link)

    async def test_tiktok_multi(self):
        data, _ = self.api.download_emote_bytes.return_value
        entry = {"cid":"1", "aweme_id":"2", "user":{"uid":"3"},
                 "image_list":[{"origin_url":{"url_list":["https://a.ibyteimg.com/x"]}}]*2}
        with patch.object(tt,"get",side_effect=[json.dumps({"comments":[entry]}),data,data]):
            await self.send("/tiktok https://www.tiktok.com/@x/video/2?share_comment_id=1&comment_author_id=3")
        await self.send("Pictures")
        self.assertEqual(len(self.calls("sendSticker")),2)
        self.assertEqual(len(self.dialog.studio.flows),2)
        self.assertFalse(self.calls("createNewStickerSet"))

    async def test_tiktok_rejections(self):
        self.db.set_language(1,"ru")
        await self.send("/tiktok")
        self.assertIn("зажмите", self.sent[-1].text)
        await self.send("https://www.tiktok.com/@x/video/123")
        self.assertIn("сам комментарий", self.sent[-1].text)
        with patch.object(tt,"get",return_value=b"Location: https://bad.test/"):
            await self.send("https://vm.tiktok.com/abc/")
        self.assertFalse(self.calls("sendSticker"))
        self.assertFalse(tt.valid("https://x.tiktokcdn.com@bad.test/1",True))
        self.assertFalse(tt.valid("https://bad.test\\@x.tiktokcdn.com/1",True))

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(
            TOKEN,
            frozenset(),
            "Test",
            "prefix" * 3,
            "⭐",
            "speedup",
            False,
            "ffmpeg",
            Path(tmp.name) / "db.sqlite",
        )
        self.sent = []
        self.failure = None
        self.bot = Bot(TOKEN)
        self.sets = {}
        self.files = {}
        self.bot.download = AsyncMock(
            side_effect=lambda key, **kw: io.BytesIO(self.files.get(key, key.encode()))
        )
        self.bot.session.make_request = self.request
        self.addAsyncCleanup(self.bot.session.close)
        self.db = Storage(cfg.db_path)
        self.api = AsyncMock()
        self.api.fetch_emote.side_effect = item
        data = io.BytesIO()
        Image.new("RGBA", (64, 32), "orange").save(data, format="PNG")
        self.api.download_emote_bytes.return_value = (data.getvalue(), "")
        self.api.fetch_set.return_value = SET, "Импорт", [item(A), item(B)]
        self.lib = Library(self.bot, "x" * 29 + "bot", cfg, self.db, self.api)
        self.dp = Dispatcher()
        self.dialog = Dialog(self.lib)
        self.dp.include_router(self.dialog.router)

    async def request(self, bot, method, timeout=None):
        self.sent.append(method)
        if method.__api_method__ == self.failure:
            raise TelegramBadRequest(method, "Bad Request: STICKERS_TOO_MUCH")
        if method.__api_method__ in ("sendMessage", "editMessageText"):
            return Message.model_validate(message(method.chat_id, method.text), context={"bot": bot})
        if method.__api_method__ == "uploadStickerFile":
            return File(file_id=f"f{len(self.sent)}", file_unique_id=f"u{len(self.sent)}")
        if method.__api_method__ == "sendSticker":
            payload = message(method.chat_id, "")
            if not isinstance(method.sticker, str):
                obj = sticker(
                    f"preview{len(self.sent)}",
                    fmt="video" if method.sticker.filename.endswith("webm") else "static",
                )
                self.files[obj.file_id] = method.sticker.data
                payload["sticker"] = obj
            return Message.model_validate(payload, context={"bot": bot})
        if method.__api_method__ == "getStickerSet":
            if method.name not in self.sets:
                raise TelegramBadRequest(method, "STICKERSET_INVALID")
            return self.sets[method.name]
        if method.__api_method__ in ("createNewStickerSet", "addStickerToSet"):
            if method.__api_method__ == "createNewStickerSet":
                self.sets[method.name] = StickerSet(
                    name=method.name, title=method.title, sticker_type="regular", stickers=[]
                )
                source = method.stickers[0]
            else:
                source = method.sticker
            actual = sticker(
                "final" + str(len(self.sent)), method.name, source.format, source.emoji_list[0]
            )
            self.files[actual.file_id] = self.files.get(source.sticker, source.sticker.encode())
            self.sets[method.name].stickers.append(actual)
        if method.__api_method__ == "setStickerSetTitle":
            self.sets[method.name] = self.sets[method.name].model_copy(update={"title": method.title})
        if method.__api_method__ == "deleteStickerSet":
            del self.sets[method.name]
        if method.__api_method__ == "deleteStickerFromSet":
            for pack in self.sets.values():
                pack.stickers[:] = [s for s in pack.stickers if s.file_id != method.sticker]
        if method.__api_method__ == "setStickerEmojiList":
            for pack in self.sets.values():
                for idx, s in enumerate(pack.stickers):
                    if s.file_id == method.sticker:
                        pack.stickers[idx] = s.model_copy(update={"emoji": method.emoji_list[0]})
        return True

    def calls(self, name):
        return [call for call in self.sent if call.__api_method__ == name]

    async def send(self, value, uid=1, button=False, username=None):
        msg = message(uid, value)
        if username:
            msg["from"]["username"] = username
        payload = {"message": msg}
        if button:
            payload = {
                "callback_query": {
                    "id": "test",
                    "from": msg["from"],
                    "message": msg,
                    "chat_instance": "chat",
                    "data": value,
                }
            }
        await self.dp.feed_update(self.bot, Update.model_validate({"update_id": 1, **payload}))

    async def test_first_add_repeat_and_restart(self):
        await self.send("/start")
        self.assertIn("Choose your language", self.sent[-1].text)
        choices = self.sent[-1].reply_markup.inline_keyboard[0]
        self.assertEqual([b.text for b in choices], ["English", "Русский"])
        self.assertFalse(self.dialog.naming)
        await self.send(choices[1].callback_data, button=True)
        self.assertIn("первый стикерпак", self.sent[-1].text)
        await self.send("Мои коты")
        await self.send(URL + A + " 🔥")
        (create,) = self.calls("createNewStickerSet")
        self.assertEqual(create.title, "Мои коты")
        self.assertEqual(create.stickers[0].emoji_list, ["🔥"])
        self.assertEqual(create.stickers[0].format, "static")
        self.assertLessEqual(len(create.name), 64)
        self.assertNotIn("__", create.name)
        self.assertTrue(create.name.endswith("_by_" + self.lib.username))
        self.assertEqual(
            self.sent[-2].reply_markup.inline_keyboard[0][0].url,
            "https://t.me/addstickers/" + create.name,
        )
        self.assertEqual(self.sent[-1].sticker, self.sets[create.name].stickers[0].file_id)
        self.lib.db = Storage(self.lib.cfg.db_path)
        await self.send("/start")
        self.assertIn("Выбран набор", self.sent[-1].text)
        await self.send(URL + A)
        self.assertIn("уже есть", self.sent[-1].text)
        await self.send(URL + B)
        self.assertEqual(self.calls("addStickerToSet")[0].name, create.name)
        self.assertEqual(len(self.calls("uploadStickerFile")), 2)
        await self.send(URL + B, uid=2)
        await self.send("Второй пользователь", uid=2)
        self.assertEqual(self.calls("createNewStickerSet")[-1].user_id, 2)

    async def test_suggested_name_with_username(self):
        await self.send("/start", username="Some_User")
        await self.send("lang:ru", button=True, username="Some_User")
        choice = self.sent[-1].reply_markup.inline_keyboard[0][0]
        self.assertEqual(choice.text, "7TV Stickers by @Some_User")
        await self.send(choice.callback_data, button=True, username="Some_User")
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send(URL + A)
        self.assertEqual(self.calls("createNewStickerSet")[0].title, choice.text)
        await self.send("/start")
        self.assertIn("Выбран набор", self.sent[-1].text)
        await self.send(choice.callback_data, button=True)
        self.assertFalse(self.dialog.drafts)

    async def test_link_first_without_username(self):
        await self.send(URL + A + " 😄")
        self.assertFalse(self.calls("uploadStickerFile"))
        self.assertFalse(self.calls("createNewStickerSet"))
        self.api.fetch_emote.assert_not_called()
        choice = self.sent[-1].reply_markup.inline_keyboard[0][0]
        self.assertEqual(choice.text, "7TV Stickers by Test")
        await self.send(choice.callback_data, button=True)
        (create,) = self.calls("createNewStickerSet")
        self.assertEqual(create.title, choice.text)
        self.assertEqual(create.stickers[0].emoji_list, ["😄"])

    async def test_long_name_preserves_link(self):
        await self.send(URL + A)
        await self.send("я" * 51)
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send("Мемы")
        self.assertEqual(self.calls("createNewStickerSet")[0].title, "Мемы")

    async def test_create_and_switch(self):
        await self.send("/new Test")
        await self.send(URL + A)
        await self.send("new", button=True)
        await self.send("Котики")
        await self.send(URL + A)
        self.assertEqual(self.db.get_active_pack("1").title, "Котики")
        await self.send("use:1", uid=2, button=True)
        self.assertIsNone(self.db.get_active_pack("2"))
        await self.send("use:1", button=True)
        self.assertEqual(self.db.get_active_pack("1").title, "Test")

    async def test_import_confirmation_and_replay(self):
        self.db.set_language(1, "ru")
        await self.send("https://7tv.app/emote-sets/" + SET)
        self.api.fetch_set.assert_not_called()
        await self.send("Мои смайлы")
        self.assertIn("Мои смайлы", self.sent[-1].text)
        action = self.sent[-1].reply_markup.inline_keyboard[0][0].callback_data
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send(action, button=True)
        await self.send(action, button=True)
        self.assertEqual(len(self.calls("createNewStickerSet")), 1)
        self.assertEqual(self.calls("createNewStickerSet")[0].title, "Мои смайлы")
        self.assertEqual(len(self.calls("addStickerToSet")), 1)
        self.assertIn("уже было 2", self.sent[-1].text)

    async def test_shared_and_full(self):
        self.lib.cfg = replace(self.lib.cfg, shared_pack_mode=True)
        await self.send("/new Test")
        await self.send(URL + A)
        self.failure = "addStickerToSet"
        await self.send(URL + B, uid=2)
        self.assertEqual(self.db.get_active_pack("shared").title, "Test · 2")
        self.assertEqual(self.calls("createNewStickerSet")[1].user_id, 1)
        await self.send(URL + A)
        self.assertEqual(len(self.calls("uploadStickerFile")), 2)

    async def test_invalid_and_allowed(self):
        self.lib.cfg = replace(self.lib.cfg, allowed_user_ids=frozenset({1}))
        await self.send(URL + A, uid=2)
        self.assertIn("restricted", self.sent[-1].text)
        self.db.set_language(1, "ru")
        self.api.fetch_emote.side_effect = SevenTVError("Не найдено")
        await self.send("/new Test")
        await self.send(URL + A)
        self.assertIn("Не найдено", self.sent[-1].text)
        self.assertFalse(self.dialog.jobs)
        self.assertIsNone(self.db.get_active_pack("1"))

    async def test_batch_and_settings(self):
        await self.send("/new Test")
        await self.send("/emoji 😎")
        await self.send("mode:trim", button=True)
        await self.send(f"{URL}{A} {URL}{B} ❤️")
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😎"])
        self.assertEqual(self.calls("addStickerToSet")[0].sticker.emoji_list, ["❤️"])
        self.assertEqual(self.lib.owner(1).long_anim_mode, "trim")

    async def test_admin_navigation(self):
        from bot.dialog import commands
        self.assertNotIn("admin", [c.command for c in commands()])
        self.assertIn("admin", [c.command for c in commands(True)])
        self.assertNotIn("usage", [c.command for c in commands(True)])
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1)
        await self.send("/admin", uid=2, username="Someone")
        self.assertNotIn("Sticky", self.sent[-1].text)
        await self.send("admin:switch:maintenance:1", uid=2, button=True,username="Someone")
        self.assertFalse(self.db.setting("maintenance"))
        await self.send("/admin")
        for screen in ("stats", "journal", "alerts", "usage", "settings", "users"):
            await self.tap(screen)
            await self.tap("home")
        await self.tap("users")
        await self.tap("find")
        await self.send("@someone")
        self.assertIn("Someone", self.sent[-1].text)
        await self.send("admin:person:2:vip:1", button=True)
        self.assertEqual(self.db.limits(2,self.lib.cfg)[0],450)
        await self.send("admin:ask:ai:2", button=True)
        await self.send("7")
        self.assertEqual(self.db.limits(2,self.lib.cfg)[0],7)
        await self.send("admin:person:2:blocked:1", button=True)
        await self.send("/new Test",uid=2)
        self.assertNotIn(2,self.dialog.drafts)
        await self.send("admin:person:2:blocked:0", button=True)
        await self.send("admin:switch:maintenance:1",button=True)
        await self.send("/new Test",uid=2)
        self.assertIn("Maintenance",self.sent[-1].text)
        await self.send("admin:switch:maintenance:0",button=True)
        await self.send("/new Test",uid=2)
        self.assertIn(2,self.dialog.drafts)

    async def test_admin_broadcast_once(self):
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1)
        await self.send("/start",uid=2)
        await self.send("/start",uid=3)
        await self.send("/admin")
        await self.tap("broadcast")
        await self.send("News")
        confirm = self.sent[-1].reply_markup.inline_keyboard[0][0].callback_data
        await self.send(confirm,uid=2,button=True)
        self.assertIsNone(self.dialog.panel.task)
        self.db.edit_person(3,"blocked",1)
        await self.send(confirm,button=True)
        await self.dialog.panel.task
        await self.send(confirm,button=True)
        self.assertEqual([m.chat_id for m in self.calls("sendMessage") if m.text=="News"],[1,2])

    async def test_broadcast_photo_caption(self):
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1)
        self.db.set_language(1, "ru")
        await self.send("/start", uid=2)
        await self.send("/admin")
        await self.tap("broadcast")
        photo = [dict(file_id=k, file_unique_id=k, width=w, height=w) for k,w in (("small",80),("full",800))]
        await self.media(photo=photo, caption="Sticky 2.0\n👀 We're back!",
                         caption_entities=[dict(type="bold", offset=0, length=10)])
        self.assertIn("получателей · 1", self.sent[-1].text)
        self.assertEqual([m.chat_id for m in self.calls("sendPhoto")], [1])
        confirm = self.sent[-1].reply_markup.inline_keyboard[0][0].callback_data
        await self.send(confirm, button=True)
        await self.dialog.panel.task
        self.assertEqual([m.chat_id for m in self.calls("sendPhoto")], [1,2])
        for post in self.calls("sendPhoto"):
            self.assertEqual(post.photo, "full")
            self.assertEqual(post.caption, "Sticky 2.0\n👀 We're back!")
            self.assertEqual(post.caption_entities[0].type, "bold")
            self.assertIsNone(post.reply_markup)
        self.bot.download.assert_not_awaited()

    async def test_broadcast_replace_and_cancel(self):
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1)
        await self.send("/start",uid=2)
        await self.send("/admin")
        await self.tap("broadcast")
        file = dict(file_id="pic", file_unique_id="pic", width=64, height=32)
        await self.media(photo=[file], media_group_id="album")
        self.assertFalse(self.calls("sendPhoto"))
        await self.media(photo=[file])
        first = self.sent[-1].reply_markup.inline_keyboard[0][0].callback_data
        await self.tap("broadcast")
        await self.media(document=dict(file_id="doc", file_unique_id="doc"), caption="New")
        self.assertEqual(self.calls("sendDocument")[-1].caption,"New")
        second = self.sent[-1].reply_markup.inline_keyboard[0][0].callback_data
        await self.send(first,button=True)
        self.assertIsNone(self.dialog.panel.task)
        await self.send("/cancel")
        await self.send(second,button=True)
        self.assertIsNone(self.dialog.panel.task)
        self.assertFalse(self.calls("sendSticker"))

    async def test_admin_restrictions(self):
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1, deepseek_key="test")
        await self.send("admin:ask:sticker_limit",button=True)
        await self.send("1")
        await self.send("/new Test",uid=2)
        await self.send("admin:switch:7tv:0",button=True)
        await self.send(URL+A,uid=2)
        self.api.fetch_emote.assert_not_called()
        await self.send("admin:switch:7tv:1",button=True)
        await self.send("admin:switch:ai:0",button=True)
        self.db.set_emoji_mode(2,"auto")
        self.lib.ai.request=AsyncMock()
        await self.send(f"{URL}{A} {URL}{B}",uid=2)
        self.lib.ai.request.assert_not_awaited()
        self.assertEqual(self.db.uploaded(2),1)
        self.assertEqual(self.db.scalar("SELECT amount FROM uploads WHERE source='7tv'"),1)
        self.assertFalse(self.calls("addStickerToSet"))
        await self.send("admin:user:2",button=True)
        self.assertIn("addstickers",self.sent[-1].reply_markup.inline_keyboard[0][0].url)

    async def test_admin_balance_alert(self):
        from decimal import Decimal
        from bot.admin import watch_balance
        self.lib.cfg=replace(self.lib.cfg,admin_user_id=1,deepseek_key="test")
        self.db.set_setting("alert_1_low",1)
        values = [{"USD": Decimal("0"), "CNY": Decimal(s)} if s else {"USD": Decimal("0")}
                  for s in ("27.54", None, "5", "4.99", "4.99", "5", "1.50")]
        with patch("bot.admin.balances", new=AsyncMock(side_effect=values)), patch(
                "bot.admin.asyncio.sleep", new=AsyncMock(side_effect=[None]*6+[asyncio.CancelledError])):
            with self.assertRaises(asyncio.CancelledError):
                await watch_balance(self.lib)
        self.assertEqual([m.text.splitlines()[-1] for m in self.calls("sendMessage")],
                         ["4.99 CNY < 5.00 CNY", "1.50 CNY < 5.00 CNY"])

    async def test_admin_currency(self):
        from bot.admin import currency, threshold, watch_balance, display_cost
        from decimal import Decimal
        self.lib.cfg=replace(self.lib.cfg,admin_user_id=1,deepseek_key="test")
        self.db.set_setting("low_cents", 175)
        self.assertEqual(currency(self.db), "CNY")
        self.assertEqual(display_cost(.15,"CNY"), 1)
        self.assertEqual(display_cost(.15,"USD"), .15)
        await self.send("admin:currency:USD:alerts",uid=2,button=True)
        self.assertEqual(currency(self.db), "CNY")
        await self.send("/admin")
        await self.tap("alerts")
        await self.send("admin:ask:threshold:CNY",button=True)
        for invalid in ("0","-1","1.234","NaN"):
            await self.send(invalid)
            self.assertEqual(threshold(self.db,"CNY"), 5)
        await self.send("10,25")
        await self.send("admin:currency:USD:alerts",button=True)
        self.assertEqual(currency(self.db), "USD")
        self.assertEqual(threshold(self.db,"USD"), Decimal("1.75"))
        await self.send("admin:ask:threshold:USD",button=True)
        await self.send("0.50")
        db = Storage(self.lib.cfg.db_path)
        self.assertEqual(currency(db), "USD")
        self.assertEqual(threshold(db,"CNY"), Decimal("10.25"))
        self.assertEqual(threshold(db,"USD"), Decimal("0.50"))
        await self.send("admin:low:1", button=True)
        with patch("bot.admin.balances", new=AsyncMock(return_value={"CNY":Decimal("27.54"), "USD":Decimal("0")})), patch(
                "bot.admin.asyncio.sleep", new=AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await watch_balance(self.lib)
        self.assertIn("0 USD < 0.50 USD",self.sent[-1].text)

    async def test_private_dashboard(self):
        import httpx
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=1, deepseek_key="test-key")
        self.db.set_language(1, "ru")
        response = httpx.Response(200, request=httpx.Request("GET", "https://example.org"),
                                  json={"balance_infos":[{"currency":"USD","total_balance":"8.14"},
                                                         {"currency":"CNY","total_balance":"27.54"}]})
        with patch("bot.admin.httpx.AsyncClient.get", new=AsyncMock(return_value=response)) as get:
            await self.send("/usage", uid=2)
            await self.send("admin:starts:1", uid=2, button=True)
            self.assertFalse(self.db.alerts(1)["starts"])
            get.assert_not_awaited()
            await self.send("/admin")
            await self.tap("usage")
            get.assert_awaited_once()
            self.assertIn("27.54 CNY · 8.14 USD", self.sent[-1].text)
            self.assertIn("Оценка в CNY", self.sent[-1].text)
            self.assertIn("Сегодня", self.sent[-1].text)
            self.assertNotIn("test-key", self.sent[-1].text)
            await self.send("admin:starts:1", button=True)
            self.assertTrue(Storage(self.lib.cfg.db_path).alerts(1)["starts"])
            get.assert_awaited_once()

    async def test_activity(self):
        self.lib.cfg = replace(self.lib.cfg, admin_user_id=2)
        self.db.set_language(2, "ru")
        def alerts():
            return [m.text for m in self.calls("sendMessage") if m.chat_id == 2]
        await self.send("/start")
        self.assertFalse(alerts())
        await self.send("admin:starts:1", uid=2, button=True)
        await self.send("/start", username="Someone")
        self.assertIn("https://t.me/Someone", alerts()[0])
        await self.send("admin:starts:0", uid=2, button=True)
        await self.send("admin:stickers:1", uid=2, button=True)
        await self.send("/start")
        await self.send("/new A & B")
        await self.send(f"{URL}{A} {URL}{B}")
        self.assertEqual(len(alerts()), 2)
        self.assertIn("Новый набор", alerts()[-1])
        self.assertIn("A &amp; B", alerts()[-1])
        self.assertIn("tg://user?id=1", alerts()[-1])
        self.assertIn("+2", alerts()[-1])
        self.assertIn("https://t.me/addstickers/", alerts()[-1])
        await self.send(URL + A)
        self.assertEqual(len(alerts()), 2)
        await self.photo()
        await self.tap("go")
        self.assertEqual(len(alerts()), 3)
        await self.send("admin:stickers:0", uid=2, button=True)
        await self.photo("b")
        await self.tap("go")
        self.assertEqual(len(alerts()), 3)

    async def test_usage_migration_and_windows(self):
        with self.db._connect() as conn:
            conn.execute("INSERT INTO emoji_usage VALUES(1,date('now'),4)")
            conn.execute("INSERT INTO emoji_usage VALUES(2,date('now','-1 day'),3)")
            conn.execute("INSERT INTO emoji_usage VALUES(3,date('now','-7 days'),2)")
        db = Storage(self.lib.cfg.db_path)
        self.assertFalse(db.reserve_ai(1,4))
        day = db.reserve_ai(2,4)
        db.ai_result(2, day, tokens=74, failed=True)
        db.ai_result(2, cached=True)
        rows = Storage(self.lib.cfg.db_path).usage()
        self.assertEqual(tuple(rows[0]), (5,74,1,1,2))
        self.assertEqual([r[0] for r in rows], [5,3,8,10])

    async def test_ai_auto(self):
        await self.send("/new Test")
        await self.send("/emoji")
        await self.tap("auto")
        self.assertEqual(self.db.emoji_mode(1), "fixed")
        self.lib.cfg = replace(self.lib.cfg, deepseek_key="test")
        self.lib.ai.request = AsyncMock(return_value=("😂 😂 😆", {"total_tokens":123}))
        await self.send("/emoji")
        await self.tap("auto")
        await self.send(URL + A)
        await self.send(URL + B + " ❤️")
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😂", "😆"])
        self.assertEqual(self.calls("addStickerToSet")[0].sticker.emoji_list, ["❤️"])
        self.lib.ai.request.assert_awaited_once()
        self.assertEqual(self.db.ai_remaining(1, 150), 149)
        self.assertEqual(tuple(self.db.usage()[0]), (1,123,0,0,1))
        self.assertEqual(self.db.emoji_mode(2), "fixed")

    async def test_ai_preview_request(self):
        import httpx
        self.lib.cfg = replace(self.lib.cfg, deepseek_key="test")
        await self.send("/new Test")
        await self.send("em:auto", button=True)
        self.files["sample"] = self.api.download_emote_bytes.return_value[0]
        response = httpx.Response(200, request=httpx.Request("POST", "https://example.org"),
                                  json={"choices":[{"message":{"content":"😆 😂"}}],
                                        "usage":{"prompt_tokens":120,"completion_tokens":9,"total_tokens":129}})
        with patch("bot.ai_emoji.httpx.AsyncClient.post", new=AsyncMock(return_value=response)) as post:
            await self.media(photo=[dict(file_id="sample", file_unique_id="sample", width=64, height=32)])
            body = post.call_args.kwargs["json"]
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertTrue(body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            self.assertIn("😆 😂", self.sent[-1].text)
            self.assertGreater(self.db.ai_cost(1,1),0)
            await self.tap("emoji")
            await self.send("😎")
            await self.tap("go")
            self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😎"])
            post.assert_awaited_once()

    async def test_ai_7tv_fallback(self):
        self.lib.cfg = replace(self.lib.cfg, deepseek_key="test")
        self.lib.ai.request = AsyncMock(return_value=("unexpected answer", {"total_tokens":42}))
        await self.send("/new Test")
        await self.send("em:auto", button=True)
        await self.send(URL + A)
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, [self.lib.owner(1).default_emoji])
        self.assertIn("where AI failed", self.calls("editMessageText")[-1].text)

    async def test_manual_links(self):
        await self.send("/new Test")
        await self.send("/emoji")
        await self.tap("manual")
        await self.send(URL + A)
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send("😂")
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😂"])

    async def test_ai_pack(self):
        self.lib.cfg = replace(self.lib.cfg, deepseek_key="test", ai_daily_limit=1)
        self.lib.ai.request = AsyncMock(return_value=("😂 😆", {"total_tokens":77}))
        await self.send("/new Test")
        for name in ("a", "b"):
            await self.photo(name)
            await self.tap("go")
        await self.send("card:1", button=True)
        await self.tap("ai_pack")
        confirm = self.button_for("ai_apply")
        await self.send(confirm, uid=2, button=True)
        self.lib.ai.request.assert_not_awaited()
        await self.send(confirm, button=True)
        await self.send(confirm, button=True)
        self.assertEqual(len(self.calls("setStickerEmojiList")), 1)
        self.assertEqual(self.calls("setStickerEmojiList")[0].emoji_list, ["😂", "😆"])
        await self.send("card:1", button=True)
        await self.tap("ai_pack")
        await self.tap("ai_apply")
        self.assertEqual(len(self.calls("setStickerEmojiList")), 2)
        self.lib.ai.request.assert_awaited_once()
        self.assertEqual(self.db.ai_remaining(1, 1), 0)
        self.assertEqual(tuple(self.db.usage()[0]), (1,77,0,1,1))

    async def test_ai_pack_changed_invalid_cancel(self):
        self.lib.cfg = replace(self.lib.cfg, deepseek_key="test")
        self.lib.ai.request = AsyncMock(return_value=("not emoji", {"total_tokens":44}))
        await self.send("/new Test")
        await self.photo()
        await self.tap("go")
        await self.send("card:1", button=True)
        await self.tap("ai_pack")
        pack = next(iter(self.sets.values()))
        pack.stickers[0] = pack.stickers[0].model_copy(update={"emoji":"😅"})
        await self.tap("ai_apply")
        self.lib.ai.request.assert_not_awaited()
        await self.send("card:1", button=True)
        await self.tap("ai_pack")
        await self.tap("ai_apply")
        self.lib.ai.request.assert_awaited_once()
        async def stop(image):
            await self.send("/cancel")
            return "😄", {"total_tokens":10}
        self.lib.ai.request.side_effect = stop
        await self.send("card:1", button=True)
        await self.tap("ai_pack")
        await self.tap("ai_apply")
        self.assertFalse(self.calls("setStickerEmojiList"))
        self.assertEqual(self.lib.ai.request.await_count, 2)

    async def test_cancel_draft(self):
        await self.send("/new Skip")
        await self.send("cancel", button=True)
        await self.send(URL + A)
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send("Test")
        self.assertEqual(self.db.get_active_pack("1").title, "Test")

    async def test_english_then_change_with_draft(self):
        await self.send("/start")
        await self.send("lang:en", button=True, username="New_User")
        self.assertIn("first sticker pack", self.sent[-1].text)
        self.assertEqual(
            self.sent[-1].reply_markup.inline_keyboard[0][0].text, "7TV Stickers by @New_User"
        )
        await self.send("My memes")
        await self.send("/language")
        self.assertIn("Выберите язык", self.sent[-1].text)
        await self.send("lang:ru", button=True)
        self.assertIn("Для «My memes»", self.sent[-1].text)
        await self.send(URL + A)
        self.assertIn("Создал", self.sent[-2].text)
        await self.send("lang:en", button=True)
        self.assertIn("Selected pack", self.sent[-1].text)
        await self.send(URL + A)
        self.assertIn("already in", self.sent[-1].text)
        self.assertEqual(len(self.calls("createNewStickerSet")), 1)
        menus = self.calls("setMyCommands")
        self.assertTrue(all(m.scope.chat_id == 1 for m in menus))
        self.assertEqual(
            [m.commands[1].description for m in menus],
            ["Change language", "Сменить язык", "Change language"],
        )

    async def test_shared_languages_survive_restart(self):
        self.lib.cfg = replace(self.lib.cfg, shared_pack_mode=True)
        await self.send("lang:ru", button=True)
        await self.send("lang:en", button=True, uid=2)
        self.lib.db = Storage(self.lib.cfg.db_path)
        self.sent.clear()
        await asyncio.gather(self.send("/help"), self.send("/help", uid=2))
        replies = {m.chat_id: m for m in self.calls("sendMessage")}
        self.assertIn("сменить язык", replies[1].text)
        self.assertIn("change language", replies[2].text)
        self.assertEqual(replies[1].reply_markup.inline_keyboard[0][0].text, "Мои наборы")
        self.assertEqual(replies[2].reply_markup.inline_keyboard[0][0].text, "My packs")

    async def test_language_change_preserves_pending_link(self):
        await self.send(URL + A + " 🔥")
        self.assertIn("I saved your link", self.sent[-1].text)
        await self.send("/language")
        await self.send("lang:ru", button=True)
        self.assertIn("Ссылку сохранил", self.sent[-1].text)
        await self.send("Коты")
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["🔥"])

    async def test_translation_context(self):
        async def translate(lang):
            with use_language(lang):
                await asyncio.sleep(0)
                return await asyncio.to_thread(tr, "not_found")

        ru, en = await asyncio.gather(translate("ru"), translate("en"))
        self.assertIn("Проверьте ссылку", ru)
        self.assertIn("Check the link", en)
        self.assertEqual(tr("not_found"), en)

    async def test_conversion(self):
        raw, _ = self.api.download_emote_bytes.return_value
        out = await convert_emote(raw, animated=False)
        self.assertEqual(Image.open(io.BytesIO(out.data)).size, (512, 256))
        self.assertLess(len(out.data), 512 * 1024)

    def button_for(self, op):
        markup = self.sent[-1].reply_markup
        return next(
            b.callback_data
            for row in markup.inline_keyboard
            for b in row
            if b.callback_data and b.callback_data.split(":")[-1] == op
        )

    async def tap(self, op):
        await self.send(self.button_for(op), button=True)

    async def media(self, **kw):
        payload = message(1, "")
        payload.pop("text")
        payload.update(kw)
        await self.dp.feed_update(self.bot, Update.model_validate({"update_id": 2, "message": payload}))

    async def photo(self, name="photo"):
        image = io.BytesIO()
        Image.new("RGBA", (64, 32), "orange" if name == "b" else "blue").save(image, format="PNG")
        self.files[name] = image.getvalue()
        await self.media(
            photo=[dict(file_id=name, file_unique_id=name, width=64, height=32)], caption=URL + A + " 😍"
        )

    async def test_photo_name_preview_and_replay(self):
        await self.photo()
        self.assertIn("first sticker pack", self.sent[-1].text)
        await self.send("Pictures")
        self.assertIn("Pictures", self.sent[-1].text)
        commit = self.button_for("go")
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send(commit, uid=2, button=True)
        self.assertFalse(self.calls("createNewStickerSet"))
        await self.send(commit, button=True)
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😍"])
        self.assertEqual(len(self.calls("sendSticker")), 2)
        self.assertTrue(self.sent[-1].sticker.startswith("file_final"))
        self.api.fetch_emote.assert_not_called()
        await self.send(commit, button=True)
        self.assertFalse(self.calls("addStickerToSet"))

    async def test_two_previews_and_expiry(self):
        await self.send("/new Test")
        await self.photo("a")
        cancel = self.button_for("dismiss")
        await self.photo("b")
        commit = self.button_for("go")
        await self.send(cancel, button=True)
        await self.send(commit, button=True)
        self.assertEqual(len(self.calls("createNewStickerSet")), 1)
        await self.photo()
        stale = self.button_for("go")
        for flow in self.dialog.studio.flows.values():
            flow.expires = 0
        await self.send(stale, button=True)
        self.assertFalse(self.calls("addStickerToSet"))

    async def test_external_edits_and_readd(self):
        await self.send("/new Old")
        await self.send(URL + A)
        pack = self.db.get_active_pack("1")
        self.sets[pack.name] = self.sets[pack.name].model_copy(
            update={"title": "Renamed pack", "stickers": [sticker("ext", pack.name)]}
        )
        await self.send("/packs")
        self.assertIn("Renamed pack", self.sent[-1].reply_markup.inline_keyboard[0][0].text)
        self.assertFalse(self.db.find_emote("1", pack.collection, A))
        await self.send(URL + A)
        self.assertEqual(self.db.pack_size(pack.name), 2)
        self.assertIn("Renamed pack", self.sent[-2].text)
        await self.send("card:1", button=True)
        await self.tap("rename")
        await self.send("New name")
        self.assertEqual(self.db.get_active_pack("1").title, "New name")

    async def test_tg_merge_and_replay(self):
        await self.send("/new Mixed")
        for i, fmt in enumerate(["animated", "video"]):
            name = f"Old{i}"
            self.sets[name] = StickerSet(
                name=name,
                title=name,
                sticker_type="regular",
                stickers=[sticker("shared", name), sticker("item" + str(i), name, fmt, "😂")],
            )
            await self.send("https://t.me/addstickers/" + name)
            await self.tap("draft" if i == 0 else "to.1")
            await self.tap("go")
            self.assertEqual(self.sent[-1].__api_method__, "sendSticker")
        pack = self.db.get_active_pack("1")
        self.assertEqual(self.db.pack_size(pack.name), 3)
        await self.send("t.me/addstickers/Old0")
        await self.tap("to.1")
        self.assertIn("already in", self.sent[-1].text)
        self.assertEqual(len(self.sets["Old0"].stickers), 2)
        self.assertEqual(len(self.calls("addStickerToSet")), 2)

    async def test_full_part_and_free_slots(self):
        self.assertEqual(split_counts([], 270), [120, 120, 30])
        self.assertEqual(split_counts([119, 100], 24), [120, 120, 3])
        await self.send("/new Full")
        await self.send(URL + A)
        p = self.db.get_active_pack("1")
        self.sets[p.name].stickers.extend(sticker(f"extra{i}", p.name) for i in range(119))
        await self.send(URL + B)
        self.assertEqual(self.db.get_active_pack("1").part_number, 2)
        self.sets[p.name].stickers.pop()
        await self.send("use:1", button=True)
        await self.send(URL + SET)
        self.assertEqual(len(self.sets[p.name].stickers), 120)
        self.assertEqual(len(self.db.list_packs("1")), 2)

    async def test_move_permissions_and_delete(self):
        await self.send("/new Source")
        await self.send(URL + A + " " + URL + B)
        source = self.db.get_active_pack("1")
        item = self.sets[source.name].stickers[0]
        await self.media(sticker=item)
        await self.tap("edit_emoji")
        await self.send("🥳")
        self.assertEqual(self.sets[source.name].stickers[0].emoji, "🥳")
        await self.media(sticker=item)
        await self.tap("move")
        await self.tap("new")
        await self.send("Dest")
        await self.tap("go")
        self.assertEqual(len(self.sets[source.name].stickers), 1)
        await self.send("card:1", button=True)
        await self.tap("delete_pack")
        await self.tap("warning")
        confirm = self.button_for("erase")
        await self.send(confirm, button=True, uid=2)
        self.assertIn(source.name, self.sets)
        await self.send(confirm, button=True)
        self.assertNotIn(source.name, self.sets)
        self.assertEqual(len(self.db.list_packs("1")), 1)

    async def test_bulk_delete(self):
        await self.send("/new Source")
        await self.send(URL + A + " " + URL + B)
        source = self.db.get_active_pack("1")
        item = self.sets[source.name].stickers[0]
        await self.send("card:1", button=True)
        await self.tap("clean")
        await self.tap("collect")
        await self.media(sticker=item)
        await self.tap("uncheck.0")
        await self.media(sticker=item)
        await self.tap("review")
        self.assertFalse(self.calls("deleteStickerFromSet"))
        await self.tap("remove")
        self.assertEqual(self.db.pack_size(source.name), 1)

    async def test_invalid_upload(self):
        await self.media(document=dict(file_id="x", file_unique_id="x", file_size=FILE_LIMIT + 1))
        self.assertIn("20 MB", self.sent[-1].text)
        self.bot.download.assert_not_called()
        with self.assertRaises(ConversionError):
            convert_file(b"not media", "ffmpeg", "trim")
        raw = io.BytesIO()
        Image.new("RGBA", (24, 48), (0, 128, 255, 90)).save(raw, "PNG")
        im = Image.open(io.BytesIO(convert_file(raw.getvalue(), "ffmpeg", "trim").data))
        self.assertEqual(im.size, (256, 512))
        self.assertEqual(im.convert("RGBA").getpixel((2, 2))[3], 90)

    async def test_two_files_before_name(self):
        await self.photo("a")
        await self.photo("b")
        await self.send("First")
        pending = list(self.dialog.studio.flows.values())
        self.assertEqual(len(pending), 2)
        self.assertTrue(all(f.target.title == "First" and "go" in f.allowed for f in pending))
        await self.send("x:" + pending[0].token + ":go", button=True)
        await self.send("x:" + pending[1].token + ":go", button=True)
        self.assertTrue(self.sent[-1].reply_markup)
        await self.tap("go")
        self.assertEqual(len(self.calls("addStickerToSet")), 1)
        self.assertEqual(len(self.calls("createNewStickerSet")), 1)

    async def test_duplicates_and_cancel(self):
        await self.send("/new A")
        await self.send(URL + A)
        await self.send("/new B")
        await self.send(URL + B)
        first, second = self.db.list_packs("1")
        original = self.sets[first.name].stickers[0]
        self.sets[second.name].stickers.append(sticker("copy", second.name))
        self.files["file_copy"] = self.files[original.file_id]
        await self.send("card:2", button=True)
        await self.tap("clean")
        await self.tap("dupes")
        await self.tap("review")
        await self.tap("dismiss")
        self.assertEqual(len(self.sets[second.name].stickers), 2)

    async def test_repeat_media_and_change_emoji(self):
        await self.send("/new Pictures")
        await self.photo()
        await self.tap("emoji")
        await self.send("😂")
        await self.tap("go")
        self.assertEqual(self.calls("createNewStickerSet")[0].stickers[0].emoji_list, ["😂"])
        await self.photo()
        self.assertIn("already in", self.sent[-1].text)

    async def test_import_stop_and_retry(self):
        name = "Old"
        self.sets[name] = StickerSet(
            name=name,
            title=name,
            sticker_type="regular",
            stickers=[sticker(str(i), name) for i in range(3)],
        )
        await self.send("/new Destination")
        await self.send("t.me/addstickers/Old")
        await self.tap("draft")
        original = self.lib.put

        async def stop(*args, **kw):
            res = await original(*args, **kw)
            self.dialog.jobs["1"].stopped = True
            return res

        with patch.object(self.lib, "put", stop):
            await self.tap("go")
        self.assertEqual(self.db.pack_size(self.db.get_active_pack("1").name), 1)
        await self.send("t.me/addstickers/Old")
        await self.tap("to.1")
        await self.tap("go")
        self.assertEqual(self.db.pack_size(self.db.get_active_pack("1").name), 3)

    async def test_shared_non_owner(self):
        self.lib.cfg = replace(self.lib.cfg, shared_pack_mode=True)
        await self.send("/new A")
        await self.send(URL + A)
        await self.send("card:1", button=True, uid=2)
        actions = [b.callback_data for row in self.sent[-1].reply_markup.inline_keyboard for b in row]
        self.assertFalse(any("delete_pack" in (a or "") for a in actions))
        await self.send("hide:1", button=True, uid=2)
        self.assertTrue(self.db.get_active_pack("shared"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg missing")
    async def test_video(self):
        frames = [Image.new("RGBA", (40, 20), color) for color in ("blue", "orange", "green")]
        raw = io.BytesIO()
        frames[0].save(raw, "WEBP", save_all=True, append_images=frames[1:], duration=[500, 1400, 1700])
        out = await convert_emote(raw.getvalue(), animated=True)
        self.assertTrue(out.was_long)
        self.assertAlmostEqual(out.original_duration, 3.6)
        self.assertTrue(out.data.startswith(b"\x1a\x45\xdf\xa3"))
        self.assertLess(len(out.data), 256 * 1024)


class LocalTests(unittest.TestCase):
    def test_links(self):
        links = f"7tv.app/emotes/{A}?abc 🔥\nhttps://cdn.7tv.app/emote/{B}/4x.webp ❤️ {URL}{A}"
        self.assertEqual(extract_emote_requests(links), [(A, "🔥"), (B, "❤️")])
        self.assertFalse(extract_emote_requests("https://bad7tv.app/emotes/" + A))

    def test_duration(self):
        frames, _, _, duration = _apply_duration_policy([(None, 0.08)] * 300, "speedup")
        self.assertEqual(len(frames), 300)
        self.assertLess(duration, 3)
        _, _, _, duration = _apply_duration_policy([(None, 5), (None, 1)], "trim")
        self.assertLess(duration, 3)

    def test_setup_preserves_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            path = Path(tmp) / ".env"
            with patch.object(main, "ENV", path):
                main.save_token(TOKEN)
                self.assertEqual(load_config(path).bot_token, TOKEN)
                self.assertFalse(load_config(path).shared_pack_mode)
                path.write_text("DEFAULT_PACK_TITLE=Тест\nBOT_TOKEN=\n", encoding="utf-8")
                main.save_token(TOKEN)
                self.assertIn("DEFAULT_PACK_TITLE=Тест", path.read_text(encoding="utf-8-sig"))
