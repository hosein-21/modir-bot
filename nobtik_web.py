import html
import os
from datetime import datetime, timedelta

from aiohttp import web
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import TelegramError

WEEKDAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
MONTHS_FA = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]


def greg_to_jalali(gy: int, gm: int, gd: int):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400)
        - 80 + gd + g_d_m[gm - 1]
    )
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def fa_date_label(dt: datetime) -> str:
    jy, jm, jd = greg_to_jalali(dt.year, dt.month, dt.day)
    return f"{WEEKDAYS_FA[dt.weekday()]} {jd} {MONTHS_FA[jm - 1]}"


def overlap(s1, e1, s2, e2):
    return s1 < e2 and s2 < e1


def page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)}</title>
<style>
  body {{ margin:0; font-family: Tahoma, sans-serif; background:#0f1115; color:#fff; }}
  .wrap {{ max-width:480px; margin:24px auto; padding:20px; background:#171a21;
          border:1px solid #3a2f14; border-radius:18px; }}
  h1 {{ font-size:20px; color:#e6c15a; text-align:center; margin:0 0 4px; }}
  h2 {{ font-size:16px; text-align:center; color:#aaa; margin:0 0 18px; }}
  label {{ display:block; font-size:13px; margin:12px 0 6px; color:#ccc; }}
  select, input {{ width:100%; padding:12px; border-radius:12px; border:1px solid #333;
                  background:#0f1115; color:#fff; font-size:14px; box-sizing:border-box; }}
  button {{ width:100%; margin-top:18px; padding:14px; border:0; border-radius:12px;
           background:#e6c15a; color:#000; font-weight:bold; font-size:15px; }}
  .days {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px; }}
  .days a {{ flex:1; min-width:95px; text-align:center; padding:10px 6px; border-radius:10px;
            background:#222; color:#ddd; text-decoration:none; font-size:12px; }}
  .days a.active {{ background:#e6c15a; color:#000; font-weight:bold; }}
  .msg {{ text-align:center; line-height:1.9; }}
  .err {{ color:#ff7b7b; }}
</style>
</head>
<body>
<div class="wrap">{body}</div>
</body>
</html>"""


async def get_booked_intervals(pool, biz_chat_id: int, day_start: datetime, day_end: datetime):
    rows = await pool.fetch(
        """
        SELECT a.start_at, s.duration_min
        FROM nobtik_appointments a
        JOIN nobtik_services s ON s.id = a.service_id
        WHERE a.chat_id=$1 AND a.status IN ('pending','confirmed')
          AND a.start_at >= $2 AND a.start_at < $3
        """,
        biz_chat_id, day_start, day_end,
    )
    out = []
    for r in rows:
        st = r["start_at"].astimezone(day_start.tzinfo)
        out.append((st, st + timedelta(minutes=r["duration_min"])))
    return out


def make_web_app():
    webapp = web.Application()

    async def health(request):
        return web.Response(text="Nobtik Web App is running ✅")

    async def booking_page(request):
        slug = request.match_info["slug"].lower()
        pool = request.app["pool"]
        tz = request.app["tz"]

        row = await pool.fetchrow("SELECT chat_id FROM nobtik_settings WHERE slug=$1", slug)
        if not row:
            return web.Response(
                text=page("لینک نامعتبر", '<div class="msg err">لینک رزرو معتبر نیست.</div>'),
                content_type="text/html", status=404
            )
        biz_chat_id = row["chat_id"]

        services = await pool.fetch(
            "SELECT id, name, duration_min, price FROM nobtik_services "
            "WHERE chat_id=$1 AND is_active=TRUE ORDER BY id",
            biz_chat_id,
        )
        if not services:
            return web.Response(
                text=page("بدون خدمت", '<div class="msg err">هنوز خدمتی ثبت نشده است.</div>'),
                content_type="text/html"
            )

        # انتخاب روز (۷ روز آینده)
        date_param = request.query.get("d")
        try:
            base_date = datetime.strptime(date_param, "%Y-%m-%d").date()
        except Exception:
            base_date = (datetime.now(tz) + timedelta(days=1)).date()

        day_start = datetime(base_date.year, base_date.month, base_date.day, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        intervals = await get_booked_intervals(pool, biz_chat_id, day_start, day_end)
        now = datetime.now(tz)

        days_html = []
        for i in range(7):
            d = (datetime.now(tz) + timedelta(days=i)).date()
            dt_label = datetime(d.year, d.month, d.day, tzinfo=tz)
            cls = "active" if d == base_date else ""
            label = f"امروز<br>{fa_date_label(dt_label)}" if i == 0 else (
                f"فردا<br>{fa_date_label(dt_label)}" if i == 1 else fa_date_label(dt_label)
            )
            days_html.append(f'<a class="{cls}" href="/b/{slug}?d={d.isoformat()}">{label}</a>')

        # اسلات‌های خالی
        slots = []
        cur = day_start.replace(hour=9, minute=0)
        limit = day_start.replace(hour=18, minute=0)
        min_duration = min(s["duration_min"] for s in services)
        while cur + timedelta(minutes=min_duration) <= limit:
            if cur >= now and not any(
                overlap(cur, cur + timedelta(minutes=min_duration), s, e) for s, e in intervals
            ):
                slots.append(cur.strftime("%Y-%m-%d %H:%M"))
            cur += timedelta(minutes=30)

        if not slots:
            return web.Response(
                text=page(
                    "رزرو نوبت",
                    f'<h1>نوبتیک</h1><h2>{fa_date_label(day_start)}</h2>'
                    f'<div class="days">{"".join(days_html)}</div>'
                    '<div class="msg err">برای این روز ساعت خالی وجود ندارد. روز دیگری انتخاب کنید.</div>'
                ),
                content_type="text/html"
            )

        svc_opts = "".join(
            f'<option value="{s["id"]}">{html.escape(s["name"])} '
            f'({s["duration_min"]} دقیقه' + (f' - {s["price"]:,} تومان)' if s["price"] else ')') +
            '</option>'
            for s in services
        )
        slot_opts = "".join(f'<option value="{x}">{x[11:]}</option>' for x in slots)

        body = f"""
        <h1>نوبتیک</h1>
        <h2>رزرو آنلاین نوبت</h2>
        <div class="days">{''.join(days_html)}</div>
        <form method="POST" action="/b/{slug}/book">
          <label>خدمت</label>
          <select name="service_id" required>{svc_opts}</select>
          <label>ساعت ({fa_date_label(day_start)})</label>
          <select name="start_at" required>{slot_opts}</select>
          <label>نام و نام خانوادگی</label>
          <input name="name" required placeholder="مثلاً سارا احمدی">
          <label>شماره موبایل</label>
          <input name="phone" required pattern="09[0-9]{{9}}" placeholder="09123456789">
          <button type="submit">ثبت نوبت</button>
        </form>
        """
        return web.Response(text=page("رزرو نوبت", body), content_type="text/html")

    async def book_submit(request):
        slug = request.match_info["slug"].lower()
        pool = request.app["pool"]
        bot = request.app["bot"]
        tz = request.app["tz"]

        row = await pool.fetchrow("SELECT chat_id FROM nobtik_settings WHERE slug=$1", slug)
        if not row:
            return web.Response(text="لینک معتبر نیست.", status=404)
        biz_chat_id = row["chat_id"]

        data = await request.post()
        try:
            service_id = int(data["service_id"])
            name = str(data["name"]).strip()[:80]
            phone = str(data["phone"]).strip()
            start_str = str(data["start_at"]).strip()
            start_dt = datetime.strptime(start_str, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        except Exception:
            return web.Response(
                text=page("خطا", '<div class="msg err">اطلاعات فرم نامعتبر است.</div>'),
                content_type="text/html", status=400
            )

        if not name or not phone.startswith("09") or len(phone) != 11 or not phone.isdigit():
            return web.Response(
                text=page("خطا", '<div class="msg err">نام یا شماره موبایل نامعتبر است.</div>'),
                content_type="text/html", status=400
            )

        svc = await pool.fetchrow(
            "SELECT id, name, duration_min, price FROM nobtik_services "
            "WHERE id=$1 AND chat_id=$2 AND is_active=TRUE",
            service_id, biz_chat_id,
        )
        if not svc:
            return web.Response(
                text=page("خطا", '<div class="msg err">خدمت انتخاب‌شده معتبر نیست.</div>'),
                content_type="text/html", status=400
            )

        if start_dt < datetime.now(tz):
            return web.Response(
                text=page("خطا", '<div class="msg err">این زمان گذشته است.</div>'),
                content_type="text/html", status=400
            )

        day_start = start_dt.replace(hour=0, minute=0)
        intervals = await get_booked_intervals(pool, biz_chat_id, day_start, day_start + timedelta(days=1))
        end_dt = start_dt + timedelta(minutes=svc["duration_min"])
        if any(overlap(start_dt, end_dt, s, e) for s, e in intervals):
            return web.Response(
                text=page("خطا", '<div class="msg err">این زمان قبلاً رزرو شده است. زمان دیگری انتخاب کنید.</div>'),
                content_type="text/html", status=409
            )

        appt_id = await pool.fetchval(
            """
            INSERT INTO nobtik_appointments
                (chat_id, service_id, customer_name, customer_phone, customer_tg_id, start_at)
            VALUES ($1, $2, $3, $4, NULL, $5) RETURNING id
            """,
            biz_chat_id, service_id, name, phone, start_dt,
        )

        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ تایید", callback_data=f"nb:confirm:{appt_id}"),
            InlineKeyboardButton("❌ لغو", callback_data=f"nb:cancel:{appt_id}"),
        ]])
        text = (
            "🔔 <b>نوبت جدید از وب‌اپ نوبتیک</b>\n\n"
            f"👤 مشتری: {html.escape(name)}\n"
            f"📞 موبایل: <code>{html.escape(phone)}</code>\n"
            f"💅 خدمت: {html.escape(svc['name'])} ({svc['duration_min']} دقیقه)\n"
            f"🕒 زمان: {fa_date_label(start_dt)} ساعت {start_dt:%H:%M}\n"
            f"🆔 کد نوبت: #{appt_id}"
        )
        try:
            await bot.send_message(biz_chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramError:
            pass

        return web.Response(
            text=page(
                "ثبت شد",
                '<div class="msg">'
                '✅ نوبت شما ثبت شد و در انتظار تایید است.<br>'
                f'🆔 کد پیگیری: <b>#{appt_id}</b><br>'
                'می‌توانید این صفحه را ببندید.'
                '</div>'
            ),
            content_type="text/html",
        )

    webapp.router.add_get("/", health)
    webapp.router.add_get("/health", health)
    webapp.router.add_get("/b/{slug}", booking_page)
    webapp.router.add_post("/b/{slug}/book", book_submit)
    return webapp


async def start_nobtik_web(app, tz):
    port = int(os.environ.get("PORT", os.environ.get("NOBTIK_PORT", "8080")))
    webapp = make_web_app()
    webapp["pool"] = app.bot_data["pool"]
    webapp["bot"] = app.bot
    webapp["tz"] = tz

    runner = web.AppRunner(webapp)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    app.bot_data["web_runner"] = runner