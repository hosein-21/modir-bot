"""
Modir - ربات مدیریت گروه تلگرام (اشتراکی، با دوره‌ی آزمایشی)
"""

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from telegram import Update, ChatPermissions
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ============== تنظیمات ==============
TOKEN = "TOKEN_HERE"                # ← توکن ربات
DB_PATH = "modir.db"
ADMIN_IDS = [123456789]             # ← آیدی عددی ادمین‌های ربات (نه گروه)
TRIAL_DAYS = 7                      # ← طول دوره آزمایشی
# ===================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# ============== دیتابیس ==============
@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                chat_id    INTEGER PRIMARY KEY,
                owner_id   INTEGER,
                status     TEXT DEFAULT 'trial',
                expires_at TEXT,
                created_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                chat_id       INTEGER PRIMARY KEY,
                welcome_text  TEXT,
                lock_links    INTEGER DEFAULT 0,
                lock_forward  INTEGER DEFAULT 0,
                lock_media    INTEGER DEFAULT 0
            )
        """)


def get_subscription(chat_id):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM subscriptions WHERE chat_id = ?", (chat_id,)
        ).fetchone()


def create_trial(chat_id, owner_id):
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=TRIAL_DAYS)
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO subscriptions "
            "(chat_id, owner_id, status, expires_at, created_at) "
            "VALUES (?, ?, 'trial', ?, ?)",
            (chat_id, owner_id, expires.isoformat(), now.isoformat()),
        )


def extend_subscription(chat_id, days):
    now = datetime.now(timezone.utc)
    row = get_subscription(chat_id)
    base = now
    if row and row["expires_at"]:
        try:
            cur = datetime.fromisoformat(row["expires_at"])
            if cur.tzinfo is None:
                cur = cur.replace(tzinfo=timezone.utc)
            if cur > now:
                base = cur
        except Exception:
            pass
    new_expires = base + timedelta(days=days)
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO subscriptions "
            "(chat_id, owner_id, status, expires_at, created_at) "
            "VALUES (?, ?, 'active', ?, ?)",
            (
                chat_id,
                row["owner_id"] if row else None,
                new_expires.isoformat(),
                row["created_at"] if row else now.isoformat(),
            ),
        )


def is_subscription_active(chat_id) -> bool:
    row = get_subscription(chat_id)
    if not row or not row["expires_at"]:
        return False
    try:
        expires = datetime.fromisoformat(row["expires_at"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return expires > datetime.now(timezone.utc)
    except Exception:
        return False


def is_bot_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


# ============== گاردها ==============
async def require_group_admin(update: Update) -> bool:
    chat = update.effective_chat
    user = update.effective_user
    if chat.type not in ("group", "supergroup"):
        await update.message.reply_text("این دستور فقط در گروه‌ها قابل استفاده است.")
        return False
    member = await chat.get_member(user.id)
    if member.status not in ("administrator", "creator"):
        await update.message.reply_text("فقط ادمین‌های گروه می‌توانند از این دستور استفاده کنند.")
        return False
    return True


async def require_bot_restrict(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat = update.effective_chat
    me = await chat.get_member(context.bot.id)
    if me.status != "administrator" or not getattr(me, "can_restrict_members", False):
        await update.message.reply_text(
            "ربات باید ادمین گروه باشد و دسترسی «محدود کردن اعضا» را داشته باشد."
        )
        return False
    return True


async def require_subscription(update: Update) -> bool:
    chat = update.effective_chat
    if is_subscription_active(chat.id) or is_bot_admin(update.effective_user.id):
        return True
    await update.message.reply_text(
        "⚠️ اشتراک این گروه منقضی شده است.\n"
        "برای تمدید با ادمین ربات تماس بگیرید."
    )
    return False


async def get_target_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        return update.message.reply_to_message.from_user.id
    if context.args:
        try:
            return int(context.args[0])
        except ValueError:
            pass
    await update.message.reply_text("روی پیام کاربر ریپلای کن یا آیدی عددی وارد کن.")
    return None


async def target_is_protected(chat, target_id: int) -> bool:
    try:
        m = await chat.get_member(target_id)
        return m.status in ("administrator", "creator")
    except Exception:
        return False


# ============== دستورات عمومی ==============
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "👋 سلام!\n\n"
            "من ربات مدیریت گروه هستم.\n"
            f"🎁 {TRIAL_DAYS} روز استفاده آزمایشی رایگان!\n\n"
            "برای فعال‌سازی: من را به گروه اضافه کن، ادمین کن، سپس `/activate` را بزن.\n"
            "راهنما: `/help`"
        )
    else:
        await update.message.reply_text("برای دیدن دستورها `/help` را بزن.")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📌 دستورات مدیریت گروه:\n\n"
        "/activate — فعال‌سازی ربات در این گروه (دوره آزمایشی)\n"
        "/status — وضعیت اشتراک گروه\n\n"
        "🔨 مدیریت اعضا:\n"
        "/ban — بن (ریپلای یا آیدی)\n"
        "/unban — آنبن\n"
        "/kick — اخراج\n"
        "/mute [دقیقه] — سکوت (ریپلای)\n"
        "/unmute — لغو سکوت\n\n"
        "📌 مدیریت پیام:\n"
        "/pin /unpin /del\n"
        "/id — نمایش آیدی‌ها\n\n"
        "🔒 قفل‌ها:\n"
        "/lock links | forward | media\n"
        "/unlock links | forward | media\n\n"
        "👋 خوشامد:\n"
        "/setwelcome متن — (از {name} برای نام کاربر استفاده کن)\n\n"
        "⚠️ دستورات رزرو در گروه غیرفعال است؛ فقط در چت خصوصی کار می‌کند."
    )


async def activate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        await update.message.reply_text("این دستور فقط در گروه‌ها.")
        return
    if not await require_group_admin(update):
        return
    if get_subscription(chat.id):
        active = is_subscription_active(chat.id)
        await update.message.reply_text(
            f"این گروه قبلاً فعال شده.\nوضعیت: {'✅ فعال' if active else '❌ منقضی'}"
        )
        return
    create_trial(chat.id, update.effective_user.id)
    await update.message.reply_text(
        f"✅ ربات با موفقیت فعال شد!\n🎁 دوره آزمایشی {TRIAL_DAYS} روزه شروع شد."
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type not in ("group", "supergroup"):
        return
    row = get_subscription(update.effective_chat.id)
    if not row:
        await update.message.reply_text("این گروه فعال نشده. `/activate` را بزن.")
        return
    active = is_subscription_active(update.effective_chat.id)
    await update.message.reply_text(
        f"وضعیت: {'✅ فعال' if active else '❌ منقضی'}\n"
        f"انقضا: `{row['expires_at']}`",
        parse_mode=ParseMode.MARKDOWN,
    )


# ============== مدیریت اعضا ==============
async def ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_bot_restrict(update, context): return
    if not await require_subscription(update): return
    uid = await get_target_id(update, context)
    if not uid: return
    if uid == update.effective_user.id:
        await update.message.reply_text("نمی‌توانی خودت را بن کنی.")
        return
    if await target_is_protected(update.effective_chat, uid):
        await update.message.reply_text("نمی‌توان ادمین‌ها را بن کرد.")
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, uid)
        await update.message.reply_text(f"کاربر `{uid}` بن شد.", parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا در بن کردن.")


async def unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    uid = await get_target_id(update, context)
    if not uid: return
    try:
        await context.bot.unban_chat_member(update.effective_chat.id, uid)
        await update.message.reply_text(f"کاربر `{uid}` آنبن شد.", parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def kick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_bot_restrict(update, context): return
    if not await require_subscription(update): return
    uid = await get_target_id(update, context)
    if not uid: return
    if uid == update.effective_user.id:
        await update.message.reply_text("نمی‌توانی خودت را اخراج کنی.")
        return
    if await target_is_protected(update.effective_chat, uid):
        await update.message.reply_text("نمی‌توان ادمین‌ها را اخراج کرد.")
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, uid)
        await context.bot.unban_chat_member(update.effective_chat.id, uid)
        await update.message.reply_text("کاربر اخراج شد.")
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_bot_restrict(update, context): return
    if not await require_subscription(update): return

    uid = None
    minutes = 60
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        uid = update.message.reply_to_message.from_user.id
        if context.args:
            try: minutes = int(context.args[0])
            except ValueError: pass
    elif context.args:
        try:
            uid = int(context.args[0])
            if len(context.args) >= 2:
                minutes = int(context.args[1])
        except ValueError:
            await update.message.reply_text("فرمت: `/mute 123456 10`", parse_mode=ParseMode.MARKDOWN)
            return
    else:
        await update.message.reply_text("ریپلای کن یا آیدی و مدت را وارد کن.")
        return

    if minutes <= 0:
        await update.message.reply_text("مدت باید بیشتر از صفر باشد.")
        return
    if await target_is_protected(update.effective_chat, uid):
        await update.message.reply_text("نمی‌توان ادمین‌ها را سکوت کرد.")
        return

    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, uid,
            ChatPermissions(can_send_messages=False),
            until_date=until,
        )
        await update.message.reply_text(f"کاربر برای {minutes} دقیقه سکوت شد.")
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_bot_restrict(update, context): return
    if not await require_subscription(update): return
    uid = await get_target_id(update, context)
    if not uid: return
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, uid,
            ChatPermissions.all(),
        )
        await update.message.reply_text("سکوت کاربر لغو شد.")
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


# ============== مدیریت پیام ==============
async def pin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    if not update.message.reply_to_message:
        await update.message.reply_text("روی پیام ریپلای کن.")
        return
    try:
        await context.bot.pin_chat_message(
            update.effective_chat.id,
            update.message.reply_to_message.message_id,
            disable_notification=True,
        )
        await update.message.reply_text("پیام پین شد.")
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def unpin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    if not update.message.reply_to_message:
        await update.message.reply_text("روی پیام ریپلای کن.")
        return
    try:
        await context.bot.unpin_chat_message(
            update.effective_chat.id,
            update.message.reply_to_message.message_id,
        )
        await update.message.reply_text("پیام آنپین شد.")
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def delete_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    if not update.message.reply_to_message:
        await update.message.reply_text("روی پیام ریپلای کن.")
        return
    try:
        await context.bot.delete_message(
            update.effective_chat.id,
            update.message.reply_to_message.message_id,
        )
        await update.message.delete()
    except Exception as e:
        logger.exception(e)
        await update.message.reply_text("خطا.")


async def chat_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"آیدی چت: `{update.effective_chat.id}`\nآیدی تو: `{update.effective_user.id}`",
        parse_mode=ParseMode.MARKDOWN,
    )


# ============== قفل‌ها ==============
async def lock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    if not context.args:
        await update.message.reply_text("مثال: `/lock links`", parse_mode=ParseMode.MARKDOWN)
        return
    what = context.args[0].lower()
    if what not in ("links", "forward", "media"):
        await update.message.reply_text("گزینه‌های مجاز: links | forward | media")
        return
    cid = update.effective_chat.id
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO settings (chat_id) VALUES (?)", (cid,))
        conn.execute(f"UPDATE settings SET lock_{what} = 1 WHERE chat_id = ?", (cid,))
    await update.message.reply_text(f"✅ {what} قفل شد.")


async def unlock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    if not context.args: return
    what = context.args[0].lower()
    if what not in ("links", "forward", "media"): return
    cid = update.effective_chat.id
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO settings (chat_id) VALUES (?)", (cid,))
        conn.execute(f"UPDATE settings SET lock_{what} = 0 WHERE chat_id = ?", (cid,))
    await update.message.reply_text(f"✅ {what} باز شد.")


# ============== خوشامد ==============
async def set_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_group_admin(update): return
    if not await require_subscription(update): return
    text = update.message.text or ""
    parts = text.split(None, 1)
    if len(parts) < 2:
        await update.message.reply_text("مثال: `/setwelcome خوش آمدی {name} 👋`")
        return
    welcome = parts[1]
    cid = update.effective_chat.id
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO settings (chat_id) VALUES (?)", (cid,))
        conn.execute("UPDATE settings SET welcome_text = ? WHERE chat_id = ?", (welcome, cid))
    await update.message.reply_text("✅ پیام خوشامد تنظیم شد.")


# ============== دستور ادمین ربات ==============
async def extend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_bot_admin(update.effective_user.id):
        await update.message.reply_text("فقط ادمین ربات.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("مثال: `/extend -100123456789 30`")
        return
    try:
        cid = int(context.args[0])
        days = int(context.args[1])
    except ValueError:
        await update.message.reply_text("فرمت درست نیست.")
        return
    extend_subscription(cid, days)
    await update.message.reply_text(f"✅ اشتراک `{cid}` برای {days} روز تمدید شد.", parse_mode=ParseMode.MARKDOWN)


# ============== پیام‌های گروه: خوشامد + قفل‌ها ==============
async def on_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    msg = update.message
    if not msg or chat.type not in ("group", "supergroup"):
        return

    # خوشامد اعضای جدید
    if msg.new_chat_members:
        with db() as conn:
            row = conn.execute(
                "SELECT welcome_text FROM settings WHERE chat_id = ?", (chat.id,)
            ).fetchone()
        if row and row["welcome_text"]:
            for member in msg.new_chat_members:
                if member.id == context.bot.id:
                    continue
                text = row["welcome_text"].replace("{name}", member.first_name or "")
                try:
                    await msg.reply_text(text)
                except Exception:
                    pass
        return

    # قفل‌ها (فقط اگر اشتراک فعال باشد)
    if not is_subscription_active(chat.id):
        return
    with db() as conn:
        row = conn.execute(
            "SELECT lock_links, lock_forward, lock_media FROM settings WHERE chat_id = ?",
            (chat.id,),
        ).fetchone()
    if not row:
        return

    should_delete = False
    if row["lock_links"] and msg.entities:
        if any(e.type in ("url", "text_link") for e in msg.entities):
            should_delete = True
    if row["lock_forward"] and msg.forward_date:
        should_delete = True
    if row["lock_media"] and (
        msg.photo or msg.video or msg.document or msg.audio or msg.voice or msg.sticker
    ):
        should_delete = True

    if should_delete:
        try:
            await msg.delete()
        except Exception:
            pass


# ============== بلاک کردن دستورات رزرو در گروه ==============
async def block_reservation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "⚠️ دستورات رزرو در گروه غیرفعال است.\n"
        "لطفاً در چت خصوصی با ربات از آن‌ها استفاده کن."
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("خطا:", exc_info=context.error)


# ============== main ==============
def main():
    init_db()
    app = ApplicationBuilder().token(TOKEN).build()

    # دستورات عمومی و مدیریت
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("activate", activate))
    app.add_handler(CommandHandler("status", status))

    app.add_handler(CommandHandler("ban", ban))
    app.add_handler(CommandHandler("unban", unban))
    app.add_handler(CommandHandler("kick", kick))
    app.add_handler(CommandHandler("mute", mute))
    app.add_handler(CommandHandler("unmute", unmute))

    app.add_handler(CommandHandler("pin", pin))
    app.add_handler(CommandHandler("unpin", unpin))
    app.add_handler(CommandHandler("del", delete_message))
    app.add_handler(CommandHandler("id", chat_id))

    app.add_handler(CommandHandler("lock", lock))
    app.add_handler(CommandHandler("unlock", unlock))
    app.add_handler(CommandHandler("setwelcome", set_welcome))

    # ادمین ربات
    app.add_handler(CommandHandler("extend", extend))

    # بلاک کردن دستورات رزرو در گروه‌ها
    app.add_handler(MessageHandler(
        filters.COMMAND & filters.Regex(
            r"^/(book|reserve|nobat|رزرو|رزرو_نوبت|نوبت)(@\w+)?$"
        ),
        block_reservation,
    ))

    # هندلر پیام‌های گروه (خوشامد + قفل‌ها)
    app.add_handler(MessageHandler(
        filters.ChatType.GROUPS & ~filters.COMMAND,
        on_group_message,
    ))

    app.add_error_handler(error_handler)
    app.run_polling()


if __name__ == "__main__":
    main()