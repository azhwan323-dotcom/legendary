"""ربات فروش خدمات تلگرام با سیستم امتیاز. راهنما در README.md"""
import asyncio
import csv
import io
import logging
import os
import re
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import RetryAfter, TelegramError
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    MessageHandler,
    PicklePersistence,
    filters,
)

import db
from catalog import (
    CHANNEL_MEMBER_SERVICES,
    D,
    GROUP_MEMBER_SERVICES,
    POINT_PACKS,
    REACTION_SERVICES,
    START_BOT_SERVICES,
    VIEW_MODES,
    VIEW_TIERS,
)
from db import fmt_pts

log = logging.getLogger("bot")

# ================= تنظیمات =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID") or "8218445560")
REQUIRED_CHANNEL = os.environ.get("REQUIRED_CHANNEL") or "@DARKZONE_ch"
REQUIRED_CHANNEL_URL = os.environ.get("REQUIRED_CHANNEL_URL") or f"https://t.me/{REQUIRED_CHANNEL.lstrip('@')}"
CARD_NUMBER = os.environ.get("CARD_NUMBER") or "6277601368307607"
CARD_HOLDER = os.environ.get("CARD_HOLDER") or "امینی"

SERVICES = {
    "gm": GROUP_MEMBER_SERVICES,
    "cm": CHANNEL_MEMBER_SERVICES,
    "sb": START_BOT_SERVICES,
    "rx": REACTION_SERVICES,
}

BTN_GROUP = "🟢 ممبر گروه"
BTN_CHANNEL = "🔵 ممبر کانال"
BTN_VIEW = "🟣 ویو پست تلگرام"
BTN_REACTION = "🟡 رای اکشن پست تلگرام"
BTN_START = "🚀 استارت ربات"
BTN_POINTS = "💎 امتیاز من"
BTN_ORDERS = "📦 سفارشات"
BTN_PROFILE = "👤 پنل کاربری"
BTN_SUPPORT = "💬 پشتیبانی"
BTN_HELP = "📖 راهنما"
BTN_CANCEL = "❌ انصراف"

MAIN_MENU = ReplyKeyboardMarkup(
    [
        [BTN_GROUP, BTN_CHANNEL],
        [BTN_VIEW, BTN_REACTION],
        [BTN_START, BTN_POINTS],
        [BTN_ORDERS, BTN_PROFILE],
        [BTN_SUPPORT, BTN_HELP],
    ],
    resize_keyboard=True,
)
CANCEL_MENU = ReplyKeyboardMarkup([[BTN_CANCEL]], resize_keyboard=True)

LINK_RE = re.compile(r"^(https?://)?(t\.me|telegram\.me)/\S+$|^@[A-Za-z]\w{3,31}$", re.IGNORECASE)

HELP_TEXT = (
    "📖 <b>راهنمای ربات</b>\n\n"
    "<b>۱. گرفتن امتیاز</b>\n"
    "• با لینک دعوت: هر دوستی که با لینک تو بیاید و عضو کانال شود، ۱ امتیاز.\n"
    "• با خرید: از «💎 امتیاز من» یک پک انتخاب کن، کارت‌به‌کارت کن و فیش را بفرست.\n\n"
    "<b>۲. ثبت سفارش</b>\n"
    "سرویس را انتخاب کن، لینک و تعداد را بفرست و بعد از دیدن هزینه تأیید کن.\n\n"
    "<b>۳. پیگیری</b>\n"
    "وضعیت هر سفارش در «📦 سفارشات» است. اگر سفارشی رد شود، امتیازش برمی‌گردد.\n\n"
    "در هر مرحله با «❌ انصراف» یا /cancel برگرد."
)


def kb(*rows):
    """هر ردیف: لیستی از (متن, callback_data)."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t, callback_data=d) for t, d in row] for row in rows]
    )


def reset(context):
    context.user_data.clear()


async def safe_send(context, chat_id, text, **kwargs) -> bool:
    """اگر گیرنده ربات را بلاک کرده باشد، خطا نمی‌دهد."""
    try:
        await context.bot.send_message(chat_id, text, **kwargs)
        return True
    except TelegramError as e:
        log.warning("send to %s failed: %s", chat_id, e)
        return False


# ================= جوین اجباری =================
async def is_joined(user_id: int, context) -> bool:
    if user_id == ADMIN_ID:
        return True
    try:
        member = await context.bot.get_chat_member(REQUIRED_CHANNEL, user_id)
    except TelegramError as e:
        log.warning("membership check failed (is the bot admin in %s?): %s", REQUIRED_CHANNEL, e)
        return False
    return member.status in ("member", "administrator", "creator")


async def passes_gate(update: Update, context) -> bool:
    user = update.effective_user
    if not await is_joined(user.id, context):
        await update.effective_message.reply_text(
            "🔒 برای استفاده از ربات، ابتدا عضو کانال زیر شو و بعد روی «عضو شدم» بزن.",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("📢 عضویت در کانال", url=REQUIRED_CHANNEL_URL)],
                    [InlineKeyboardButton("✅ عضو شدم", callback_data="check_join")],
                ]
            ),
        )
        return False
    ref = db.reward_referrer(user.id)
    if ref:
        await safe_send(context, ref, "🎁 یک نفر با لینک تو عضو شد. ۱ امتیاز گرفتی.")
    return True


def ref_link(context, user_id: int) -> str:
    return f"https://t.me/{context.bot.username}?start=ref_{user_id}"


# ================= دستورها =================
async def welcome(update: Update, context):
    user = update.effective_user
    await update.effective_message.reply_text(
        f"🎉 خوش اومدی {escape(user.first_name)}!\n"
        f"🔗 لینک اختصاصی دعوتت:\n{ref_link(context, user.id)}\n\n"
        "یکی از دکمه‌های منو را انتخاب کن 👇",
        reply_markup=MAIN_MENU,
    )


async def start_cmd(update: Update, context):
    reset(context)
    arg = context.args[0] if context.args else ""
    match = re.fullmatch(r"ref_(\d{1,15})", arg)
    db.ensure_user(update.effective_user, int(match.group(1)) if match else 0)
    if await passes_gate(update, context):
        await welcome(update, context)


async def cancel_cmd(update: Update, context):
    reset(context)
    await update.message.reply_text("لغو شد.", reply_markup=MAIN_MENU)


async def help_cmd(update: Update, context):
    await update.message.reply_text(HELP_TEXT, reply_markup=MAIN_MENU)


# ================= صفحه‌های منو =================
async def show_points(update: Update, context):
    user = update.effective_user
    row = db.get_user(user.id)
    await update.message.reply_text(
        "💎 <b>امتیازهای تو</b>\n"
        f"• موجودی: <code>{row['points']}</code>\n"
        f"• کل کسب‌شده: <code>{row['earned_points']}</code>\n"
        f"• کل مصرف‌شده: <code>{row['spent_points']}</code>\n"
        f"• دعوت موفق: <code>{row['referrals']}</code>\n\n"
        f"🔗 لینک دعوت:\n{ref_link(context, user.id)}\n\n"
        "برای خرید امتیاز یک پک انتخاب کن 👇",
        reply_markup=kb(
            *[[(f"💳 {p['points']} امتیاز | {p['price']}", f"buy:{key}")] for key, p in POINT_PACKS.items()]
        ),
    )


async def show_profile(update: Update, context):
    user = update.effective_user
    row = db.get_user(user.id)
    await update.message.reply_text(
        "👤 <b>پنل کاربری</b>\n"
        f"• نام: {escape(user.full_name)}\n"
        f"• آیدی عددی: <code>{user.id}</code>\n"
        f"• رتبه: <b>#{db.get_rank(user.id)}</b>\n"
        f"• موجودی: <code>{row['points']}</code>\n"
        f"• زیرمجموعه: <code>{row['referrals']}</code>"
    )


async def show_orders(update: Update, context):
    rows = db.user_orders(update.effective_user.id)
    if not rows:
        await update.message.reply_text("📦 هنوز سفارشی ثبت نکردی.")
        return
    blocks = [
        f"<code>{r['tracking_code']}</code> | <b>{r['status']}</b>\n"
        f"{r['service_name']}\nتعداد: {r['quantity']} | {r['cost_points']} امتیاز | {r['created_at']}"
        for r in rows
    ]
    await update.message.reply_text("📦 <b>آخرین سفارش‌ها</b>\n\n" + "\n\n".join(blocks))


async def show_service_list(update: Update, prefix: str, heading: str):
    await update.message.reply_text(
        heading,
        reply_markup=kb(
            *[
                [(f"{item['title']} | {fmt_pts(item.get('base_pts', item.get('pts')))} ام", f"srv:{prefix}:{key}")]
                for key, item in SERVICES[prefix].items()
            ]
        ),
    )


async def show_views(update: Update):
    await update.message.reply_text(
        "🟣 بسته ویو را انتخاب کن 👇",
        reply_markup=kb(
            *[[(f"👁 {t['label']} | {fmt_pts(t['pts'])} ام", f"tier:{k}")] for k, t in VIEW_TIERS.items()]
        ),
    )


async def start_support(update: Update, context):
    context.user_data["mode"] = "support"
    await update.message.reply_text(
        "💬 پیامت را بفرست (متن، عکس، فایل، صوت یا استیکر).", reply_markup=CANCEL_MENU
    )


MENU = {
    BTN_GROUP: lambda u, c: show_service_list(u, "gm", "🟢 نوع ممبر گروه را انتخاب کن 👇"),
    BTN_CHANNEL: lambda u, c: show_service_list(u, "cm", "🔵 نوع ممبر کانال را انتخاب کن 👇"),
    BTN_START: lambda u, c: show_service_list(u, "sb", "🚀 نوع استارت ربات را انتخاب کن 👇"),
    BTN_REACTION: lambda u, c: show_service_list(u, "rx", "🟡 نوع ری‌اکشن را انتخاب کن 👇"),
    BTN_VIEW: lambda u, c: show_views(u),
    BTN_POINTS: show_points,
    BTN_PROFILE: show_profile,
    BTN_ORDERS: show_orders,
    BTN_SUPPORT: start_support,
    BTN_HELP: help_cmd,
}


# ================= پیام‌ها (متن و رسانه) =================
async def on_message(update: Update, context):
    user = update.effective_user
    msg = update.message
    text = (msg.text or "").strip()
    db.ensure_user(user)

    if text == BTN_CANCEL:
        await cancel_cmd(update, context)
        return
    if text in MENU:  # زدن دکمه منو، مرحله نیمه‌کاره را لغو می‌کند
        reset(context)
        if await passes_gate(update, context):
            await MENU[text](update, context)
        return

    mode = context.user_data.get("mode")
    if user.id == ADMIN_ID and mode == "admin_reply":
        await admin_send_reply(update, context)
    elif user.id == ADMIN_ID and mode in ("give_id", "give_amount"):
        await admin_give_step(update, context, text)
    elif user.id == ADMIN_ID and mode == "broadcast":
        context.user_data["broadcast_msg"] = msg.message_id
        context.user_data["mode"] = None
        await msg.reply_text(
            "همین پیام برای همه کاربران ارسال شود؟",
            reply_markup=kb([("✅ ارسال", "adm:send"), ("❌ لغو", "adm:abort")]),
        )
    elif not await passes_gate(update, context):
        return
    elif mode == "support":
        await forward_support(update, context)
    elif mode == "wait_receipt":
        await receive_receipt(update, context)
    elif mode == "wait_link":
        await receive_link(update, context, text)
    elif mode == "wait_qty":
        await receive_qty(update, context, text)
    else:
        await msg.reply_text("از دکمه‌های منو استفاده کن 👇", reply_markup=MAIN_MENU)


async def forward_support(update: Update, context):
    user = update.effective_user
    try:
        await context.bot.send_message(
            ADMIN_ID,
            f"💬 پیام پشتیبانی از {escape(user.full_name)} (<code>{user.id}</code>)",
            reply_markup=kb([("✉️ پاسخ به کاربر", f"reply:{user.id}")]),
        )
        await update.message.copy(ADMIN_ID)
    except TelegramError as e:
        log.error("support message not delivered: %s", e)
        await update.message.reply_text("⚠️ ارسال نشد. کمی بعد دوباره امتحان کن.")
        return
    reset(context)
    await update.message.reply_text("✅ پیامت برای پشتیبانی ارسال شد.", reply_markup=MAIN_MENU)


async def admin_send_reply(update: Update, context):
    target = context.user_data["reply_to"]
    reset(context)
    try:
        await context.bot.send_message(target, "📩 <b>پاسخ پشتیبانی:</b>")
        await update.message.copy(target)
        result = "✅ پاسخ ارسال شد."
    except TelegramError:
        result = "⚠️ ارسال نشد؛ احتمالاً کاربر ربات را بلاک کرده."
    await update.message.reply_text(result, reply_markup=MAIN_MENU)


# ================= خرید امتیاز =================
async def receive_receipt(update: Update, context):
    msg = update.message
    if not (msg.text or msg.photo or msg.document):
        await msg.reply_text("⚠️ عکس فیش، فایل آن یا کد پیگیری را بفرست.")
        return
    user = update.effective_user
    pack = POINT_PACKS.get(context.user_data["pack"])
    if not pack:  # پکی که بعد از تغییر لیست قیمت حذف شده
        reset(context)
        await msg.reply_text(
            "⚠️ لیست قیمت تغییر کرده. از «💎 امتیاز من» دوباره پک را انتخاب کن. اگر واریز کرده‌ای به پشتیبانی پیام بده.",
            reply_markup=MAIN_MENU,
        )
        return
    topup_id = db.create_topup(
        user.id, pack["points"], pack["price"], msg.text or msg.caption or "", msg.chat_id, msg.message_id
    )
    reset(context)
    await msg.reply_text(
        f"✅ فیش ثبت شد (شماره {topup_id}). بعد از تأیید ادمین امتیاز واریز می‌شود.",
        reply_markup=MAIN_MENU,
    )
    await notify_topup(context, topup_id, user.id, pack["points"], pack["price"], msg.chat_id, msg.message_id)


async def notify_topup(context, topup_id, user_id, points, price, chat_id, message_id):
    await safe_send(
        context,
        ADMIN_ID,
        f"🧾 <b>فیش واریزی #{topup_id}</b>\n• کاربر: <code>{user_id}</code>\n• پک: {points} امتیاز ({price})\n"
        "فیش در پیام بعدی:",
        reply_markup=kb([("✅ تأیید و واریز", f"ok:t:{topup_id}"), ("❌ رد", f"no:t:{topup_id}")]),
    )
    try:
        await context.bot.copy_message(ADMIN_ID, chat_id, message_id)
    except TelegramError as e:
        log.warning("receipt %s not copied: %s", topup_id, e)


# ================= ثبت سفارش =================
async def ask_link(message, context, cfg):
    reset(context)
    context.user_data.update(mode="wait_link", cfg=cfg)
    await message.reply_text(
        "🔗 لینک گروه، کانال، پست یا ربات را بفرست (مثل <code>https://t.me/...</code> یا <code>@username</code>):",
        reply_markup=CANCEL_MENU,
    )


async def receive_link(update: Update, context, text: str):
    if len(text) > 200 or not LINK_RE.match(text):
        await update.message.reply_text("⚠️ لینک تلگرام معتبر نیست. دوباره بفرست.")
        return
    context.user_data["link"] = text
    cfg = context.user_data["cfg"]
    if cfg["min_qty"] == cfg["max_qty"]:  # بسته‌های ویو تعداد ثابت دارند
        await confirm_order(update.message, context, cfg["min_qty"])
        return
    context.user_data["mode"] = "wait_qty"
    await update.message.reply_text(f"🔢 تعداد را بفرست (بین {cfg['min_qty']} تا {cfg['max_qty']}):")


async def receive_qty(update: Update, context, text: str):
    cfg = context.user_data["cfg"]
    if not text.isdecimal() or not cfg["min_qty"] <= int(text) <= cfg["max_qty"]:
        await update.message.reply_text(f"⚠️ یک عدد بین {cfg['min_qty']} تا {cfg['max_qty']} بفرست.")
        return
    await confirm_order(update.message, context, int(text))


async def confirm_order(message, context, qty: int):
    cfg = context.user_data["cfg"]
    cost = D(fmt_pts(cfg["base_pts"] * D(qty) / D(cfg["min_qty"])))
    context.user_data.update(mode="confirm", qty=qty, cost=cost)
    await message.reply_text(
        "🧾 <b>پیش‌فاکتور</b>\n"
        f"• سرویس: {cfg['title']}\n"
        f"• لینک: {escape(context.user_data['link'])}\n"
        f"• تعداد: {qty}\n"
        f"• هزینه: <code>{fmt_pts(cost)}</code> امتیاز",
        reply_markup=kb([("✅ ثبت سفارش", "order:yes"), ("❌ لغو", "order:no")]),
    )


def order_admin_kb(order_id: int):
    return kb([("✅ انجام شد", f"ok:o:{order_id}"), ("❌ رد و برگشت امتیاز", f"no:o:{order_id}")])


def order_admin_text(order_id, code, user_id, service, link, qty, cost) -> str:
    return (
        f"📥 <b>سفارش #{order_id}</b>\n• کد: <code>{code}</code>\n• کاربر: <code>{user_id}</code>\n"
        f"• سرویس: {service}\n• لینک: {escape(link)}\n• تعداد: {qty}\n• امتیاز: {cost}"
    )


async def submit_order(q, context):
    data = context.user_data
    if data.get("mode") != "confirm":
        await q.message.reply_text("این پیش‌فاکتور منقضی شده. سرویس را دوباره انتخاب کن.")
        return
    cfg, link, qty, cost = data["cfg"], data["link"], data["qty"], data["cost"]
    reset(context)
    user = q.from_user
    result = db.place_order(user.id, cfg["title"], link, qty, cost)
    if not result:
        await q.message.reply_text(
            f"❌ امتیاز کافی نداری.\n• لازم: <code>{fmt_pts(cost)}</code>\n"
            f"• موجودی: <code>{db.get_user(user.id)['points']}</code>",
            reply_markup=MAIN_MENU,
        )
        return
    order_id, code = result
    await q.message.reply_text(
        f"✅ سفارش ثبت شد.\n• کد پیگیری: <code>{code}</code>\n• کسر شده: <code>{fmt_pts(cost)}</code>",
        reply_markup=MAIN_MENU,
    )
    await safe_send(
        context,
        ADMIN_ID,
        order_admin_text(order_id, code, user.id, cfg["title"], link, qty, fmt_pts(cost)),
        reply_markup=order_admin_kb(order_id),
    )


# ================= پنل ادمین =================
ADMIN_KB = kb(
    [("📊 آمار", "adm:stats"), ("👥 آمار دقیق کاربران", "adm:users")],
    [("📥 سفارش‌های باز", "adm:orders"), ("🧾 فیش‌های باز", "adm:topups")],
    [("➕ اضافه کردن امتیاز کاربر", "adm:give")],
    [("📢 پیام همگانی", "adm:broadcast")],
)


async def admin_cmd(update: Update, context):
    reset(context)
    await update.message.reply_text(
        "🛠 <b>پنل ادمین</b>\nتغییر دستی امتیاز: <code>/give آیدی مقدار</code>", reply_markup=ADMIN_KB
    )


async def give_cmd(update: Update, context):
    try:
        uid, amount = int(context.args[0]), D(context.args[1])
        if len(context.args) != 2 or not amount.is_finite() or abs(amount) > 100000:
            raise ValueError
    except (IndexError, ValueError, ArithmeticError):
        await update.message.reply_text("فرمت: <code>/give 123456 10</code> (عدد منفی = کم کردن)")
        return
    if not db.give_points(uid, amount):
        await update.message.reply_text("⚠️ کاربر پیدا نشد یا موجودی منفی می‌شود.")
        return
    await update.message.reply_text("✅ انجام شد.")
    await safe_send(context, uid, f"💎 موجودی تو {fmt_pts(amount)} امتیاز تغییر کرد.")


async def admin_give_step(update: Update, context, text: str):
    """دو مرحله: اول آیدی عددی کاربر، بعد مقدار امتیاز."""
    msg = update.message
    if context.user_data["mode"] == "give_id":
        if not (text.isdecimal() and len(text) <= 15) or not db.get_user(int(text)):
            await msg.reply_text("⚠️ کاربری با این آیدی پیدا نشد. کاربر باید یک بار ربات را استارت کرده باشد. دوباره بفرست:")
            return
        context.user_data.update(mode="give_amount", give_to=int(text))
        row = db.get_user(int(text))
        await msg.reply_text(
            f"👤 {escape(row['full_name'] or '')} | موجودی: <code>{row['points']}</code>\n"
            "🔢 چند امتیاز اضافه شود؟"
        )
        return
    try:
        amount = D(text)
        if not amount.is_finite() or not D("0.01") <= amount <= 100000:
            raise ValueError
        amount = D(fmt_pts(amount))
    except (ValueError, ArithmeticError):
        await msg.reply_text("⚠️ یک عدد مثبت بفرست (حداکثر 100000).")
        return
    uid = context.user_data["give_to"]
    reset(context)
    db.give_points(uid, amount)
    await msg.reply_text(
        f"✅ {fmt_pts(amount)} امتیاز به <code>{uid}</code> اضافه شد. "
        f"موجودی جدید: <code>{db.get_user(uid)['points']}</code>",
        reply_markup=MAIN_MENU,
    )
    await safe_send(context, uid, f"💎 {fmt_pts(amount)} امتیاز به حسابت اضافه شد.")


async def broadcast(context, from_chat: int, message_id: int):
    sent = failed = 0
    for uid in db.all_user_ids():
        for _ in range(2):
            try:
                await context.bot.copy_message(uid, from_chat, message_id)
                sent += 1
                break
            except RetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except TelegramError:
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(0.05)  # محدودیت سرعت تلگرام
    await safe_send(context, ADMIN_ID, f"📢 ارسال تمام شد. موفق: {sent} | ناموفق: {failed}")


def users_csv(users) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["آیدی", "نام کاربری", "نام", "موجودی", "کسب‌شده", "مصرف‌شده", "دعوت", "سفارش", "تاریخ عضویت (UTC)"])
    for u in users:
        # جلوگیری از اجرای فرمول هنگام باز کردن در اکسل
        name, username = (
            "'" + v if v.startswith(("=", "+", "-", "@")) else v
            for v in (u["full_name"] or "", u["username"] or "")
        )
        writer.writerow(
            [u["user_id"], username, name, u["points"], u["earned_points"], u["spent_points"],
             u["referrals"], u["orders"], u["joined_at"] or ""]
        )
    return out.getvalue().encode("utf-8-sig")


async def send_user_report(q):
    r = db.user_report()
    top = "\n".join(
        f"{i}. {escape((u['full_name'] or '-')[:30])} (<code>{u['user_id']}</code>): {u['points']}"
        for i, u in enumerate(r["top"], 1)
    )
    await q.message.reply_text(
        "👥 <b>آمار دقیق کاربران</b>\n"
        f"• کل کاربران: {r['total']}\n"
        f"• جدید در ۲۴ ساعت: {r['day']} | ۷ روز: {r['week']} | ۳۰ روز: {r['month']}\n"
        f"• خریدار امتیاز: {r['buyers']}\n"
        f"• دارای سفارش: {r['orderers']}\n"
        f"• دعوت‌کننده: {r['inviters']} (مجموع دعوت موفق: {r['invited']})\n\n"
        "💎 <b>امتیازها</b>\n"
        f"• موجودی کل کاربران: {fmt_pts(r['balance'])}\n"
        f"• مصرف‌شده: {fmt_pts(r['spent'])}\n"
        f"• فروخته‌شده: {fmt_pts(r['sold'])}\n\n"
        "📦 <b>سفارش‌ها</b>\n" + "\n".join(f"• {s}: {n}" for s, n in r["statuses"].items())
        + (f"\n\n🏆 <b>بیشترین موجودی</b>\n{top}" if top else "")
    )
    if r["users"]:
        await q.message.reply_document(
            users_csv(r["users"]), filename="users.csv", caption="📄 لیست کامل کاربران"
        )


async def admin_action(q, context, action: str):
    if action == "stats":
        s = db.stats()
        await q.message.reply_text(
            f"📊 کاربران: {s['users']}\nکل سفارش‌ها: {s['orders']}\n"
            f"سفارش باز: {s['pending_orders']}\nفیش باز: {s['pending_topups']}"
        )
    elif action == "users":
        await send_user_report(q)
    elif action == "orders":
        rows = db.pending("orders")
        if not rows:
            await q.message.reply_text("سفارش بازی نیست.")
        for r in rows:
            await q.message.reply_text(
                order_admin_text(
                    r["id"], r["tracking_code"], r["user_id"], r["service_name"],
                    r["target_link"], r["quantity"], r["cost_points"],
                ),
                reply_markup=order_admin_kb(r["id"]),
            )
    elif action == "topups":
        rows = db.pending("topups")
        if not rows:
            await q.message.reply_text("فیش بازی نیست.")
        for r in rows:
            await notify_topup(
                context, r["id"], r["user_id"], r["points"], r["price"],
                r["receipt_chat_id"], r["receipt_message_id"],
            )
    elif action == "give":
        reset(context)
        context.user_data["mode"] = "give_id"
        await q.message.reply_text("🆔 آیدی عددی کاربر را بفرست:", reply_markup=CANCEL_MENU)
    elif action == "broadcast":
        context.user_data["mode"] = "broadcast"
        await q.message.reply_text("پیام همگانی را بفرست:", reply_markup=CANCEL_MENU)
    elif action == "send":
        message_id = context.user_data.pop("broadcast_msg", None)
        if message_id:
            await q.edit_message_text("📢 در حال ارسال…")
            context.application.create_task(broadcast(context, q.message.chat.id, message_id))
    elif action == "abort":
        reset(context)
        await q.edit_message_text("لغو شد.")


async def admin_decide(q, context, approve: bool, kind: str, item_id: int):
    row = db.close_order(item_id, approve) if kind == "o" else db.close_topup(item_id, approve)
    await q.edit_message_reply_markup(None)
    if not row:
        await q.message.reply_text("این مورد قبلاً بررسی شده است.")
        return
    if kind == "o":
        text = (
            f"🏁 سفارش <code>{row['tracking_code']}</code> انجام شد."
            if approve
            else f"❌ سفارش <code>{row['tracking_code']}</code> رد شد و {row['cost_points']} امتیاز برگشت."
        )
    else:
        text = (
            f"🎉 خرید تأیید شد و {row['points']} امتیاز به حسابت اضافه شد."
            if approve
            else f"❌ فیش شماره {row['id']} تأیید نشد. با پشتیبانی در تماس باش."
        )
    delivered = await safe_send(context, row["user_id"], text)
    await q.message.reply_text(
        ("✅ تأیید شد." if approve else "❌ رد شد.") + ("" if delivered else " (پیام به کاربر نرسید)")
    )


# ================= دکمه‌های شیشه‌ای =================
async def on_callback(update: Update, context):
    q = update.callback_query
    action, _, arg = (q.data or "").partition(":")

    if action in ("adm", "ok", "no", "reply"):
        if q.from_user.id != ADMIN_ID:
            await q.answer("دسترسی نداری.", show_alert=True)
            return
        await q.answer()
        if action == "adm":
            await admin_action(q, context, arg)
        elif action == "reply":
            reset(context)
            context.user_data.update(mode="admin_reply", reply_to=int(arg))
            await q.message.reply_text("✍️ پاسخ را بفرست:", reply_markup=CANCEL_MENU)
        else:
            kind, _, item_id = arg.partition(":")
            await admin_decide(q, context, action == "ok", kind, int(item_id))
        return

    await q.answer()
    db.ensure_user(q.from_user)
    if not await passes_gate(update, context):
        return

    if action == "check_join":
        await welcome(update, context)
    elif action == "buy" and arg in POINT_PACKS:
        pack = POINT_PACKS[arg]
        reset(context)
        context.user_data.update(mode="wait_receipt", pack=arg)
        await q.message.reply_text(
            f"💳 <b>خرید {pack['points']} امتیاز ({pack['price']})</b>\n"
            f"مبلغ را به کارت زیر واریز کن:\n<code>{CARD_NUMBER}</code> به نام <b>{escape(CARD_HOLDER)}</b>\n\n"
            "بعد عکس فیش یا کد پیگیری را همین‌جا بفرست 👇",
            reply_markup=CANCEL_MENU,
        )
    elif action == "srv":
        prefix, _, key = arg.partition(":")
        cfg = SERVICES.get(prefix, {}).get(key)
        if not cfg:
            return
        price = cfg.get("base_pts", cfg.get("pts"))
        await q.message.reply_text(
            f"📌 <b>{cfg['title']}</b>\n"
            f"• {cfg.get('desc', 'سرویس ' + cfg['title'])}\n"
            f"• نرخ: <code>{fmt_pts(price)}</code> امتیاز برای هر <code>{cfg['min_qty']}</code> عدد\n"
            f"• محدوده: <code>{cfg['min_qty']}</code> تا <code>{cfg['max_qty']}</code>",
            reply_markup=kb([("🛒 سفارش", f"go:{arg}")]),
        )
    elif action == "go":
        prefix, _, key = arg.partition(":")
        cfg = SERVICES.get(prefix, {}).get(key)
        if cfg:
            price = cfg.get("base_pts", cfg.get("pts"))
            await ask_link(q.message, context, {**cfg, "base_pts": price})
    elif action == "tier" and arg in VIEW_TIERS:
        await q.message.reply_text(
            "📌 ویو روی چند پست باشد؟",
            reply_markup=kb(
                *[
                    [(f"{m['title']}" + (f" (+{fmt_pts(m['extra'])} امتیاز)" if m["extra"] else ""), f"view:{arg}:{k}")]
                    for k, m in VIEW_MODES.items()
                ]
            ),
        )
    elif action == "view":
        tier_key, _, mode_key = arg.partition(":")
        tier, mode = VIEW_TIERS.get(tier_key), VIEW_MODES.get(mode_key)
        if tier and mode:
            await ask_link(
                q.message,
                context,
                {
                    "title": f"👁 {tier['label']} ({mode['title']})",
                    "base_pts": tier["pts"] + mode["extra"],
                    "min_qty": tier["qty"],
                    "max_qty": tier["qty"],
                },
            )
    elif action == "order":
        await q.edit_message_reply_markup(None)
        if arg == "yes":
            await submit_order(q, context)
        else:
            reset(context)
            await q.message.reply_text("لغو شد.", reply_markup=MAIN_MENU)


async def on_error(update, context):
    log.error("handler failed", exc_info=context.error)


def build_app(builder=None):
    db.init_db()
    builder = builder or ApplicationBuilder().token(BOT_TOKEN)
    app = (
        builder.defaults(Defaults(parse_mode=ParseMode.HTML))
        .persistence(PicklePersistence(os.path.join(db.DATA_DIR, "state.pickle")))
        .build()
    )
    private = filters.ChatType.PRIVATE
    app.add_handler(CommandHandler("start", start_cmd, private))
    app.add_handler(CommandHandler("cancel", cancel_cmd, private))
    app.add_handler(CommandHandler("help", help_cmd, private))
    admin = private & filters.User(ADMIN_ID)
    app.add_handler(CommandHandler("admin", admin_cmd, admin))
    app.add_handler(CommandHandler("give", give_cmd, admin))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(private & ~filters.COMMAND & filters.UpdateType.MESSAGE, on_message))
    app.add_error_handler(on_error)
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # آدرس درخواست‌ها شامل توکن است
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN تنظیم نشده است! توکن را از @BotFather بگیرید.")
    build_app().run_polling()


if __name__ == "__main__":
    main()
