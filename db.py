"""لایه دیتابیس (SQLite). همه تغییرات امتیاز داخل تراکنش انجام می‌شود."""
import os
import sqlite3
import uuid
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP

from catalog import D

# روی Railway اگر Volume وصل باشد، داده‌ها خودکار روی آن ذخیره می‌شوند
DATA_DIR = os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "."
DB_PATH = os.path.join(DATA_DIR, "bot.db")

PENDING = "در انتظار انجام"
DONE = "تکمیل‌شده"
REJECTED = "رد شده"


def fmt_pts(val: Decimal) -> str:
    s = format(val.quantize(D("0.01"), rounding=ROUND_HALF_UP), "f")
    return s.rstrip("0").rstrip(".") or "0"


@contextmanager
def connect(write: bool = False):
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    with connect(write=True) as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
                points TEXT DEFAULT '0', earned_points TEXT DEFAULT '0',
                spent_points TEXT DEFAULT '0', referrals INTEGER DEFAULT 0,
                referred_by INTEGER DEFAULT 0, ref_rewarded INTEGER DEFAULT 0, joined_at TIMESTAMP)"""
        )
        # کاربران قبلی تاریخ عضویت ندارند (NULL)
        if "joined_at" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]:
            c.execute("ALTER TABLE users ADD COLUMN joined_at TIMESTAMP")
        # دیتابیس نسخه قبلی: پاداش دعوت‌های قدیمی قبلاً پرداخت شده است
        if "ref_rewarded" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]:
            c.execute("ALTER TABLE users ADD COLUMN ref_rewarded INTEGER DEFAULT 0")
            c.execute("UPDATE users SET ref_rewarded = 1 WHERE referred_by != 0")
        c.execute(
            """CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT, tracking_code TEXT UNIQUE,
                user_id INTEGER, service_name TEXT, target_link TEXT,
                quantity INTEGER, cost_points TEXT, status TEXT DEFAULT 'در انتظار انجام',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS topups (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
                points TEXT, price TEXT, note TEXT, status TEXT DEFAULT 'در انتظار انجام',
                receipt_chat_id INTEGER, receipt_message_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
        )


def _change_points(c, user_id: int, amount: Decimal, earned=D(0), spent=D(0)):
    row = c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    c.execute(
        "UPDATE users SET points = ?, earned_points = ?, spent_points = ? WHERE user_id = ?",
        (
            fmt_pts(D(row["points"]) + amount),
            fmt_pts(D(row["earned_points"]) + earned),
            fmt_pts(D(row["spent_points"]) + spent),
            user_id,
        ),
    )


def ensure_user(user, referrer_id: int = 0):
    with connect(write=True) as c:
        if c.execute("SELECT 1 FROM users WHERE user_id = ?", (user.id,)).fetchone():
            c.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                (user.username or "", user.full_name or "", user.id),
            )
            return
        valid = referrer_id != user.id and c.execute(
            "SELECT 1 FROM users WHERE user_id = ?", (referrer_id,)
        ).fetchone()
        c.execute(
            "INSERT INTO users (user_id, username, full_name, referred_by, joined_at) "
            "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (user.id, user.username or "", user.full_name or "", referrer_id if valid else 0),
        )


def reward_referrer(user_id: int) -> int:
    """یک بار، بعد از عضویت در کانال، به معرف ۱ امتیاز می‌دهد. آیدی معرف یا 0 برمی‌گرداند."""
    with connect(write=True) as c:
        row = c.execute(
            "SELECT referred_by FROM users WHERE user_id = ? AND referred_by != 0 AND ref_rewarded = 0",
            (user_id,),
        ).fetchone()
        if not row:
            return 0
        ref = row["referred_by"]
        c.execute("UPDATE users SET ref_rewarded = 1 WHERE user_id = ?", (user_id,))
        c.execute("UPDATE users SET referrals = referrals + 1 WHERE user_id = ?", (ref,))
        _change_points(c, ref, D(1), earned=D(1))
        return ref


def get_user(user_id: int):
    with connect() as c:
        return c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()


def get_rank(user_id: int) -> int:
    with connect() as c:
        rows = c.execute("SELECT user_id, points FROM users").fetchall()
    rows.sort(key=lambda r: D(r["points"]), reverse=True)
    return next((i for i, r in enumerate(rows, 1) if r["user_id"] == user_id), len(rows) + 1)


def place_order(user_id: int, service: str, link: str, qty: int, cost: Decimal):
    """امتیاز را کم و سفارش را ثبت می‌کند. اگر موجودی کافی نباشد None."""
    with connect(write=True) as c:
        row = c.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row or D(row["points"]) < cost:
            return None
        _change_points(c, user_id, -cost, spent=cost)
        code = "ORD-" + uuid.uuid4().hex[:8].upper()
        cur = c.execute(
            """INSERT INTO orders (tracking_code, user_id, service_name, target_link, quantity, cost_points)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (code, user_id, service, link, qty, fmt_pts(cost)),
        )
        return cur.lastrowid, code


def close_order(order_id: int, approve: bool):
    """فقط سفارش در انتظار را می‌بندد (دکمه دوباره بی‌اثر است). رد کردن، امتیاز را برمی‌گرداند."""
    with connect(write=True) as c:
        row = c.execute(
            "SELECT * FROM orders WHERE id = ? AND status = ?", (order_id, PENDING)
        ).fetchone()
        if not row:
            return None
        c.execute("UPDATE orders SET status = ? WHERE id = ?", (DONE if approve else REJECTED, order_id))
        if not approve:
            cost = D(row["cost_points"])
            _change_points(c, row["user_id"], cost, spent=-cost)
        return row


def create_topup(user_id: int, points: int, price: str, note: str, chat_id: int, message_id: int) -> int:
    with connect(write=True) as c:
        return c.execute(
            """INSERT INTO topups (user_id, points, price, note, receipt_chat_id, receipt_message_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, str(points), price, note, chat_id, message_id),
        ).lastrowid


def close_topup(topup_id: int, approve: bool):
    """هر فیش فقط یک بار تأیید یا رد می‌شود."""
    with connect(write=True) as c:
        row = c.execute(
            "SELECT * FROM topups WHERE id = ? AND status = ?", (topup_id, PENDING)
        ).fetchone()
        if not row:
            return None
        c.execute("UPDATE topups SET status = ? WHERE id = ?", (DONE if approve else REJECTED, topup_id))
        if approve:
            pts = D(row["points"])
            _change_points(c, row["user_id"], pts, earned=pts)
        return row


def give_points(user_id: int, amount: Decimal) -> bool:
    """تغییر دستی موجودی توسط ادمین. موجودی منفی نمی‌شود."""
    with connect(write=True) as c:
        row = c.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row or D(row["points"]) + amount < 0:
            return False
        _change_points(c, user_id, amount, earned=max(amount, D(0)))
        return True


def user_orders(user_id: int, limit: int = 15):
    with connect() as c:
        return c.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()


def pending(table: str, limit: int = 10):
    assert table in ("orders", "topups")
    with connect() as c:
        return c.execute(
            f"SELECT * FROM {table} WHERE status = ? ORDER BY id LIMIT ?", (PENDING, limit)
        ).fetchall()


def all_user_ids():
    with connect() as c:
        return [r["user_id"] for r in c.execute("SELECT user_id FROM users")]


def stats() -> dict:
    with connect() as c:
        one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
        return {
            "users": one("SELECT COUNT(*) FROM users"),
            "orders": one("SELECT COUNT(*) FROM orders"),
            "pending_orders": one("SELECT COUNT(*) FROM orders WHERE status = ?", PENDING),
            "pending_topups": one("SELECT COUNT(*) FROM topups WHERE status = ?", PENDING),
        }


def user_report() -> dict:
    """آمار دقیق کاربران به همراه لیست کامل آن‌ها."""
    with connect() as c:
        users = c.execute(
            """SELECT u.*, COUNT(o.id) AS orders FROM users u
               LEFT JOIN orders o ON o.user_id = u.user_id
               GROUP BY u.user_id ORDER BY u.rowid"""
        ).fetchall()
        count = lambda sql, *a: c.execute(sql, a).fetchone()[0]
        since = "SELECT COUNT(*) FROM users WHERE joined_at >= datetime('now', ?)"
        report = {
            "users": users,
            "total": len(users),
            "day": count(since, "-1 day"),
            "week": count(since, "-7 days"),
            "month": count(since, "-30 days"),
            "buyers": count("SELECT COUNT(DISTINCT user_id) FROM topups WHERE status = ?", DONE),
            "orderers": sum(1 for u in users if u["orders"]),
            "inviters": sum(1 for u in users if u["referrals"]),
            "invited": sum(u["referrals"] for u in users),
            "balance": sum((D(u["points"]) for u in users), D(0)),
            "spent": sum((D(u["spent_points"]) for u in users), D(0)),
            "sold": sum(
                (D(r["points"]) for r in c.execute("SELECT points FROM topups WHERE status = ?", (DONE,))), D(0)
            ),
            "statuses": {
                s: count("SELECT COUNT(*) FROM orders WHERE status = ?", s) for s in (PENDING, DONE, REJECTED)
            },
        }
    report["top"] = sorted(users, key=lambda u: D(u["points"]), reverse=True)[:10]
    return report
