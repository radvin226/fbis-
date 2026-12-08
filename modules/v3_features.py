# -*- coding: utf-8 -*-
"""قابلیت‌های نسخهٔ جدید FBI:

- زمان‌بندی باز و بسته شدن خودکار گروه (به وقت ایران)
- قفل رسانهٔ زمان‌دار (حذف عکس/ویدیو/فایل و ... برای مدت مشخص)
- قفل لیمیت: سقف تعداد پیام هر کاربر در هر روز
- قفل پیام فارسی
- بن بدون اعلان با دستور «بن+»
- والپیپر و فال تصویری
- گزارش خصوصی اقدامات مدیریتی برای مالک گروه
- معرفی امکانات جدید بعد از فعال‌سازی ربات

تمام تنظیمات این بخش در g["v3"] ذخیره می‌شوند تا با ساختار دیتابیس فعلی سازگار بمانند.
"""

import asyncio
import logging
import os
import random
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone

from core import ranks, utils
from core.db import db

log = logging.getLogger("fbi.v3")

TEHRAN = timezone(timedelta(hours=3, minutes=30))
PICSUM_URL = "https://picsum.photos/1080/1920"
MAX_TIMED_SECONDS = 7 * 24 * 3600

MEDIA_WORDS = {
    "عکس": "photo", "تصویر": "photo",
    "ویدیو": "video", "فیلم": "video",
    "گیف": "gif",
    "ویس": "voice",
    "موزیک": "music", "آهنگ": "music", "اهنگ": "music",
    "فایل": "file",
    "استیکر": "sticker",
}
MEDIA_TITLES = {
    "photo": "عکس", "video": "ویدیو", "gif": "گیف", "voice": "ویس",
    "music": "موزیک", "file": "فایل", "sticker": "استیکر",
}
UNIT_SECONDS = {"ثانیه": 1, "دقیقه": 60, "ساعت": 3600, "روز": 86400}
PERSIAN_LETTERS = re.compile(r"[\u0622-\u06CC]")

FORTUNES = [
    "امروز روز خوبی برای شروع کارهای تازه است.",
    "آنچه می‌خواهی نزدیک‌تر از که فکرش را می‌کنی.",
    "کمی صبر، و خبری خوش در راه است.",
    "دوستی قدیمی به زودی سراغت را می‌گیرد.",
    "تصمیمی که امروز می‌گیری، فردا را روشن می‌کند.",
    "شانس با تو یار است؛ فقط جرئت قدم برداشتن لازم است.",
    "آرامش را در ساده‌ترین چیزها پیدا می‌کنی.",
]

FEATURES_TEXT = (
    "🌟 قابلیت‌های جدید FBI 🌟\n\n"
    "🕒 زمان‌بندی باز و بسته شدن گروه\n"
    "`زمان بسته 23:00` ← گروه هر شب در این ساعت بسته شود\n"
    "`زمان باز 08:00` ← گروه هر روز در این ساعت باز شود\n"
    "`حذف زمان‌بندی` ← لغو زمان‌بندی\n\n"
    "🎞 قفل رسانه و حذف زمان‌دار عکس، ویدیو و فایل\n"
    "`حذف زمان‌دار عکس 10 دقیقه` ← حذف عکس‌ها به مدت ۱۰ دقیقه\n"
    "`حذف زمان‌دار عکس خاموش` ← لغو\n\n"
    "🛡 قفل لیمیت (سقف پیام روزانهٔ هر کاربر)\n"
    "`لیمیت 20` ← هر کاربر در روز حداکثر ۲۰ پیام\n"
    "`لیمیت خاموش`\n\n"
    "🔒 قفل پیام فارسی\n"
    "`قفل پیام فارسی روشن` / `قفل پیام فارسی خاموش`\n\n"
    "🔇 بن بدون اعلان\n"
    "`بن+` ← با ریپلای روی پیام کاربر\n\n"
    "🖼 والپیپر و فال تصویری\n"
    "`والپیپر` / `فال تصویری`\n\n"
    "🔔 گزارش خصوصی اقدامات مدیریتی برای مالک\n"
    "`گزارش خصوصی روشن` / `گزارش خصوصی خاموش`\n\n"
    "این امکانات بعد از هر فعال‌سازی ربات نمایش داده می‌شوند. "
    "برای دیدن دوباره: `امکانات جدید`"
)


# ------------------------------------------------------------ کمک‌ها
def _cfg(g):
    return g.setdefault("v3", {})


def _tehran_now():
    return datetime.now(timezone.utc).astimezone(TEHRAN)


def _tehran_day_key():
    return _tehran_now().strftime("%Y-%m-%d")


def _parse_hhmm(value):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", utils.en_digits(value or "").strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if hh > 23 or mm > 59:
        return None
    return f"{hh:02d}:{mm:02d}"


def _parse_duration(value):
    """«10» → ۱۰ دقیقه؛ «2 ساعت» → ۷۲۰۰ ثانیه. خروجی ثانیه یا None."""
    value = utils.en_digits(value or "").strip()
    m = re.fullmatch(r"(\d+)\s*(ثانیه|دقیقه|ساعت|روز)?", value)
    if not m:
        return None
    amount = int(m.group(1))
    unit = m.group(2) or "دقیقه"
    seconds = amount * UNIT_SECONDS[unit]
    if seconds <= 0 or seconds > MAX_TIMED_SECONDS:
        return None
    return seconds


def _media_kind(update):
    for kind in ("photo", "video", "gif", "voice", "music", "file", "sticker"):
        if getattr(update, kind, False):
            return kind
    return None


def _has_persian(text):
    return bool(PERSIAN_LETTERS.search(text or ""))


async def _report_owner(ctx, text):
    """اگر گزارش خصوصی روشن باشد، متن را برای مالک گروه می‌فرستد."""
    g = ctx.g
    if not _cfg(g).get("private_report"):
        return
    owner = g.get("owner")
    if not owner or str(owner) == str(ctx.author):
        return
    try:
        await ctx.api.send(str(owner), f"📋 گزارش مدیریتی گروه\n{text}")
    except Exception as exc:
        log.debug("owner report failed: %r", exc)


async def report_owner_action(ctx, text):
    """برای فراخوانی از سایر ماژول‌ها (مثلاً بن و قفل)."""
    try:
        await _report_owner(ctx, text)
    except Exception:
        pass


THEMES = {
    "دخترونه": {"prefix": "🎀"},
    "پسرونه": {"prefix": "🧢"},
    "شبانه": {"prefix": "🌙"},
    "طبیعت": {"prefix": "🌿"},
}


def apply_theme(g, body):
    """اگر تمی برای گروه انتخاب شده باشد، پیشوند تم را به پاسخ اضافه می‌کند."""
    name = (g.get("v3") or {}).get("theme")
    theme = THEMES.get(name)
    if not theme or not body:
        return body
    prefix = theme["prefix"]
    if body.startswith(prefix):
        return body
    return f"{prefix} {body}"


# ------------------------------------------------------------ اعلام امکانات
async def announce(ctx):
    await ctx.reply(FEATURES_TEXT)


# ------------------------------------------------------------ بررسی پیام‌ها
async def moderate(ctx) -> bool:
    """قفل‌های این بخش را روی پیام‌های کاربران عادی اعمال می‌کند."""
    if ctx.rank >= ranks.ADMIN:
        return False
    g = ctx.g
    cfg = _cfg(g)
    if not (cfg.get("timed_media") or cfg.get("persian_lock") or cfg.get("limit")):
        return False

    # ۱) قفل رسانهٔ زمان‌دار
    timed = cfg.get("timed_media") or {}
    if timed:
        now = time.time()
        for kind, until in list(timed.items()):
            if float(until) <= now:
                timed.pop(kind, None)
        if timed:
            kind = _media_kind(ctx.update)
            if kind and kind in timed:
                await ctx.api.delete(ctx.guid, [ctx.message_id])
                db.bump(ctx.guid, ctx.author, "deleted")
                return True
        if not timed:
            cfg.pop("timed_media", None)
            db.save("groups")

    # ۲) قفل پیام فارسی
    if cfg.get("persian_lock") and _has_persian(ctx.raw_text or ""):
        await ctx.api.delete(ctx.guid, [ctx.message_id])
        db.bump(ctx.guid, ctx.author, "deleted")
        return True

    # ۳) لیمیت روزانهٔ پیام
    limit = int(cfg.get("limit") or 0)
    if limit > 0 and ctx.author:
        day = _tehran_day_key()
        counts = cfg.setdefault("limit_counts", {})
        entry = counts.get(str(ctx.author))
        if not entry or entry[0] != day:
            entry = [day, 0]
        entry[1] += 1
        counts[str(ctx.author)] = entry
        if len(counts) > 5000:  # جلوگیری از رشد بی‌پایان حافظه
            for uid in [u for u, e in counts.items() if e[0] != day]:
                counts.pop(uid, None)
        if entry[1] > limit:
            await ctx.api.delete(ctx.guid, [ctx.message_id])
            db.bump(ctx.guid, ctx.author, "deleted")
            db.save("groups")
            return True
        db.save("groups")
    return False


# ------------------------------------------------------------ دستورات
async def handle(ctx) -> bool:
    text = ctx.text
    g = ctx.g
    cfg = _cfg(g)

    # ---------------- ویس از پیام ریپلای‌شده
    if text == "ویس" and ctx.reply_id:
        from modules import beauty, games
        body, _ = await beauty._replied(ctx)
        if body:
            return await games._voice(ctx, body)
        # پیام ریپلای‌شده متنی نیست: اگر ویس باشد، با Whisper متنش را می‌گیریم.
        path = await ctx.api.download_message_file(ctx.guid, ctx.reply_id, _temp_dir(), default_ext="ogg")
        if not path:
            await ctx.err("روی یک ویس یا پیام متنی ریپلای کنید و بنویسید: ویس")
            return True
        try:
            transcript = await transcribe_voice(path)
        except RuntimeError as exc:
            await ctx.err(f"تبدیل ویس به متن انجام نشد: {exc}")
            return True
        except Exception as exc:
            log.warning("voice transcription failed: %r", exc)
            await ctx.err("تبدیل ویس به متن انجام نشد؛ کمی بعد دوباره امتحان کنید.")
            return True
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        if not transcript:
            await ctx.reply("🎙 در این ویس صدایی تشخیص داده نشد.")
        else:
            await ctx.reply(f"🎙 متن ویس:\n{transcript}")
        return True

    # ---------------- تم گروه
    if text in ("لیست تم", "لیست تم‌ها"):
        await ctx.reply("🎨 تم‌های موجود:\n" + "\n".join(f"• {name}" for name in THEMES))
        return True

    m = re.fullmatch(r"تم (.+)", text)
    if m:
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و بالاتر است.")
            return True
        name = m.group(1).strip()
        if name in ("خاموش", "بدون تم"):
            cfg.pop("theme", None)
            db.save("groups")
            await ctx.ok("تم گروه خاموش شد.")
            return True
        if name not in THEMES:
            await ctx.err("این تم وجود ندارد. تم‌ها: " + "، ".join(THEMES))
            return True
        cfg["theme"] = name
        db.save("groups")
        await ctx.ok(f"تم «{name}» فعال شد. 🎨")
        return True

    if text in ("امکانات جدید", "امکانات", "قابلیت‌های جدید"):
        if ctx.rank < ranks.ADMIN:
            await ctx.err("این دستور فقط برای ادمین‌ها است.")
            return True
        await announce(ctx)
        return True

    # ---------------- زمان‌بندی باز/بسته
    m = re.fullmatch(r"زمان (بسته|باز) (.+)", text)
    if m:
        if ctx.rank < ranks.OWNER:
            await ctx.err("فقط مالک گروه می‌تواند زمان‌بندی را تنظیم کند.")
            return True
        hhmm = _parse_hhmm(m.group(2))
        if not hhmm:
            await ctx.err("ساعت نامعتبر است. نمونه: `زمان بسته 23:00`")
            return True
        sched = cfg.setdefault("sched", {})
        sched["close" if m.group(1) == "بسته" else "open"] = hhmm
        db.save("groups")
        await ctx.ok(f"زمان {m.group(1)} شدن گروه روی ساعت {utils.fa_digits(hhmm)} تنظیم شد. 🕒")
        return True

    if text in ("حذف زمان‌بندی", "حذف زمان بندی"):
        if ctx.rank < ranks.OWNER:
            await ctx.err("فقط مالک گروه می‌تواند این کار را انجام دهد.")
            return True
        cfg.pop("sched", None)
        db.save("groups")
        await ctx.ok("زمان‌بندی باز و بسته شدن گروه حذف شد.")
        return True

    if text in ("لیست زمان‌بندی", "لیست زمان بندی"):
        sched = cfg.get("sched") or {}
        if not sched:
            await ctx.reply("🕒 زمان‌بندی فعالی وجود ندارد.")
            return True
        lines = ["🕒 زمان‌بندی گروه:"]
        if "close" in sched:
            lines.append(f"• بسته شدن: {utils.fa_digits(sched['close'])}")
        if "open" in sched:
            lines.append(f"• باز شدن: {utils.fa_digits(sched['open'])}")
        await ctx.reply("\n".join(lines))
        return True

    # ---------------- حذف زمان‌دار رسانه
    m = re.fullmatch(r"حذف زمان‌?دار (\S+)(?:\s+(.+))?", text)
    if m:
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و بالاتر است.")
            return True
        kind = MEDIA_WORDS.get(m.group(1))
        if not kind:
            await ctx.err("نوع رسانه نامعتبر است. مثل: عکس، ویدیو، فایل، گیف، ویس، موزیک، استیکر")
            return True
        arg = (m.group(2) or "").strip()
        timed = cfg.setdefault("timed_media", {})
        if arg in ("خاموش", "لغو"):
            timed.pop(kind, None)
            if not timed:
                cfg.pop("timed_media", None)
            db.save("groups")
            await ctx.ok(f"حذف زمان‌دار {MEDIA_TITLES[kind]} خاموش شد.")
            return True
        seconds = _parse_duration(arg) if arg else 600
        if seconds is None:
            await ctx.err("مدت نامعتبر است. نمونه: `حذف زمان‌دار عکس 10 دقیقه` (حداکثر ۷ روز)")
            return True
        timed[kind] = time.time() + seconds
        db.save("groups")
        await ctx.ok(f"ارسال {MEDIA_TITLES[kind]} به مدت {utils.human_duration(seconds)} ممنوع شد. 🎞")
        return True

    # ---------------- لیمیت
    m = re.fullmatch(r"لیمیت (.+)", text)
    if m:
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و بالاتر است.")
            return True
        arg = m.group(1).strip()
        if arg in ("خاموش", "لغو"):
            cfg.pop("limit", None)
            cfg.pop("limit_counts", None)
            db.save("groups")
            await ctx.ok("قفل لیمیت خاموش شد.")
            return True
        if not re.fullmatch(r"\d+", utils.en_digits(arg)):
            await ctx.err("نمونه: `لیمیت 20` یا `لیمیت خاموش`")
            return True
        value = int(utils.en_digits(arg))
        if value < 1 or value > 10000:
            await ctx.err("سقف باید بین ۱ تا ۱۰۰۰۰ باشد.")
            return True
        cfg["limit"] = value
        db.save("groups")
        await ctx.ok(f"لیمیت روشن شد: هر کاربر در روز حداکثر {utils.fa_digits(value)} پیام می‌تواند بفرستد.")
        return True

    # ---------------- قفل پیام فارسی
    if text in ("قفل پیام فارسی روشن", "قفل پیام فارسی خاموش"):
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و بالاتر است.")
            return True
        on = text.endswith("روشن")
        if on:
            cfg["persian_lock"] = True
        else:
            cfg.pop("persian_lock", None)
        db.save("groups")
        await ctx.ok("قفل پیام فارسی " + ("روشن شد. 🔒" if on else "خاموش شد."))
        return True

    # ---------------- بن بدون اعلان
    if text in ("بن+", "بن +"):
        if ctx.rank < ranks.ADMIN:
            await ctx.err("این دستور فقط برای ادمین‌ها است.")
            return True
        target = await ctx.target()
        if not target:
            await ctx.err("روی پیام کاربر ریپلای کنید یا آیدی او را بفرستید.")
            return True
        reason = await ctx.protection_reason(target)
        if reason:
            await ctx.reply(reason)
            return True
        await ctx.api.ban(ctx.guid, target)
        if target in g.get("kill", []):
            g["kill"].remove(target)
            db.save("groups")
        await _report_owner(ctx, f"🔇 بن بدون اعلان: کاربر {utils.en_digits(str(target))} توسط {ctx.author}")
        return True

    # ---------------- گزارش خصوصی
    if text in ("گزارش خصوصی روشن", "گزارش خصوصی خاموش"):
        if ctx.rank < ranks.OWNER:
            await ctx.err("فقط مالک گروه می‌تواند گزارش خصوصی را تنظیم کند.")
            return True
        on = text.endswith("روشن")
        cfg["private_report"] = on
        db.save("groups")
        await ctx.ok("گزارش خصوصی اقدامات مدیریتی " + ("روشن شد. 📋" if on else "خاموش شد."))
        return True

    # ---------------- والپیپر و فال تصویری
    if text in ("والپیپر", "فال تصویری"):
        if text == "فال تصویری":
            caption = "🔮 فال تصویری شما:\n\n" + random.choice(FORTUNES)
        else:
            caption = None
        path = await _download_random_image()
        if not path:
            await ctx.err("دریافت تصویر در این لحظه ممکن نشد؛ کمی بعد دوباره امتحان کنید.")
            return True
        try:
            await ctx.api.send_photo(ctx.guid, path, caption=caption, reply_to=ctx.message_id)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        return True

    return False


# ------------------------------------------------------------ تبدیل ویس به متن (Google)
def _transcribe_google_sync(path):
    """ویس را به WAV تبدیل و با سرویس تشخیص گفتار گوگل (بدون کلید) به متن فارسی تبدیل می‌کند."""
    import shutil
    import subprocess
    import speech_recognition as sr

    wav = path + ".wav"
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    try:
        subprocess.run(
            [ffmpeg, "-y", "-i", path, "-ac", "1", "-ar", "16000", wav],
            check=True, capture_output=True, timeout=60,
        )
        recognizer = sr.Recognizer()
        with sr.AudioFile(wav) as source:
            audio = recognizer.record(source)
        try:
            return recognizer.recognize_google(audio, language="fa-IR").strip()
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as exc:
            raise RuntimeError(f"سرویس گوگل در دسترس نیست ({exc})") from exc
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass


async def transcribe_voice(path):
    """متن ویس را با گوگل برمی‌گرداند؛ اگر صدایی تشخیص داده نشود، رشتهٔ خالی."""
    return await asyncio.to_thread(_transcribe_google_sync, path)

async def _download_random_image():
    """یک تصویر تصادفی را دانلود می‌کند و مسیر فایل موقت را برمی‌گرداند."""
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.get(PICSUM_URL, timeout=aiohttp.ClientTimeout(total=20), allow_redirects=True) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
        fd, path = tempfile.mkstemp(suffix=".jpg", prefix="fbi_img_")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return path
    except Exception as exc:
        log.debug("image download failed: %r", exc)
        return None


# ------------------------------------------------------------ حلقهٔ زمان‌بندی
async def _apply_schedule(api, guid, g):
    sched = _cfg(g).get("sched") or {}
    if not sched:
        return
    now = _tehran_now()
    hhmm = now.strftime("%H:%M")
    day = now.strftime("%Y-%m-%d")
    done = _cfg(g).setdefault("sched_done", {})

    if sched.get("close") == hhmm and done.get("close") != day:
        done["close"] = day
        try:
            if await api.close_group_permissions(guid):
                g["closed"] = True
                g["closed_until"] = 0
                db.save("groups")
                log.info("scheduled close: %s", guid)
        except Exception as exc:
            log.debug("scheduled close failed %s: %r", guid, exc)

    if sched.get("open") == hhmm and done.get("open") != day:
        done["open"] = day
        try:
            if await api.open_group_permissions(guid):
                g["closed"] = False
                g["closed_until"] = 0
                g["opened_at"] = time.time()
                db.save("groups")
                log.info("scheduled open: %s", guid)
        except Exception as exc:
            log.debug("scheduled open failed %s: %r", guid, exc)


FEATURE_VERSION = "v3-features-1"


async def broadcast_once(api, interval=3.0):
    """یک‌بار برای هر نسخه، امکانات جدید را در گروه‌های فعال می‌فرستد.

    پیوی‌ها عمداً شامل نمی‌شوند: ارسال پیام ناخواسته به همهٔ پیوی‌ها
    می‌تواند باعث گزارش و مسدود شدن حساب شود.
    """
    await asyncio.sleep(20)  # صبر تا اتصال و همگام‌سازی اولیه کامل شود
    import config as _config
    creators = dict.fromkeys(str(x) for x in getattr(_config, "CREATOR_IDS", ()) if str(x).strip())
    for cid in creators:
        user = db.user(cid)
        if user.get("v3_announced") == FEATURE_VERSION:
            continue
        try:
            await api.send(cid, "🛠 امکانات جدیدی که این دیپلوی اضافه شد:\n\n" + FEATURES_TEXT)
            user["v3_announced"] = FEATURE_VERSION
            db.save("users")
        except Exception as exc:
            log.debug("creator feature message failed user=%s: %r", cid, exc)
        await asyncio.sleep(2)
    sent = 0
    for guid, g in list(db.data.get("groups", {}).items()):
        if not g.get("active"):
            continue
        if _cfg(g).get("announced") == FEATURE_VERSION:
            continue
        try:
            await api.send(str(guid), FEATURES_TEXT)
            _cfg(g)["announced"] = FEATURE_VERSION
            db.save("groups")
            sent += 1
        except Exception as exc:
            log.debug("feature broadcast failed chat=%s: %r", guid, exc)
        await asyncio.sleep(interval)
    log.info("feature broadcast: %d groups", sent)


async def schedule_loop(api, interval=30):
    """هر ۳۰ ثانیه زمان‌بندی گروه‌های فعال را بررسی می‌کند."""
    while True:
        try:
            for guid, g in list(db.data.get("groups", {}).items()):
                if g.get("active") and _cfg(g).get("sched"):
                    await _apply_schedule(api, guid, g)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("schedule loop error: %r", exc)
        await asyncio.sleep(interval)
