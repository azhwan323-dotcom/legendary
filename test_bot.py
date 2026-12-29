"""آزمایش آفلاین: هندلرهای واقعی با یک تلگرام ساختگی."""
import itertools
import json
import os
import tempfile
import unittest

os.environ["DATA_DIR"] = tempfile.mkdtemp()

from telegram import Update
from telegram.ext import ApplicationBuilder
from telegram.request import BaseRequest

import bot
import db

ADMIN = bot.ADMIN_ID


class FakeTelegram(BaseRequest):
    def __init__(self):
        self.calls, self.joined = [], True

    read_timeout = 5

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        name = url.rsplit("/", 1)[1]
        p = request_data.parameters if request_data else {}
        self.calls.append((name, p))
        msg = {"message_id": 1, "date": 0, "chat": {"id": p.get("chat_id", 1), "type": "private"}}
        result = {
            "getMe": {"id": 9, "is_bot": True, "first_name": "b", "username": "test_bot"},
            "getChatMember": {
                "status": "member" if self.joined else "left",
                "user": {"id": p.get("user_id", 1), "is_bot": False, "first_name": "u"},
            },
            "copyMessage": {"message_id": 2},
            "answerCallbackQuery": True,
        }.get(name, msg)
        return 200, json.dumps({"ok": True, "result": result}).encode()


class BotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for f in ("bot.db", "state.pickle"):
            path = os.path.join(db.DATA_DIR, f)
            if os.path.exists(path):
                os.remove(path)
        self.tg = FakeTelegram()
        builder = ApplicationBuilder().token("1:x").request(self.tg).get_updates_request(FakeTelegram())
        self.app = bot.build_app(builder)
        self.errors = []

        async def record(update, context):
            self.errors.append(context.error)

        self.app.error_handlers.clear()
        self.app.add_error_handler(record)
        await self.app.initialize()
        self.ids = itertools.count(1)

    async def asyncTearDown(self):
        await self.app.shutdown()
        self.assertEqual(self.errors, [])

    def message(self, uid, text=None, **extra):
        m = {
            "message_id": next(self.ids), "date": 0,
            "chat": {"id": uid, "type": "private"},
            "from": {"id": uid, "is_bot": False, "first_name": "<u>"},
            **extra,
        }
        if text:
            m["text"] = text
            if text.startswith("/"):
                m["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return m

    async def feed(self, **update):
        self.tg.calls.clear()
        u = Update.de_json({"update_id": next(self.ids), **update}, self.app.bot)
        await self.app.process_update(u)

    async def send(self, uid, text=None, **extra):
        await self.feed(message=self.message(uid, text, **extra))

    async def press(self, uid, data):
        cq = {"id": "1", "chat_instance": "1", "data": data,
              "from": {"id": uid, "is_bot": False, "first_name": "u"},
              "message": self.message(uid, "x")}
        await self.feed(callback_query=cq)

    def points(self, uid):
        return db.get_user(uid)["points"]

    async def test_photo_receipt_credits_only_once(self):
        await self.send(5, "/start")
        await self.press(5, "buy:pack_10")
        await self.send(5, photo=[{"file_id": "a", "file_unique_id": "a", "width": 1, "height": 1}])
        await self.press(ADMIN, "ok:t:1")
        await self.press(ADMIN, "ok:t:1")
        await self.press(ADMIN, "no:t:1")
        self.assertEqual(self.points(5), "10")

    async def test_text_support_reaches_admin_and_reply_returns(self):
        await self.send(5, bot.BTN_SUPPORT)
        await self.send(5, "سلام")
        self.assertIn(("copyMessage", ADMIN), [(n, p.get("chat_id")) for n, p in self.tg.calls])
        await self.press(ADMIN, "reply:5")
        await self.send(ADMIN, "جواب")
        self.assertIn(("copyMessage", 5), [(n, p.get("chat_id")) for n, p in self.tg.calls])

    async def order(self, uid):
        await self.press(uid, "go:gm:gm_1d")
        await self.send(uid, "bad link")
        await self.send(uid, "@mygroup")
        await self.send(uid, "10")
        await self.send(uid, "1000")
        await self.press(uid, "order:yes")

    async def test_order_reject_refunds_once(self):
        await self.send(5, "/start")
        await self.send(ADMIN, "/give 5 3")
        await self.order(5)
        self.assertEqual(self.points(5), "1")
        await self.press(5, "order:yes")  # دوبار زدن، سفارش دوم نمی‌سازد
        await self.press(5, "no:o:1")  # کاربر عادی دسترسی ندارد
        self.assertEqual(self.points(5), "1")
        await self.press(ADMIN, "no:o:1")
        await self.press(ADMIN, "no:o:1")
        self.assertEqual(self.points(5), "3")
        self.assertEqual(db.stats()["orders"], 1)

    async def test_not_enough_points(self):
        await self.send(5, "/start")
        await self.order(5)
        self.assertEqual(db.stats()["orders"], 0)

    async def test_view_pack_skips_quantity(self):
        await self.send(5, "/start")
        await self.send(ADMIN, "/give 5 10")
        await self.press(5, "tier:v_1000")
        await self.press(5, "view:v_1000:vm_5")
        await self.send(5, "https://t.me/ch/1")
        await self.press(5, "order:yes")
        self.assertEqual(self.points(5), "7")

    async def test_referral_paid_after_join_only_once(self):
        await self.send(5, "/start")
        self.tg.joined = False
        await self.send(6, "/start ref_5")
        self.assertEqual(self.points(5), "0")
        self.tg.joined = True
        await self.press(6, "check_join")
        await self.press(6, "check_join")
        self.assertEqual(self.points(5), "1")

    async def test_admin_adds_points_in_two_steps(self):
        await self.send(5, "/start")
        await self.press(ADMIN, "adm:give")
        await self.send(ADMIN, "999")  # کاربر ناشناس
        await self.send(ADMIN, "5")
        await self.send(ADMIN, "-3")
        await self.send(ADMIN, "abc")
        await self.send(ADMIN, "۱۰")
        await self.send(ADMIN, "10")  # مرحله تمام شده، دوباره اضافه نمی‌شود
        self.assertEqual(self.points(5), "10")

    async def test_detailed_user_report(self):
        await self.send(5, "/start")
        await self.send(6, "/start ref_5")
        await self.press(5, "adm:users")  # کاربر عادی دسترسی ندارد
        self.assertNotIn("sendDocument", [n for n, _ in self.tg.calls])
        await self.press(ADMIN, "adm:users")
        sent = dict(self.tg.calls)
        self.assertIn("کل کاربران: 2", sent["sendMessage"]["text"])
        self.assertIn("جدید در ۲۴ ساعت: 2", sent["sendMessage"]["text"])
        self.assertIn("sendDocument", sent)

    async def test_non_member_is_locked_out(self):
        self.tg.joined = False
        for text in ("/start", bot.BTN_POINTS, bot.BTN_GROUP):
            await self.send(5, text)
            self.assertIn("عضو کانال", self.tg.calls[-1][1]["text"])
        await self.press(5, "go:gm:gm_1d")
        self.assertIn("عضو کانال", self.tg.calls[-1][1]["text"])

    async def test_every_screen_and_admin_panel(self):
        for text in list(bot.MENU) + [bot.BTN_CANCEL, "/help", "/cancel", "hello"]:
            await self.send(5, text)
            self.assertTrue(self.tg.calls, text)
        for prefix, items in bot.SERVICES.items():
            for key in items:
                await self.press(5, f"srv:{prefix}:{key}")
                await self.press(5, f"go:{prefix}:{key}")
        await self.send(ADMIN, "/admin")
        for a in ("stats", "orders", "topups", "broadcast"):
            await self.press(ADMIN, f"adm:{a}")
        await self.send(ADMIN, "news")
        await self.press(ADMIN, "adm:abort")


if __name__ == "__main__":
    unittest.main()
