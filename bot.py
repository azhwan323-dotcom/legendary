
import io
import os
import sqlite3
import uuid
from decimal import Decimal, ROUND_HALF_UP
from PIL import Image, ImageDraw, ImageFont
from telegram import (
    Update,
    ReplyKeyboardMarkup,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ================= تنظیمات =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "8218445560"))
REQUIRED_CHANNEL = os.environ.get("REQUIRED_CHANNEL", "@DARKZONE_ch")
REQUIRED_CHANNEL_URL = "https://t.me/DARKZONE_ch"

CARD_NUMBER = "6277601368307607"
CARD_HOLDER = "امینی"

DB_PATH = "bot.db"


def D(val) -> Decimal:
    return Decimal(str(val))


def fmt_pts(val: Decimal) -> str:
    q = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = format(q, "f").rstrip("0").rstrip(".")
    return s if s else "0"


# پک‌های خرید امتیاز
POINT_PACKS = {
    "pack_5": {"points": 5, "price": "۲۰,۰۰۰ تومان"},
    "pack_10": {"points": 10, "price": "۴۰,۰۰۰ تومان"},
    "pack_20": {"points": 20, "price": "۸۰,۰۰۰ تومان"},
    "pack_30": {"points": 30, "price": "۱۲۰,۰۰۰ تومان"},
}

# سرویس‌های ممبر گروه (نرخ پایه برای حداقل تعداد)
GROUP_MEMBER_SERVICES = {
    "gm_1d": {
        "title": "🟢 ممبر ۱ روزه ریزش",
        "desc": "این ممبرها حدود ۱ روز در گروه می‌مانند و سپس خارج می‌شوند. مناسب تست سریع.",
        "base_pts": D("1"),
        "min_qty": 500,
        "max_qty": 5000,
    },
    "gm_7d": {
        "title": "🔵 ممبر ۷ روزه",
        "desc": "این ممبرها حدود ۷ روز در گروه باقی می‌مانند و کیفیت بالاتری نسبت به ۱ روزه دارند.",
        "base_pts": D("3"),
        "min_qty": 500,
        "max_qty": 5000,
    },
    "gm_30d": {
        "title": "🟣 ممبر ۳۰ روزه",
        "desc": "ماندگاری حدود ۳۰ روزه در گروه با پایداری مناسب برای رشد پیوسته.",
        "base_pts": D("5"),
        "min_qty": 1000,
        "max_qty": 10000,
    },
    "gm_perm": {
        "title": "🟡 ممبر دائمی بدون ریزش",
        "desc": "بهترین گزینه برای ماندگاری بلندمدت و کمترین ریزش ممکن در گروه.",
        "base_pts": D("8"),
        "min_qty": 1000,
        "max_qty": 10000,
    },
}

# سرویس‌های ممبر کانال (+1 برای 7 روزه، +2 برای 30 روزه، +3 برای دائمی نسبت به گروه)
CHANNEL_MEMBER_SERVICES = {
    "cm_1d": {
        "title": "🟢 ممبر کانال ۱ روزه ریزش",
        "desc": "عضویت موقت حدود ۱ روزه در کانال؛ پس از آن احتمال ریزش وجود دارد.",
        "base_pts": D("1"),
        "min_qty": 500,
        "max_qty": 5000,
    },
    "cm_7d": {
        "title": "🔵 ممبر کانال ۷ روزه",
        "desc": "عضویت حدود ۷ روزه در کانال (۱ امتیاز بیشتر از ممبر گروه).",
        "base_pts": D("4"),
        "min_qty": 500,
        "max_qty": 5000,
    },
    "cm_30d": {
        "title": "🟣 ممبر کانال ۳۰ روزه",
        "desc": "عضویت حدود ۳۰ روزه در کانال (۲ امتیاز بیشتر از ممبر گروه).",
        "base_pts": D("7"),
        "min_qty": 1000,
        "max_qty": 10000,
    },
    "cm_perm": {
        "title": "🟡 ممبر کانال دائمی بدون ریزش",
        "desc": "پایدارترین حالت کانال با کمترین ریزش (۳ امتیاز بیشتر از ممبر گروه).",
        "base_pts": D("11"),
        "min_qty": 1000,
        "max_qty": 10000,
    },
}

# استارت ربات: خالی + ۱ تا ۱۲ جوین
START_BOT_SERVICES = {
    "sb_0": {"title": "⚪ استارت خالی", "joins": 0, "base_pts": D("1"), "min_qty": 500, "max_qty": 15000},
    "sb_1": {"title": "🟢 استارت ۱ جوین", "joins": 1, "base_pts": D("2"), "min_qty": 500, "max_qty": 20000},
    "sb_2": {"title": "🟢 استارت ۲ جوین", "joins": 2, "base_pts": D("3"), "min_qty": 500, "max_qty": 22000},
    "sb_3": {"title": "🔵 استارت ۳ جوین", "joins": 3, "base_pts": D("4"), "min_qty": 500, "max_qty": 25000},
    "sb_4": {"title": "🔵 استارت ۴ جوین", "joins": 4, "base_pts": D("6"), "min_qty": 500, "max_qty": 25000},
    "sb_5": {"title": "🟣 استارت ۵ جوین", "joins": 5, "base_pts": D("7.5"), "min_qty": 500, "max_qty": 25000},
    "sb_6": {"title": "🟣 استارت ۶ جوین", "joins": 6, "base_pts": D("9.5"), "min_qty": 500, "max_qty": 30000},
    "sb_7": {"title": "🟣 استارت ۷ جوین", "joins": 7, "base_pts": D("11.5"), "min_qty": 500, "max_qty": 30000},
    "sb_8": {"title": "🟡 استارت ۸ جوین", "joins": 8, "base_pts": D("13.5"), "min_qty": 500, "max_qty": 30000},
    "sb_9": {"title": "🟡 استارت ۹ جوین", "joins": 9, "base_pts": D("16"), "min_qty": 500, "max_qty": 30000},
    "sb_10": {"title": "🟠 استارت ۱۰ جوین", "joins": 10, "base_pts": D("18.5"), "min_qty": 500, "max_qty": 30000},
    "sb_11": {"title": "🟠 استارت ۱۱ جوین", "joins": 11, "base_pts": D("21"), "min_qty": 500, "max_qty": 30000},
    "sb_12": {"title": "🔴 استارت ۱۲ جوین", "joins": 12, "base_pts": D("24"), "min_qty": 500, "max_qty": 30000},
}

# ویو تلگرام
VIEW_TIERS = {
    "v_100": {"label": "۱۰۰ ویو", "qty": 100, "pts": D("0.5")},
    "v_500": {"label": "۵۰۰ ویو", "qty": 500, "pts": D("1.5")},
    "v_1000": {"label": "۱۰۰۰ ویو", "qty": 1000, "pts": D("2")},
    "v_2000": {"label": "۲۰۰۰ ویو", "qty": 2000, "pts": D("2.5")},
    "v_5000": {"label": "۵۰۰۰ ویو", "qty": 5000, "pts": D("3.5")},
    "v_10000": {"label": "۱۰۰۰۰ ویو", "qty": 10000, "pts": D("4.25")},
}

VIEW_MODES = {
    "vm_1": {"title": "تک پست", "extra": D("0")},
    "vm_5": {"title": "۵ پست آخر", "extra": D("1")},
    "vm_10": {"title": "۱۰ پست آخر", "extra": D("2.5")},
    "vm_20": {"title": "۲۰ پست آخر", "extra": D("4")},
}

# ری‌اکشن
REACTION_SERVICES = {
    "rx_pos": {
        "title": "🟢 رای اکشن مثبت ❤️😍⚡💋👍",
        "pts": D("0.5"),
        "min_qty": 35,
        "max_qty": 2000,
    },
    "rx_neg": {
        "title": "🔴 رای اکشن منفی 🍌🖕😡🤣💔",
        "pts": D("0.5"),
        "min_qty": 35,
        "max_qty": 2000,
    },
}

MAIN_MENU = ReplyKeyboardMarkup(
    [
        ["🟢 ممبر گروه", "🔵 ممبر کانال"],
        ["🟣 ویو پست تلگرام", "🟡 رای اکشن پست تلگرام"],
        ["🚀 استارت ربات", "💎 امتیاز من"],
        ["📦 سفارشات", "👤 پنل کاربری"],
        ["💬 پشتیبانی"],
    ],
    resize_keyboard=True,
)


# ================= دیتابیس =================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            points TEXT DEFAULT '0',
            earned_points TEXT DEFAULT '0',
            spent_points TEXT DEFAULT '0',
            referrals INTEGER DEFAULT 0,
            referred_by INTEGER DEFAULT 0
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tracking_code TEXT UNIQUE,
            user_id INTEGER,
            service_name TEXT,
            target_link TEXT,
            quantity INTEGER,
            cost_points TEXT,
            status TEXT DEFAULT 'در انتظار انجام',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def get_user(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row


def ensure_user(user, referrer_id: int = 0):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT user_id, referred_by FROM users WHERE user_id = ?", (user.id,))
    existing = cur.fetchone()
    if not existing:
        ref = referrer_id if referrer_id and referrer_id != user.id else 0
        cur.execute(
            """
            INSERT INTO users (user_id, username, full_name, referred_by)
            VALUES (?, ?, ?, ?)
            """,
            (user.id, user.username or "", user.full_name or "", ref),
        )
        if ref:
            cur.execute("SELECT user_id FROM users WHERE user_id = ?", (ref,))
            if cur.fetchone():
                cur.execute(
                    """
                    UPDATE users
                    SET points = CAST((CAST(points AS REAL) + 1.0) AS TEXT),
                        earned_points = CAST((CAST(earned_points AS REAL) + 1.0) AS TEXT),
                        referrals = referrals + 1
                    WHERE user_id = ?
                    """,
                    (ref,),
                )
    else:
        cur.execute(
            "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
            (user.username or "", user.full_name or "", user.id),
        )
    conn.commit()
    conn.close()


def add_points(user_id: int, amount: Decimal, is_spent: bool = False):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    row = get_user(user_id)
    if not row:
        conn.close()
        return
    pts = D(row[3]) + amount
    earned = D(row[4]) + (amount if amount > 0 else D("0"))
    spent = D(row[5]) + (abs(amount) if is_spent else D("0"))
    cur.execute(
        """
        UPDATE users
        SET points = ?, earned_points = ?, spent_points = ?
        WHERE user_id = ?
        """,
        (fmt_pts(pts), fmt_pts(earned), fmt_pts(spent), user_id),
    )
    conn.commit()
    conn.close()


def get_user_rank(user_id: int) -> int:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT user_id, points FROM users")
    rows = cur.fetchall()
    conn.close()
    rows.sort(key=lambda r: D(r[1]), reverse=True)
    for idx, (uid, _) in enumerate(rows, start=1):
        if uid == user_id:
            return idx
    return len(rows) + 1


def create_order(user_id: int, service_name: str, target_link: str, quantity: int, cost_points: Decimal):
    code = "ORD-" + uuid.uuid4().hex[:6].upper()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO orders (tracking_code, user_id, service_name, target_link, quantity, cost_points)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (code, user_id, service_name, target_link, quantity, fmt_pts(cost_points)),
    )
    conn.commit()
    order_id = cur.lastrowid
    conn.close()
    return order_id, code


def build_orders_image(orders_rows) -> io.BytesIO:
    width = 960
    row_h = 46
    height = 110 + max(1, len(orders_rows)) * row_h
    img = Image.new("RGB", (width, height), (20, 24, 34))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    draw.text((24, 20), "Orders History - Tracking & Status", fill=(255, 215, 90))
    headers = ["ID", "Code", "Service", "Qty", "Pts", "Status"]
    xs = [24, 90, 210, 560, 640, 740]
    for x, h in zip(xs, headers):
        draw.text((x, 60), h, fill=(130, 220, 255))

    y = 100
    for r in orders_rows:
        oid, code, srv, qty, pts, status, _ = r
        vals = [str(oid), str(code), str(srv)[:34], str(qty), str(pts), str(status)[:18]]
        for x, v in zip(xs, vals):
            draw.text((x, y), v, fill=(240, 240, 245))
        y += row_h

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


# ================= جوین اجباری =================
async def is_joined(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    try:
        member = await context.bot.get_chat_member(chat_id=REQUIRED_CHANNEL, user_id=user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        return False


def join_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📢 عضویت در کانال دارک‌زون", url=REQUIRED_CHANNEL_URL)],
            [InlineKeyboardButton("✅ عضو شدم", callback_data="check_join")],
        ]
    )


async def send_join_gate(update: Update):
    msg = (
        "🔒 برای استفاده از ربات، ابتدا عضو کانال زیر شو و بعد روی **«عضو شدم ✅»** بزن:\n"
        f"👉 {REQUIRED_CHANNEL_URL}"
    )
    if update.message:
        await update.message.reply_text(msg, reply_markup=join_keyboard())
    elif update.callback_query:
        await update.callback_query.message.reply_text(msg, reply_markup=join_keyboard())


def ref_link(bot_username: str, user_id: int) -> str:
    return f"https://t.me/{bot_username}?start=ref_{user_id}"


# ================= هندلرها =================
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ref_id = 0
    if context.args and context.args[0].startswith("ref_"):
        try:
            ref_id = int(context.args[0].replace("ref_", ""))
        except ValueError:
            ref_id = 0

    ensure_user(user, referrer_id=ref_id)

    if not await is_joined(user.id, context):
        await send_join_gate(update)
        return

    bot_info = await context.bot.get_me()
    await update.message.reply_text(
        f"🎉 خوش اومدی {user.first_name}!\n"
        f"🔗 لینک اختصاصی دعوتت:\n{ref_link(bot_info.username, user.id)}\n\n"
        "یکی از دکمه‌های منوی اصلی رو انتخاب کن 👇",
        reply_markup=MAIN_MENU,
    )


async def check_join_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    user = q.from_user
    ensure_user(user)

    if await is_joined(user.id, context):
        try:
            await q.message.delete()
        except Exception:
            pass
        bot_info = await context.bot.get_me()
        await context.bot.send_message(
            chat_id=user.id,
            text=(
                "✅ عضویتت تایید شد!\n"
                f"🔗 لینک دعوت اختصاصی تو:\n{ref_link(bot_info.username, user.id)}\n\n"
                "منوی اصلی فعال شد 👇"
            ),
            reply_markup=MAIN_MENU,
        )
    else:
        await q.answer("❌ هنوز عضو کانال نشدی! اول جوین بده.", show_alert=True)


async def show_points_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    row = get_user(user.id)
    bot_info = await context.bot.get_me()
    pts = row[3] if row else "0"
    earned = row[4] if row else "0"
    spent = row[5] if row else "0"
    refs = row[6] if row else 0

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("💳 خرید ۵ امتیاز (۲۰ هزار)", callback_data="buy_pack_5")],
            [InlineKeyboardButton("💳 خرید ۱۰ امتیاز (۴۰ هزار)", callback_data="buy_pack_10")],
            [InlineKeyboardButton("💳 خرید ۲۰ امتیاز (۸۰ هزار)", callback_data="buy_pack_20")],
            [InlineKeyboardButton("💳 خرید ۳۰ امتیاز (۱۲۰ هزار)", callback_data="buy_pack_30")],
        ]
    )
    await update.message.reply_text(
        f"💎 **آمار امتیازهای تو:**\n"
        f"• موجودی فعلی: `{pts}` امتیاز\n"
        f"• کل واریزی/کسب‌شده: `{earned}` امتیاز\n"
        f"• کل برداشت/مصرف‌شده: `{spent}` امتیاز\n"
        f"• تعداد دعوت موفق: `{refs}` نفر (هر دعوت = ۱ امتیاز)\n\n"
        f"🔗 لینک اختصاصی دعوتت:\n{ref_link(bot_info.username, user.id)}\n\n"
        "برای خرید پک امتیاز، یکی از دکمه‌های زیر رو بزن 👇",
        reply_markup=kb,
    )


async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    row = get_user(user.id)
    bot_info = await context.bot.get_me()
    rank = get_user_rank(user.id)
    pts = row[3] if row else "0"
    refs = row[6] if row else 0

    await update.message.reply_text(
        f"👤 **پنل کاربری**\n"
        f"• نام: {user.full_name}\n"
        f"• آیدی عددی: `{user.id}`\n"
        f"• مقام در ربات: **#{rank}**\n"
        f"• موجودی امتیاز: `{pts}`\n"
        f"• تعداد زیرمجموعه: `{refs}`\n\n"
        f"🔗 لینک اختصاصی تو:\n{ref_link(bot_info.username, user.id)}"
    )


async def show_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, tracking_code, service_name, quantity, cost_points, status, created_at
        FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 15
        """,
        (uid,),
    )
    rows = cur.fetchall()
    conn.close()

    if not rows:
        await update.message.reply_text("📦 هنوز هیچ سفارشی ثبت نکردی.")
        return

    lines = ["📦 **لیست آخرین سفارشات تو:**\n"]
    for oid, code, srv, qty, pts, status, dt in rows:
        lines.append(f"#{oid} | `{code}` | {srv} | تعداد: {qty} | {pts} ام | {status} | {dt}")

    img_buf = build_orders_image(rows)
    await update.message.reply_photo(photo=img_buf, caption="\n".join(lines)[:1000])


def member_menu_kb(prefix: str) -> InlineKeyboardMarkup:
    mapping = GROUP_MEMBER_SERVICES if prefix == "gm" else CHANNEL_MEMBER_SERVICES
    rows = []
    for key, item in mapping.items():
        rows.append(
            [
                InlineKeyboardButton(
                    f"{item['title']} | {fmt_pts(item['base_pts'])} ام",
                    callback_data=f"srv_info_{prefix}_{key}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def start_bot_menu_kb() -> InlineKeyboardMarkup:
    rows = []
    for key, item in START_BOT_SERVICES.items():
        rows.append(
            [
                InlineKeyboardButton(
                    f"{item['title']} | {fmt_pts(item['base_pts'])} ام",
                    callback_data=f"srv_info_sb_{key}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def view_tiers_kb() -> InlineKeyboardMarkup:
    rows = []
    for key, item in VIEW_TIERS.items():
        rows.append(
            [
                InlineKeyboardButton(
                    f"👁 {item['label']} | {fmt_pts(item['pts'])} ام",
                    callback_data=f"view_tier_{key}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


def reaction_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🟢 رای اکشن مثبت ❤️😍⚡💋👍 | 0.5 ام", callback_data="srv_info_rx_rx_pos")],
            [InlineKeyboardButton("🔴 رای اکشن منفی 🍌🖕😡🤣💔 | 0.5 ام", callback_data="srv_info_rx_rx_neg")],
        ]
    )


async def handle_menu_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    ensure_user(user)
    text = (update.message.text or "").strip()

    # اگر ادمین در حال پاسخ به کاربر است
    if user.id == ADMIN_ID and context.user_data.get("reply_to_user"):
        target_uid = context.user_data.pop("reply_to_user")
        await context.bot.send_message(chat_id=target_uid, text=f"📩 **پاسخ پشتیبانی:**\n{text}")
        await update.message.reply_text("✅ پاسخ برای کاربر ارسال شد.")
        return

    if not await is_joined(user.id, context):
        await send_join_gate(update)
        return

    if text == "🟢 ممبر گروه":
        await update.message.reply_text("🟢 نوع ممبر گروه رو انتخاب کن 👇", reply_markup=member_menu_kb("gm"))
    elif text == "🔵 ممبر کانال":
        await update.message.reply_text("🔵 نوع ممبر کانال رو انتخاب کن 👇", reply_markup=member_menu_kb("cm"))
    elif text == "🚀 استارت ربات":
        await update.message.reply_text("🚀 نوع استارت ربات رو انتخاب کن 👇", reply_markup=start_bot_menu_kb())
    elif text == "🟣 ویو پست تلگرام":
        await update.message.reply_text("🟣 بسته ویو رو انتخاب کن 👇", reply_markup=view_tiers_kb())
    elif text == "🟡 رای اکشن پست تلگرام":
        await update.message.reply_text("🟡 نوع رای اکشن رو انتخاب کن 👇", reply_markup=reaction_menu_kb())
    elif text == "💎 امتیاز من":
        await show_points_menu(update, context)
    elif text == "👤 پنل کاربری":
        await show_profile(update, context)
    elif text == "📦 سفارشات":
        await show_orders(update, context)
    elif text == "💬 پشتیبانی":
        context.user_data["mode"] = "support"
        await update.message.reply_text(
            "💬 پیام پشتیبانی خودت رو بفرست (متن، عکس، گیف، صوت یا استیکر)."
        )
    else:
        await handle_flow_inputs(update, context, text)


async def handle_flow_inputs(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str):
    mode = context.user_data.get("mode")
    user = update.effective_user

    if mode == "wait_receipt":
        pack_key = context.user_data.pop("pack_key", None)
        context.user_data.pop("mode", None)
        pack = POINT_PACKS.get(pack_key, {"points": 0, "price": "نامشخص"})
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        f"✅ ثبت و واریز {pack['points']} امتیاز",
                        callback_data=f"approve_pts_{user.id}_{pack['points']}",
                    )
                ]
            ]
        )
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                f"💳 **درخواست خرید امتیاز جدید**\n"
                f"• کاربر: {user.full_name} (`{user.id}`)\n"
                f"• پک: {pack['points']} امتیاز ({pack['price']})\n"
                f"• توضیح کاربر: {text}"
            ),
            reply_markup=kb,
        )
        await update.message.reply_text("✅ فیش/توضیحاتت برای ادمین ارسال شد. پس از تایید، امتیاز به حسابت واریز میشه.")
        return

    if mode == "wait_link":
        context.user_data["target_link"] = text
        context.user_data["mode"] = "wait_qty"
        cfg = context.user_data["order_cfg"]
        await update.message.reply_text(
            f"🔢 حالا تعداد را وارد کن (حداقل {cfg['min_qty']} و حداکثر {cfg['max_qty']}):"
        )
        return

    if mode == "wait_qty":
        try:
            qty = int(text)
        except ValueError:
            await update.message.reply_text("⚠️ لطفاً فقط عدد صحیح وارد کن.")
            return

        cfg = context.user_data.get("order_cfg")
        if not cfg:
            context.user_data.clear()
            return

        if qty < cfg["min_qty"] or qty > cfg["max_qty"]:
            await update.message.reply_text(
                f"⚠️ تعداد باید بین {cfg['min_qty']} تا {cfg['max_qty']} باشد."
            )
            return

        # محاسبه خودکار امتیاز متناسب با تعداد نسبت به حداقل
        cost = (cfg["base_pts"] * D(qty)) / D(cfg["min_qty"])
        cost = cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        row = get_user(user.id)
        bal = D(row[3]) if row else D("0")
        if bal < cost:
            await update.message.reply_text(
                f"❌ امتیاز کافی نداری!\n"
                f"• امتیاز مورد نیاز: `{fmt_pts(cost)}`\n"
                f"• موجودی فعلی تو: `{fmt_pts(bal)}`"
            )
            context.user_data.pop("mode", None)
            return

        link = context.user_data.get("target_link", "-")
        add_points(user.id, -cost, is_spent=True)
        order_id, code = create_order(user.id, cfg["title"], link, qty, cost)

        context.user_data.pop("mode", None)
        context.user_data.pop("order_cfg", None)
        context.user_data.pop("target_link", None)

        await update.message.reply_text(
            f"✅ سفارش شما ثبت شد!\n"
            f"• کد پیگیری: `{code}`\n"
            f"• سرویس: {cfg['title']}\n"
            f"• تعداد: {qty}\n"
            f"• امتیاز کسرشده: `{fmt_pts(cost)}`",
            reply_markup=MAIN_MENU,
        )

        admin_kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "✅ ثبت انجام سفارش",
                        callback_data=f"done_order_{order_id}_{user.id}",
                    )
                ]
            ]
        )
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                f"📥 **سفارش جدید #{order_id}**\n"
                f"• کد پیگیری: `{code}`\n"
                f"• کاربر: `{user.id}` (@{user.username or 'ندارد'})\n"
                f"• سرویس: {cfg['title']}\n"
                f"• لینک: {link}\n"
                f"• تعداد: {qty}\n"
                f"• امتیاز: `{fmt_pts(cost)}`"
            ),
            reply_markup=admin_kb,
        )


async def handle_media_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if context.user_data.get("mode") == "support":
        context.user_data.pop("mode", None)
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("✉️ پاسخ به کاربر", callback_data=f"reply_user_{user.id}")]]
        )
        await update.message.copy(
            chat_id=ADMIN_ID,
            caption=f"💬 پیام پشتیبانی از `{user.id}` (@{user.username or 'ندارد'}):",
            reply_markup=kb,
        )
        await update.message.reply_text("✅ پیام شما برای پشتیبانی ارسال شد.")
        return

    if context.user_data.get("mode") == "wait_receipt":
        pack_key = context.user_data.pop("pack_key", None)
        context.user_data.pop("mode", None)
        pack = POINT_PACKS.get(pack_key, {"points": 0, "price": "نامشخص"})
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        f"✅ ثبت و واریز {pack['points']} امتیاز",
                        callback_data=f"approve_pts_{user.id}_{pack['points']}",
                    )
                ]
            ]
        )
        await update.message.copy(
            chat_id=ADMIN_ID,
            caption=(
                f"🧾 **فیش واریزی جدید**\n"
                f"• کاربر: `{user.id}`\n"
                f"• پک: {pack['points']} امتیاز ({pack['price']})"
            ),
            reply_markup=kb,
        )
        await update.message.reply_text("✅ فیش واریزی ارسال شد. منتظر تایید ادمین بمان.")


async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data or ""
    await q.answer()

    if data == "check_join":
        await check_join_cb(update, context)
        return

    # خرید پک امتیاز
    if data.startswith("buy_pack_"):
        key = "pack_" + data.replace("buy_pack_", "")
        pack = POINT_PACKS.get(key)
        if not pack:
            return
        context.user_data["mode"] = "wait_receipt"
        context.user_data["pack_key"] = key
        await q.message.reply_text(
            f"💳 **خرید {pack['points']} امتیاز ({pack['price']})**\n"
            f"لطفاً مبلغ را به کارت زیر واریز کن:\n"
            f"`{CARD_NUMBER}` به نام **{CARD_HOLDER}**\n\n"
            "سپس عکس فیش واریزی یا کد پیگیری را همین‌جا بفرست 👇"
        )
        return

    # تایید امتیاز توسط ادمین
    if data.startswith("approve_pts_") and q.from_user.id == ADMIN_ID:
        parts = data.split("_")
        target_uid = int(parts[2])
        pts = D(parts[3])
        add_points(target_uid, pts, is_spent=False)
        await q.message.edit_text(q.message.text + f"\n\n✅ تایید شد و {pts} امتیاز واریز شد.")
        await context.bot.send_message(
            chat_id=target_uid,
            text=f"🎉 خرید شما تایید شد و **{pts} امتیاز** به حسابت اضافه شد!",
        )
        return

    # ثبت انجام سفارش توسط ادمین
    if data.startswith("done_order_") and q.from_user.id == ADMIN_ID:
        parts = data.split("_")
        order_id = int(parts[2])
        target_uid = int(parts[3])
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("UPDATE orders SET status = 'تکمیل‌شده' WHERE id = ?", (order_id,))
        conn.commit()
        conn.close()
        await q.message.edit_text(q.message.text + "\n\n✅ سفارش ثبت و تکمیل شد.")
        await context.bot.send_message(
            chat_id=target_uid,
            text=f"🏁 **پایان سفارش #{order_id}**\nسفارش شما با موفقیت انجام شد!",
        )
        return

    # پاسخ ادمین به پشتیبانی
    if data.startswith("reply_user_") and q.from_user.id == ADMIN_ID:
        target_uid = int(data.replace("reply_user_", ""))
        context.user_data["reply_to_user"] = target_uid
        await q.message.reply_text(f"✍️ پیام پاسخ خود را برای کاربر `{target_uid}` بنویس:")
        return

    # نمایش جزئیات سرویس‌های ممبر / استارت / ری‌اکشن
    if data.startswith("srv_info_"):
        parts = data.split("_", 3)
        prefix, key = parts[2], parts[3]
        if prefix == "gm":
            cfg = GROUP_MEMBER_SERVICES[key]
        elif prefix == "cm":
            cfg = CHANNEL_MEMBER_SERVICES[key]
        elif prefix == "sb":
            cfg = START_BOT_SERVICES[key]
        else:
            cfg = REACTION_SERVICES[key]

        context.user_data["pending_cfg"] = cfg
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("✅ تایید خرید", callback_data="confirm_srv_buy")]]
        )
        desc = cfg.get("desc", f"سرویس {cfg['title']}")
        await q.message.reply_text(
            f"📌 **{cfg['title']}**\n"
            f"• توضیحات: {desc}\n"
            f"• نرخ پایه: `{fmt_pts(cfg['base_pts'])}` امتیاز برای `{cfg['min_qty']}` عدد\n"
            f"• محدوده سفارش: `{cfg['min_qty']}` تا `{cfg['max_qty']}`",
            reply_markup=kb,
        )
        return

    if data == "confirm_srv_buy":
        cfg = context.user_data.get("pending_cfg")
        if not cfg:
            return
        context.user_data["order_cfg"] = cfg
        context.user_data["mode"] = "wait_link"
        await q.message.reply_text("🔗 لطفاً لینک گروه، کانال یا پست مورد نظر را بفرست:")
        return

    # انتخاب بسته ویو و سپس انتخاب بازه پست‌ها
    if data.startswith("view_tier_"):
        tier_key = data.replace("view_tier_", "")
        context.user_data["view_tier_key"] = tier_key
        kb = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("📄 تک پست (بدون امتیاز اضافه)", callback_data="view_mode_vm_1")],
                [InlineKeyboardButton("📚 ۵ پست آخر (+1 امتیاز)", callback_data="view_mode_vm_5")],
                [InlineKeyboardButton("📚 ۱۰ پست آخر (+2.5 امتیاز)", callback_data="view_mode_vm_10")],
                [InlineKeyboardButton("📚 ۲۰ پست آخر (+4 امتیاز)", callback_data="view_mode_vm_20")],
            ]
        )
        await q.message.reply_text("📌 نوع اجرای ویو را انتخاب کن:", reply_markup=kb)
        return

    if data.startswith("view_mode_"):
        mode_key = data.replace("view_mode_", "")
        tier = VIEW_TIERS[context.user_data.get("view_tier_key", "v_100")]
        vmode = VIEW_MODES[mode_key]
        total_pts = tier["pts"] + vmode["extra"]

        cfg = {
            "title": f"👁 {tier['label']} ({vmode['title']})",
            "base_pts": total_pts,
            "min_qty": tier["qty"],
            "max_qty": tier["qty"],
        }
        context.user_data["order_cfg"] = cfg
        context.user_data["mode"] = "wait_link"
        await q.message.reply_text(
            f"💰 هزینه کل این سفارش: `{fmt_pts(total_pts)}` امتیاز\n"
            "🔗 حالا لینک پست یا کانال را بفرست:"
        )


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است!")
    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu_text))
    app.add_handler(
        MessageHandler(
            filters.PHOTO | filters.VIDEO | filters.VOICE | filters.AUDIO | filters.Sticker.ALL | filters.ANIMATION,
            handle_media_support,
        )
    )

    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
