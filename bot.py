"""
Modir - ربات مدیریت گروه تلگرام (اشتراکی، با دوره‌ی آزمایشی)
python-telegram-bot v21+ و PostgreSQL (asyncpg)

الزامی: BOT_TOKEN ، DATABASE_URL ، OWNER_ID
تماس:   CONTACT_PHONE ، CONTACT_NAME ، SUPPORT_URL
پرداخت: PLANS (روز:تومان، مثلاً 30:150000,90:420000,365:1400000)
        CARD_NUMBER ، CARD_HOLDER ، BANK_NAME
سایر:   TRIAL_DAYS ، TZ_NAME ، CHANNEL_ID (مثلاً @akhbarmodir)
"""
import asyncio
import html
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from datetime import time as dtime
from functools import wraps
from zoneinfo import ZoneInfo

import asyncpg
from telegram import (
    BotCommand,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyParameters,
    Update,
)
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
log = logging.getLogger("modir")

GROUP_TYPES = (ChatType.GROUP, ChatType.SUPERGROUP)

OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)
TRIAL_DAYS = int(os.environ.get("TRIAL_DAYS", "3") or 3)
TZ = ZoneInfo(os.environ.get("TZ_NAME", "Asia/Tehran"))
CONTACT_PHONE = os.environ.get("CONTACT_PHONE", "").strip()
CONTACT_NAME = os.environ.get("CONTACT_NAME", "پشتیبانی مدیر")
SUPPORT_URL = os.environ.get("SUPPORT_URL", "").strip()
CHANNEL_URL = "https://t.me/akhbarmodir"
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "0123456789" * 2)


def parse_plans() -> dict:
    """PLANS=روز:تومان,...  مثلاً 30:150000,90:420000,365:1400000"""
    out = {}
    for part in os.environ.get("PLANS", "").split(","):
        try:
            d, p = part.strip().split(":", 1)
            d = int(d.strip().translate(DIGITS).replace("_", "").replace(",", ""))
            p = int(
                p.strip().translate(DIGITS).replace("_", "").replace(",", "").replace(" ", "")
            )
            # قیمت باید تومانی باشد؛ عددهای کوچک (مثل دلار) رد می‌شوند
            if d <= 0 or p < 1000:
                continue
            out[d] = p
        except (ValueError, AttributeError):
            continue
    return out


PLANS = parse_plans()
CARD_NUMBER = os.environ.get("CARD_NUMBER", "").strip()
CARD_HOLDER = os.environ.get("CARD_HOLDER", "").strip()
BANK_NAME = os.environ.get("BANK_NAME", "").strip()

DEFAULTS = {
    "lock_links": True,
    "lock_forward": True,
    "anti_flood": True,
    "welcome": True,
    "word_filter": False,
    "bad_words": [],
    "welcome_text": "👋 {name} به گروه «{title}» خوش آمدید!\nلطفاً قوانین را با /rules بخوانید.",
    "max_warns": 3,
    "rules": "قوانین هنوز تنظیم نشده است. ادمین‌ها با /setrules آن را بنویسند.",
    # اشتراک
    "trial_start": None,
    "paid_until": None,
    "reminded": None,
    # قفل گروه
    "lock_start": None,
    "lock_end": None,
    "locked": False,
    "lock_auto": False,
    "saved_perms": None,
    "suppress": None,
    "lock_err": False,
}
TOGGLES = {
    "lock_links": "🔗 قفل لینک",
    "lock_forward": "↪️ قفل فوروارد",
    "anti_flood": "⚡ ضد اسپم",
    "welcome": "👋 خوش‌آمدگویی",
    "word_filter": "🚫 فیلتر کلمات",
}

LINK_RE = re.compile(r"(https?://|www\.|t\.me/|telegram\.me/)", re.I)
FLOOD_MESSAGES = 7  # تعداد پیام
FLOOD_SECONDS = 10  # در این بازه
FLOOD_MUTE_MIN = 5  # مدت سکوت

flood = defaultdict(deque)
_admin_cache: dict = {}  # (chat_id, user_id) -> (زمان، ادمین بودن)

DAILY_TIPS = [
    "🛡 ربات مدیر قفل لینک را به‌صورت رایگان دارد؛ کافی است ربات را ادمین گروه کنید.",
    "🔒 با /lockschedule 23:00 07:00 می‌توانید گروه را هر شب قفل و صبح باز کنید.",
    "⚠️ با /warn روی پیام کاربر، اخطار ثبت می‌شود و بعد از حد مشخص، کاربر بن می‌شود.",
    "⚡ ضد اسپم، کاربران پرفلود را به‌طور خودکار موقت بی‌صدا می‌کند.",
    "📜 با /setrules قوانین گروه را بنویسید تا اعضا با /rules آن را ببینند.",
    "🎁 هر گروه ۳ روز اول همه‌ی امکانات را رایگان دارد. برای شروع ربات را به گروه اضافه کنید.",
]


# ───────────────────────── دیتابیس ─────────────────────────
async def init_db(app: Application):
    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"])
    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS modir_chats (
            chat_id BIGINT PRIMARY KEY,
            data JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS modir_warns (
            chat_id BIGINT,
            user_id BIGINT,
            n INT NOT NULL DEFAULT 0,
            PRIMARY KEY (chat_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS modir_tickets (
            owner_msg_id BIGINT PRIMARY KEY,
            user_id BIGINT NOT NULL
        );
        """
    )
    app.bot_data["pool"] = pool
    app.bot_data["cache"] = {}
    await app.bot.set_my_commands(
        [
            BotCommand("help", "راهنما و لیست دستورات"),
            BotCommand("rules", "قوانین گروه"),
            BotCommand("status", "وضعیت اشتراک گروه (ادمین‌ها)"),
            BotCommand("buy", "خرید یا تمدید اشتراک (ادمین‌ها)"),
            BotCommand("support", "تماس با سازنده"),
            BotCommand("contact", "شماره تماس"),
            BotCommand("settings", "تنظیمات گروه (ادمین‌ها)"),
            BotCommand("lockschedule", "قفل و بازشدن زمان‌دار گروه"),
            BotCommand("lock", "قفل کردن گروه"),
            BotCommand("unlock", "باز کردن گروه"),
            BotCommand("setrules", "تعیین قوانین (ادمین‌ها)"),
            BotCommand("setwelcome", "پیام خوش‌آمدگویی (ادمین‌ها)"),
            BotCommand("warn", "اخطار به کاربر (ریپلای)"),
            BotCommand("unwarn", "کم کردن اخطار (ریپلای)"),
            BotCommand("ban", "بن کاربر (ریپلای)"),
            BotCommand("unban", "رفع بن (ریپلای)"),
            BotCommand("mute", "بی‌صدا کردن (ریپلای)"),
            BotCommand("unmute", "رفع بی‌صدایی (ریپلای)"),
            BotCommand("del", "حذف پیام (ریپلای)"),
            BotCommand("pin", "پین کردن پیام (ریپلای)"),
            BotCommand("unpin", "برداشتن پین (ریپلای)"),
            BotCommand("addword", "افزودن کلمه ممنوعه"),
            BotCommand("delword", "حذف کلمه ممنوعه"),
            BotCommand("words", "لیست کلمات ممنوعه"),
        ]
    )
    if app.job_queue:
        app.job_queue.run_repeating(expiry_job, interval=6 * 3600, first=60)
        app.job_queue.run_repeating(lock_job, interval=60, first=20)
        if CHANNEL_ID:
            app.job_queue.run_daily(
                daily_channel_post,
                time=dtime(hour=10, minute=0, tzinfo=TZ),
            )
    else:
        log.warning("job-queue نصب نیست؛ قفل زمان‌دار و یادآوری اشتراک کار نمی‌کند.")


async def close_db(app: Application):
    await app.bot_data["pool"].close()


async def get_settings(ctx, chat_id: int) -> dict:
    cache = ctx.bot_data["cache"]
    if chat_id not in cache:
        raw = await ctx.bot_data["pool"].fetchval(
            "SELECT data FROM modir_chats WHERE chat_id=$1", chat_id
        )
        cache[chat_id] = {**DEFAULTS, **(json.loads(raw) if raw else {})}
    return cache[chat_id]


async def save_settings(ctx, chat_id: int, s: dict):
    ctx.bot_data["cache"][chat_id] = s
    await ctx.bot_data["pool"].execute(
        """
        INSERT INTO modir_chats (chat_id, data) VALUES ($1, $2::jsonb)
        ON CONFLICT (chat_id) DO UPDATE SET data = EXCLUDED.data
        """,
        chat_id,
        json.dumps(s),
    )


async def change_warn(ctx, chat_id: int, user_id: int, delta: int) -> int:
    return await ctx.bot_data["pool"].fetchval(
        """
        INSERT INTO modir_warns (chat_id, user_id, n) VALUES ($1, $2, GREATEST($3, 0))
        ON CONFLICT (chat_id, user_id)
        DO UPDATE SET n = GREATEST(modir_warns.n + $3, 0)
        RETURNING n
        """,
        chat_id,
        user_id,
        delta,
    )


async def reset_warn(ctx, chat_id: int, user_id: int):
    await ctx.bot_data["pool"].execute(
        "DELETE FROM modir_warns WHERE chat_id=$1 AND user_id=$2", chat_id, user_id
    )


# ───────────────────────── اشتراک ─────────────────────────
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def ensure_trial(ctx, chat_id: int) -> dict:
    """اولین بار که گروه از ربات استفاده کند، دوره‌ی آزمایشی شروع می‌شود."""
    s = await get_settings(ctx, chat_id)
    if not s.get("trial_start") and not s.get("paid_until"):
        s["trial_start"] = now_utc().isoformat()
        await save_settings(ctx, chat_id, s)
    return s


def premium_until(s: dict):
    ends = []
    if s.get("paid_until"):
        ends.append(datetime.fromisoformat(s["paid_until"]))
    if s.get("trial_start"):
        ends.append(datetime.from