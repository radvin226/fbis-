# -*- coding: utf-8 -*-
"""FBI SPLUS: security, group intelligence, RPG, missions, tournaments and safe automations."""
from __future__ import annotations

import hashlib
import re
import base64
import io
import os
import tempfile
import config
import time
from collections import Counter
from datetime import datetime

from core import ranks, utils
from core.db import db
from modules import hf_ai

_LINK_RE = re.compile(r"(https?://|www\.|t\.me/|splus\.ir/)", re.I)
_SPLIT_MACRO = re.compile(r"^(.{1,60}?)\s*=>\s*(.{1,500})$", re.S)
_POSITIVE = ("عالی", "خوب", "مرسی", "ممنون", "عاشق", "خوشحال", "دمت گرم", "باحال", "زیبا")
_NEGATIVE = ("بد", "افتضاح", "ناراحت", "عصبانی", "دعوا", "توهین", "مزخرف", "خسته", "مشکل")
_TOPICS = {
    "درس": ("درس", "مدرسه", "امتحان", "تکلیف", "معلم"),
    "بازی": ("بازی", "گیم", "گیمینگ", "پلی", "موبایل"),
    "موسیقی": ("آهنگ", "موزیک", "موسیقی", "ریمیکس", "بیت"),
    "فناوری": ("کد", "برنامه", "هوش مصنوعی", "ربات", "کامپیوتر"),
    "گفت‌وگو": ("سلام", "خوبی", "چطوری", "کجایی"),
}
_SHOP = {"نشان طلایی": 100, "قاب پروفایل": 180, "عنوان ویژه": 250}
_ACHIEVEMENTS = ((10, "تازه‌وارد فعال"), (100, "عضو پرتلاش"), (500, "ستاره گروه"), (1000, "افسانه گروه"))
_JOIN_CACHE: dict[str, list[float]] = {}


def _day():
    return datetime.now().strftime("%Y-%m-%d")


def _admin(ctx, level=ranks.ADMIN):
    return bool(ctx.is_group and ctx.rank >= level)


def _deny(ctx, text="این دستور دسترسی کافی می‌خواهد."):
    return ctx.err(text)


def _coins(g, uid):
    return int((g.get("points") or {}).get(str(uid), 0))


def _add_coins(g, uid, amount):
    bucket = g.setdefault("points", {})
    bucket[str(uid)] = max(0, _coins(g, uid) + int(amount))
    return bucket[str(uid)]


def _track(ctx, g):
    """Bounded per-user progression; only aggregate counters are retained."""
    uid = str(ctx.author)
    today = _day()
    rows = g.setdefault("elite_progress", {})
    row = rows.setdefault(uid, {"day": today, "daily": 0, "total": 0, "xp": 0, "achievements": []})
    if row.get("day") != today:
        row["day"], row["daily"] = today, 0
    row["daily"] = int(row.get("daily", 0)) + 1
    row["total"] = int(row.get("total", 0)) + 1
    row["xp"] = int(row.get("xp", 0)) + 1
    if len(rows) > 5000:
        for old_uid, old in list(rows.items()):
            if old_uid != uid and old.get("day") != today and int(old.get("total", 0)) < 10:
                rows.pop(old_uid, None)
    got = row.setdefault("achievements", [])
    for threshold, title in _ACHIEVEMENTS:
        if row["total"] >= threshold and title not in got:
            got.append(title)
    tour = g.get("tournament")
    if isinstance(tour, dict) and tour.get("active"):
        last = float((tour.setdefault("last", {})).get(uid, 0) or 0)
        now = time.time()
        if now - last >= 30:
            scores = tour.setdefault("scores", {})
            scores[uid] = min(100, int(scores.get(uid, 0)) + 1)
            tour["last"][uid] = now
    return row


def _maybe_backup(guid, g):
    if not g.get("backup_auto"):
        return
    now = time.time()
    if now - float(g.get("backup_last_at", 0) or 0) < 86400:
        return
    code = db.feature_backup_make(str(guid), g)
    g["backup_last_at"] = now
    g["backup_last_code"] = code
    db.save_feature_group(guid, g)


def _macro_reply(ctx, g):
    text = (ctx.raw_text or "").strip()
    for key in ("automations", "plugins"):
        rows = g.get(key) or {}
        for trigger, response in list(rows.items()):
            if text.casefold() == str(trigger).casefold():
                return str(response)[:1000]
    return None


async def moderate(ctx):
    """Ghost Shield and raid-mode checks. No automatic bans or mass actions."""
    if not ctx.is_group or not ctx.author or ctx.rank >= ranks.ADMIN:
        return False
    g, uid, now = db.feature_group(ctx.guid), str(ctx.author), time.time()

    if g.get("ghost_shield"):
        state = g.setdefault("ghost_state", {})
        row = state.setdefault(uid, {"items": []})
        items = row.setdefault("items", [])
        raw = re.sub(r"\s+", " ", (ctx.raw_text or "").strip().lower())[:180]
        fingerprint = hashlib.sha256(raw.encode("utf-8", "ignore")).hexdigest()[:16] if raw else ""
        items[:] = [(stamp, fp) for stamp, fp in items if now - float(stamp) <= 15]
        if fingerprint:
            repeats = sum(1 for _stamp, fp in items if fp == fingerprint)
            items.append((now, fingerprint))
            if repeats >= 2:
                try:
                    await ctx.api.delete(ctx.guid, [ctx.message_id])
                except Exception:
                    pass
                g["ghost_hits"] = int(g.get("ghost_hits", 0)) + 1
                db.save_feature_group(ctx.guid, g)
                return True
        if len(items) > 30:
            del items[:-30]

    raid_until = float(g.get("raid_mode_until", 0) or 0)
    joined = float((g.get("raid_new_users") or {}).get(uid, 0) or 0)
    if raid_until > now and joined and now - joined <= 300 and _LINK_RE.search(ctx.raw_text or ""):
        try:
            await ctx.api.delete(ctx.guid, [ctx.message_id])
        except Exception:
            pass
        g["raid_filtered"] = int(g.get("raid_filtered", 0)) + 1
        db.save_feature_group(ctx.guid, g)
        return True
    if raid_until and raid_until <= now:
        g["raid_mode_until"] = 0
        db.save_feature_group(ctx.guid, g)
    db.save_feature_group(ctx.guid, g)
    return False


async def on_join(chat_id, user_ids, api):
    """Detect join bursts and temporarily enable link filtering for new members."""
    guid = str(chat_id)
    g = db.feature_group(guid)
    if not g.get("anti_raid_enabled"):
        return False
    now = time.time()
    window = max(15, min(300, int(g.get("anti_raid_window", 60))))
    threshold = max(3, min(50, int(g.get("anti_raid_threshold", 8))))
    joins = g.setdefault("raid_join_events", [])
    joins[:] = [stamp for stamp in joins if now - float(stamp) <= window]
    for uid in user_ids or []:
        uid = str(uid)
        if uid:
            g.setdefault("raid_new_users", {})[uid] = now
            joins.append(now)
    activated = False
    if len(joins) >= threshold and float(g.get("raid_mode_until", 0) or 0) <= now:
        g["raid_mode_until"] = now + max(60, min(1800, int(g.get("anti_raid_duration", 300))))
        activated = True
        try:
            await api.send(guid, "🛡️ حالت محافظت ضدرید فعال شد. لینک‌های اعضای تازه‌وارد موقتاً فیلتر می‌شوند؛ هیچ عضوی خودکار حذف یا مسدود نمی‌شود.")
        except Exception:
            pass
    if len(g.get("raid_new_users", {})) > 1000:
        cutoff = now - 3600
        g["raid_new_users"] = {u: t for u, t in g["raid_new_users"].items() if float(t) >= cutoff}
    db.save_feature_group(guid, g)
    return activated


async def check_permission(ctx):
    """Optional owner-configured command permission matrix."""
    if not ctx.is_group or not ctx.author:
        return False
    matrix = db.feature_group(ctx.guid).get("permission_matrix") or {}
    text = (ctx.text or "").strip()
    for command in sorted(matrix, key=len, reverse=True):
        if text == command or text.startswith(command + " "):
            try:
                required = max(0, min(ranks.OWNER, int(matrix[command])))
            except Exception:
                required = ranks.OWNER
            if ctx.rank < required:
                await ctx.err(f"⛔ سطح دسترسی این دستور: {ranks.name(required)}")
                return True
            break
    return False


def _analysis(ctx):
    rows = db.data.get("history", {}).get(str(ctx.guid), [])[-300:]
    texts = [str(x.get("x", x.get("text", ""))) for x in rows if isinstance(x, dict)]
    joined = " ".join(texts).lower()
    pos = sum(joined.count(w) for w in _POSITIVE)
    neg = sum(joined.count(w) for w in _NEGATIVE)
    topics = []
    for name, words in _TOPICS.items():
        score = sum(joined.count(w) for w in words)
        if score:
            topics.append((score, name))
    topics.sort(reverse=True)
    tone = "مثبت‌تر" if pos > neg else "منفی‌تر" if neg > pos else "متعادل"
    top = "، ".join(f"{name} ({score})" for score, name in topics[:3]) or "داده کافی نیست"
    return (
        "📊 تحلیل گروه (بر پایهٔ ۳۰۰ پیام اخیر)\n"
        f"• پیام‌های بررسی‌شده: {len(texts)}\n"
        f"• حال‌وهوای واژگانی: {tone}\n"
        f"• واژه‌های مثبت/منفی: {pos}/{neg}\n"
        f"• موضوع‌های پرتکرار: {top}\n"
        "این تحلیل تقریبی و واژه‌محور است، نه تشخیص قطعی احساس افراد."
    )


def _security_report(g):
    locks = g.get("locks") or {}
    active_locks = [name for name, enabled in locks.items() if enabled]
    raid_until = float(g.get("raid_mode_until", 0) or 0)
    return "\n".join([
        "🛡️ مرکز امنیت FBI",
        f"• Ghost Shield: {'روشن' if g.get('ghost_shield') else 'خاموش'}",
        f"• Anti-Raid: {'روشن' if g.get('anti_raid_enabled') else 'خاموش'}",
        f"• حالت ضدرید: {'فعال' if raid_until > time.time() else 'عادی'}",
        f"• فیلترهای قفل: {len(active_locks)}",
        f"• اخطارهای شیلد: {int(g.get('ghost_hits', 0))}",
        f"• فیلترهای ضدرید: {int(g.get('raid_filtered', 0))}",
        f"• ماتریس دسترسی: {len(g.get('permission_matrix') or {})} دستور",
    ])


async def _admin_advice(ctx, question, g):
    if not getattr(config, "HF_TOKEN", ""):
        await ctx.err("برای دستیار هوشمند مدیران، متغیر HF_TOKEN را در Railway تنظیم کن.")
        return True
    stats = db.data.get("stats", {}).get(str(ctx.guid), {})
    context = (
        f"عنوان گروه: {g.get('title', 'نامشخص')}\n"
        f"تعداد تنظیمات قفل: {sum(bool(v) for v in (g.get('locks') or {}).values())}\n"
        f"Ghost Shield: {bool(g.get('ghost_shield'))}\n"
        f"Anti-Raid: {bool(g.get('anti_raid_enabled'))}\n"
        f"آمار کلی ذخیره‌شده: {str(stats)[:800]}"
    )
    answer = await hf_ai.complete([
        {"role": "system", "content": "تو مشاور مدیریتی یک گروه فارسی هستی. راهکارهای آرام، متناسب و غیرتنبیهی پیشنهاد بده. هیچ‌وقت ادعا نکن تنظیمات را تغییر داده‌ای. برای اقدام‌های مهم، تأیید مدیر را لازم بدان."},
        {"role": "user", "content": f"اطلاعات غیرحساس گروه:\n{context}\n\nپرسش مدیر:\n{question[:1000]}"},
    ], max_tokens=260)
    await ctx.reply(answer or "الان سرویس هوش مصنوعی پاسخ نداد؛ کمی بعد دوباره امتحان کن.")
    return True



async def handle_private_profile_frame(ctx) -> bool:
    """Register user-provided transparent PNG frames; persist image bytes in MySQL."""
    if not ctx.is_private or not ctx.author or not (ctx.update.photo or ctx.update.file):
        return False
    caption = (ctx.raw_text or "").strip()
    match = re.fullmatch(r"(?:ثبت قاب|ساخت قاب)\s+([\w\- ]{2,24})", caption, re.UNICODE)
    if not match:
        await ctx.reply("برای ثبت قاب، فایل PNG شفاف را با کپشن «ثبت قاب نام» در همین گفت‌وگو بفرست.")
        return True
    media = getattr(ctx.update, "media", None)
    if media is None:
        original = getattr(ctx.update, "original_update", None)
        media = getattr(original, "media", None) if original is not None else None
    if media is None:
        await ctx.err("اطلاعات فایل تصویر از پیام دریافت نشد؛ تصویر را به‌صورت فایل/عکس PNG بفرست.")
        return True
    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="fbi_frame_", suffix=".png")
        os.close(fd)
        result = await ctx.api.call("download_media", media, file_path=path)
        if not os.path.isfile(path) or os.path.getsize(path) < 80:
            raise ValueError("download failed")
        if os.path.getsize(path) > 2 * 1024 * 1024:
            raise ValueError("too large")
        from PIL import Image
        with Image.open(path) as source:
            source.load()
            if source.format != "PNG" or "A" not in source.getbands():
                raise ValueError("not transparent PNG")
            if source.getchannel("A").getextrema() == (255, 255):
                raise ValueError("no transparent area")
            if not (128 <= source.width <= 2048 and 128 <= source.height <= 2048):
                raise ValueError("bad dimensions")
            frame = source.convert("RGBA").resize((640, 640), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            frame.save(buffer, format="PNG", optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        all_frames = db.data.setdefault("feature_data", {}).setdefault("__profile_frames__", {})
        user_frames = all_frames.setdefault(str(ctx.author), {})
        name = match.group(1).strip()
        user_frames[name] = {"image_base64": encoded, "created_at": time.time()}
        db.save("feature_data")
        await ctx.reply(
            f"✅ قاب «{name}» ثبت شد.\n"
            "در گروه «خرید قاب پروفایل» را انجام بده و سپس «قاب فعال "
            + name + "» را بفرست."
        )
    except Exception as exc:
        reason = str(exc)
        if "too large" in reason:
            await ctx.err("حجم قاب باید حداکثر ۲ مگابایت باشد.")
        elif "not transparent PNG" in reason or "no transparent area" in reason:
            await ctx.err("قاب باید PNG شفاف باشد و قسمت‌های خالی داشته باشد تا عکس از زیر آن دیده شود.")
        elif "bad dimensions" in reason:
            await ctx.err("ابعاد تصویر باید بین ۱۲۸×۱۲۸ و ۲۰۴۸×۲۰۴۸ پیکسل باشد.")
        else:
            await ctx.err("قاب دریافت نشد. دوباره یک فایل PNG شفاف معتبر را به‌صورت فایل با کپشن ثبت قاب نام بفرست.")
    finally:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return True


async def handle_private_profile_frame_commands(ctx) -> bool:
    if not ctx.is_private or not ctx.author:
        return False
    text = (ctx.text or "").strip()
    frames = db.data.get("feature_data", {}).get("__profile_frames__", {}) or {}
    owned = frames.get(str(ctx.author), {})
    if text in ("قاب‌های من", "قاب های من"):
        await ctx.reply("🖼 قاب‌های اختصاصی تو:\n" + (
            "\n".join("• " + name for name in sorted(owned)) if owned
            else "هنوز قابی ثبت نکرده‌ای. PNG شفاف را با کپشن «ثبت قاب نام» بفرست."
        ))
        return True
    match = re.fullmatch(r"حذف قاب\s+([\w\- ]{2,24})", text, re.UNICODE)
    if match:
        name = match.group(1).strip()
        if name not in owned:
            await ctx.err("قابی با این نام پیدا نشد.")
        else:
            owned.pop(name, None)
            db.save("feature_data")
            await ctx.ok(f"قاب «{name}» حذف شد.")
        return True
    return False


async def handle(ctx):
    if not ctx.is_group or not ctx.guid or not ctx.author:
        return False
    g, uid, text = db.feature_group(ctx.guid), str(ctx.author), (ctx.text or "").strip()
    row = _track(ctx, g)
    db.save_feature_group(ctx.guid, g)
    _maybe_backup(ctx.guid, g)

    macro = _macro_reply(ctx, g)
    if macro and text not in {"افزونه‌ها", "لیست افزونه‌ها"}:
        await ctx.reply(macro)
        db.save_feature_group(ctx.guid, g)
        return True

    if text in ("مرکز امنیت", "امنیت گروه", "وضعیت امنیت"):
        if not _admin(ctx):
            return await _deny(ctx)
        await ctx.reply(_security_report(g))
        return True

    m = re.fullmatch(r"(شیلد|Ghost Shield) (روشن|خاموش)", text, re.I)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه می‌تواند شیلد را تغییر دهد.")
        g["ghost_shield"] = m.group(2) == "روشن"
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("Ghost Shield " + ("فعال شد." if g["ghost_shield"] else "خاموش شد."))
        return True

    m = re.fullmatch(r"ضدرید (روشن|خاموش)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        g["anti_raid_enabled"] = m.group(1) == "روشن"
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("سیستم ضدرید " + ("فعال شد." if g["anti_raid_enabled"] else "خاموش شد."))
        return True

    m = re.fullmatch(r"تنظیم ضدرید (\d{1,2})", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        g["anti_raid_threshold"] = max(3, min(50, int(m.group(1))))
        db.save_feature_group(ctx.guid, g)
        await ctx.ok(f"آستانهٔ تشخیص ورود گروهی روی {g['anti_raid_threshold']} عضو تنظیم شد.")
        return True

    if text in ("تحلیل گروه", "تحلیل فعالیت گروه"):
        if not _admin(ctx):
            return await _deny(ctx)
        await ctx.reply(_analysis(ctx))
        return True

    if text in ("حافظه گروه", "حافظهٔ گروه"):
        if not _admin(ctx):
            return await _deny(ctx)
        notes = g.get("group_memory") or []
        if not notes:
            await ctx.reply("🧠 هنوز یادداشتی برای حافظه گروه ثبت نشده.")
        else:
            await ctx.reply("🧠 حافظه گروه:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(notes[-20:], 1)))
        return True

    m = re.fullmatch(r"ثبت حافظه گروه (.+)", text, re.S)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        note = m.group(1).strip()[:240]
        notes = g.setdefault("group_memory", [])
        notes.append(note)
        g["group_memory"] = notes[-50:]
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("یادداشت در حافظه گروه ثبت شد.")
        return True

    m = re.fullmatch(r"حذف حافظه گروه (\d+)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        notes = g.setdefault("group_memory", [])
        index = int(m.group(1)) - 1
        if 0 <= index < len(notes):
            notes.pop(index)
            db.save_feature_group(ctx.guid, g)
            await ctx.ok("یادداشت حذف شد.")
        else:
            await ctx.err("شماره یادداشت معتبر نیست.")
        return True

    m = re.fullmatch(r"(?:مشاور مدیر|راهنمای هوشمند) (.+)", text, re.S)
    if m:
        if not _admin(ctx):
            return await _deny(ctx)
        return await _admin_advice(ctx, m.group(1).strip(), g)

    if text in ("ماموریت روزانه", "ماموریت"):
        goal = 10
        await ctx.reply(
            "🎯 مأموریت روزانه\n"
            f"• ارسال {goal} پیام در گروه\n"
            f"• پیشرفت امروز: {min(goal, int(row.get('daily', 0)))}/{goal}\n"
            "• پاداش: ۵۰ سکه و ۲۰ تجربه\n"
            "پس از تکمیل بنویس: دریافت پاداش ماموریت"
        )
        return True

    if text in ("دریافت پاداش ماموریت", "پاداش ماموریت"):
        if int(row.get("daily", 0)) < 10:
            await ctx.err("هنوز ۱۰ پیام امروز کامل نشده است.")
            return True
        claimed = g.setdefault("mission_claims", {})
        if claimed.get(uid) == _day():
            await ctx.err("پاداش مأموریت امروز قبلاً دریافت شده.")
            return True
        claimed[uid] = _day()
        total = _add_coins(g, uid, 50)
        row["xp"] = int(row.get("xp", 0)) + 20
        db.save_feature_group(ctx.guid, g)
        await ctx.ok(f"۵۰ سکه و ۲۰ تجربه دریافت شد. موجودی: {total}")
        return True

    if text in ("دستاوردها", "دستاوردهای من"):
        titles = row.get("achievements") or []
        level = int(row.get("xp", 0)) // 100 + 1
        await ctx.reply(
            f"🏅 دستاوردهای تو\n• سطح: {level}\n• تجربه: {row.get('xp', 0)}\n"
            f"• پیام‌های ثبت‌شده: {row.get('total', 0)}\n"
            + ("\n".join("🏅 " + x for x in titles) if titles else "هنوز دستاوردی باز نشده.")
        )
        return True

    if text in ("کیف پول", "موجودی من"):
        await ctx.reply(f"💰 موجودی: {_coins(g, uid)} سکه")
        return True

    if text in ("فروشگاه", "فروشگاه سکه"):
        await ctx.reply("🛍️ فروشگاه گروه\n" + "\n".join(f"• {name}: {price} سکه" for name, price in _SHOP.items()) + "\nخرید: خرید <نام کالا>")
        return True

    m = re.fullmatch(r"خرید (نشان طلایی|قاب پروفایل|عنوان ویژه)", text)
    if m:
        item = m.group(1)
        price = _SHOP[item]
        inventory = g.setdefault("inventory", {}).setdefault(uid, [])
        if item in inventory:
            await ctx.err("این کالا را قبلاً خریده‌ای.")
        elif _coins(g, uid) < price:
            await ctx.err("موجودی سکه کافی نیست.")
        else:
            _add_coins(g, uid, -price)
            inventory.append(item)
            db.save_feature_group(ctx.guid, g)
            await ctx.ok(f"«{item}» خریداری شد.")
        return True

    if text in ("قاب‌های من", "قاب های من"):
        owned = (db.data.get("feature_data", {}).get("__profile_frames__", {}) or {}).get(uid, {})
        await ctx.reply("🖼 قاب‌های اختصاصی تو:\n" + (
            "\n".join("• " + name for name in sorted(owned)) if owned
            else "هنوز قابی ثبت نکرده‌ای؛ در PV بات PNG شفاف را با کپشن «ثبت قاب نام» بفرست."
        ))
        return True

    m = re.fullmatch(r"قاب فعال\s+([\w\- ]{2,24})", text, re.UNICODE)
    if m:
        if "قاب پروفایل" not in (g.get("inventory") or {}).get(uid, []):
            await ctx.err("ابتدا «قاب پروفایل» را از فروشگاه بخرید.")
            return True
        name = m.group(1).strip()
        owned = (db.data.get("feature_data", {}).get("__profile_frames__", {}) or {}).get(uid, {})
        if name not in owned:
            await ctx.err("این قاب در فهرست قاب‌های اختصاصی تو نیست؛ دستور «قاب‌های من» را ببین.")
        else:
            g.setdefault("active_profile_frames", {})[uid] = name
            db.save_feature_group(ctx.guid, g)
            await ctx.ok(f"قاب «{name}» برای آمار پروفایلت فعال شد.")
        return True

    if text in ("قاب پیش‌فرض", "قاب پیش فرض"):
        if "قاب پروفایل" not in (g.get("inventory") or {}).get(uid, []):
            await ctx.err("ابتدا «قاب پروفایل» را از فروشگاه بخرید.")
        else:
            g.setdefault("active_profile_frames", {}).pop(uid, None)
            db.save_feature_group(ctx.guid, g)
            await ctx.ok("قاب پیش‌فرض طلایی فعال شد.")
        return True

    m = re.fullmatch(r"انتقال سکه (\d+)", text)
    if m:
        target = await ctx.target()
        amount = max(1, min(100000, int(m.group(1))))
        if not target or target == uid:
            await ctx.err("روی پیام گیرنده ریپلای کن و مقدار را بنویس: انتقال سکه ۲۰")
        elif _coins(g, uid) < amount:
            await ctx.err("موجودی کافی نیست.")
        else:
            _add_coins(g, uid, -amount)
            _add_coins(g, target, amount)
            db.save_feature_group(ctx.guid, g)
            await ctx.ok(f"{amount} سکه منتقل شد.")
        return True

    m = re.fullmatch(r"مسابقه شروع (.+)", text, re.S)
    if m:
        if not _admin(ctx):
            return await _deny(ctx)
        if (g.get("tournament") or {}).get("active"):
            await ctx.err("یک مسابقه در حال اجراست.")
            return True
        g["tournament"] = {"active": True, "title": m.group(1).strip()[:80], "started": time.time(), "scores": {}, "last": {}}
        db.save_feature_group(ctx.guid, g)
        await ctx.ok(f"مسابقه «{g['tournament']['title']}» شروع شد. برای شرکت پیام بفرستید!")
        return True

    if text in ("شرکت در مسابقه", "ثبت نام مسابقه"):
        tour = g.get("tournament") or {}
        if not tour.get("active"):
            await ctx.err("مسابقه فعالی وجود ندارد.")
        else:
            tour.setdefault("scores", {}).setdefault(uid, 0)
            db.save_feature_group(ctx.guid, g)
            await ctx.ok("در مسابقه ثبت‌نام شدی. فعالیت سالم امتیاز می‌آورد.")
        return True

    if text in ("مسابقه وضعیت", "وضعیت مسابقه"):
        tour = g.get("tournament") or {}
        if not tour.get("active"):
            await ctx.reply("مسابقه فعالی وجود ندارد.")
        else:
            top = sorted((tour.get("scores") or {}).items(), key=lambda x: int(x[1]), reverse=True)[:5]
            await ctx.reply("🏆 " + str(tour.get("title", "مسابقه")) + "\n" +
                            ("\n".join(f"{i}. {u}: {score} امتیاز" for i, (u, score) in enumerate(top, 1)) or "هنوز شرکت‌کننده‌ای نیست."))
        return True

    if text == "مسابقه پایان":
        if not _admin(ctx):
            return await _deny(ctx)
        tour = g.get("tournament") or {}
        if not tour.get("active"):
            await ctx.err("مسابقه فعالی وجود ندارد.")
        else:
            tour["active"] = False
            top = sorted((tour.get("scores") or {}).items(), key=lambda x: int(x[1]), reverse=True)
            if top:
                _add_coins(g, top[0][0], 100)
            db.save_feature_group(ctx.guid, g)
            await ctx.reply("🏆 مسابقه تمام شد.\n" + ("\n".join(f"{i}. {u}: {score}" for i, (u, score) in enumerate(top[:5], 1)) or "بدون شرکت‌کننده"))
        return True

    if text in ("افزونه‌ها", "لیست افزونه‌ها"):
        await ctx.reply(
            "🧩 افزونه‌های FBI\n"
            "• امنیت و ضداسپم\n• حافظه و تحلیل گروه\n• RPG و اقتصاد مجازی\n"
            "• مأموریت روزانه و دستاورد\n• مسابقات گروهی\n• اتوماسیون و پاسخ سفارشی\n"
            "افزونه سفارشی: افزونه ساخت trigger => response"
        )
        return True

    m = re.fullmatch(r"افزونه ساخت (.+)", text, re.S)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        parsed = _SPLIT_MACRO.fullmatch(m.group(1).strip())
        if not parsed:
            await ctx.err("ساختار: افزونه ساخت سلام => درود!")
        else:
            g.setdefault("plugins", {})[parsed.group(1).strip()[:60]] = parsed.group(2).strip()[:500]
            db.save_feature_group(ctx.guid, g)
            await ctx.ok("افزونه پاسخ سفارشی ساخته شد.")
        return True

    m = re.fullmatch(r"افزونه حذف (.+)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        g.setdefault("plugins", {}).pop(m.group(1).strip(), None)
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("اگر افزونه وجود داشت، حذف شد.")
        return True

    m = re.fullmatch(r"اتوماسیون ساخت (.+)", text, re.S)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        parsed = _SPLIT_MACRO.fullmatch(m.group(1).strip())
        if not parsed:
            await ctx.err("ساختار: اتوماسیون ساخت کلمه کلیدی => پاسخ")
        else:
            g.setdefault("automations", {})[parsed.group(1).strip()[:60]] = parsed.group(2).strip()[:500]
            db.save_feature_group(ctx.guid, g)
            await ctx.ok("اتوماسیون پاسخ خودکار ساخته شد.")
        return True

    m = re.fullmatch(r"اتوماسیون حذف (.+)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        g.setdefault("automations", {}).pop(m.group(1).strip(), None)
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("اتوماسیون حذف شد.")
        return True

    m = re.fullmatch(r"دسترسی دستور (.+) (\d)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        command = utils.normalize(m.group(1)).strip()
        level = max(0, min(ranks.OWNER, int(m.group(2))))
        if not command:
            await ctx.err("نام دستور خالی است.")
        else:
            g.setdefault("permission_matrix", {})[command] = level
            db.save_feature_group(ctx.guid, g)
            await ctx.ok(f"سطح دسترسی «{command}» روی {ranks.name(level)} تنظیم شد.")
        return True

    if text == "ماتریس دسترسی":
        if not _admin(ctx):
            return await _deny(ctx)
        matrix = g.get("permission_matrix") or {}
        await ctx.reply("🔐 ماتریس دسترسی\n" + ("\n".join(f"• {k}: {ranks.name(int(v))}" for k, v in matrix.items()) or "تنظیم سفارشی ثبت نشده است."))
        return True

    if text == "پنل چندگروهی":
        if ctx.rank < ranks.CREATOR and str(ctx.author) not in {str(g.get("owner")) for g in db.groups().values()}:
            return await _deny(ctx, "فقط سازنده یا مالک گروه.")
        owned = [(guid, data) for guid, data in db.groups().items()
                 if data.get("active") and (ctx.rank >= ranks.CREATOR or str(data.get("owner")) == uid or uid in {str(x) for x in data.get("admins", [])})]
        await ctx.reply("🗂️ پنل چندگروهی\n" + f"• گروه‌های قابل مدیریت: {len(owned)}\n" +
                        "\n".join(f"• {data.get('title') or guid}: {'فعال' if data.get('active') else 'خاموش'}" for guid, data in owned[:25]))
        return True

    if text == "بکاپ هوشمند":
        if not _admin(ctx):
            return await _deny(ctx)
        code = db.feature_backup_make(str(ctx.guid), g)
        db.save("backups")
        await ctx.reply(f"✅ بکاپ تنظیمات گروه در MySQL ذخیره شد.\nکد بازیابی: {code}")
        return True

    m = re.fullmatch(r"بکاپ خودکار (روشن|خاموش)", text)
    if m:
        if not _admin(ctx, ranks.OWNER):
            return await _deny(ctx, "فقط مالک گروه.")
        g["backup_auto"] = m.group(1) == "روشن"
        db.save_feature_group(ctx.guid, g)
        await ctx.ok("بکاپ خودکار " + ("فعال شد؛ هر ۲۴ ساعت بررسی می‌شود." if g["backup_auto"] else "خاموش شد."))
        return True

    m = re.fullmatch(r"اخطار هوشمند(?: (.+))?", text, re.S)
    if m:
        if not _admin(ctx):
            return await _deny(ctx)
        target = await ctx.target()
        if not target or target == uid:
            await ctx.err("روی پیام کاربر ریپلای کن و بنویس: اخطار هوشمند دلیل")
        else:
            rows = g.setdefault("smart_warns", {}).setdefault(str(target), [])
            now = time.time()
            rows[:] = [stamp for stamp in rows if now - float(stamp) <= 86400]
            rows.append(now)
            db.save_feature_group(ctx.guid, g)
            count = len(rows)
            reason = (m.group(1) or "رعایت قوانین گروه")[:120]
            await ctx.reply(f"⚠️ اخطار هوشمند برای {await ctx.target_link(target)}\nدلیل: {reason}\nاخطار ۲۴ ساعت اخیر: {count}/{int(g.get('max_warn', 3))}")
        return True

    return False
