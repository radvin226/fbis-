# -*- coding: utf-8 -*-
"""بازی‌های گروه: «میو» با امتیاز تصادفی، و کوییز خودکار که اولین پاسخ درست جایزه می‌گیرد."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import time

import config
from core import ranks, utils
from core.db import db

QUIZ_BANK = (
    ("پایتخت ایران چیست؟", ("تهران",)),
    ("بلندترین قله ایران چیست؟", ("دماوند",)),
    ("بزرگ‌ترین سیاره منظومه شمسی کدام است؟", ("مشتری",)),
    ("سرخ‌ترین سیاره منظومه شمسی کدام است؟", ("مریخ",)),
    ("نماد شیمیایی طلا چیست؟", ("au",)),
    ("واحد اندازه‌گیری نیرو چیست؟", ("نیوتون",)),
    ("در یک هفته چند روز است؟", ("7", "هفت")),
    ("کدام قاره بزرگ‌ترین مساحت را دارد؟", ("آسیا",)),
    ("بزرگ‌ترین پستاندار خشکی‌زی کدام است؟", ("فیل",)),
    ("تنها فلزی که در دمای اتاق مایع است؟", ("جیوه",)),
    ("کوچک‌ترین عدد اول چیست؟", ("2", "دو")),
    ("تعداد ضلع‌های مثلث چند است؟", ("3", "سه")),
    ("بزرگ‌ترین اقیانوس جهان کدام است؟", ("آرام", "اقیانوس آرام")),
    ("بزرگ‌ترین رود ایران کدام است؟", ("کارون",)),
    ("پایتخت ژاپن کدام شهر است؟", ("توکیو",)),
    ("اولین رئیس‌جمهور ایران پس از انقلاب کیست؟", ("بنی‌صدر", "بنی صدر")),
    ("گاز اصلی هوای زمین کدام است؟", ("نیتروژن", "ازت")),
    ("دورترین سیاره از خورشید کدام است؟", ("نپتون",)),
    ("سریع‌ترین حیوان خشکی‌زی کدام است؟", ("یوزپلنگ", "یوز")),
)


POINT_CMD = re.compile(r"پوینت\s*(-?\d+)")
POINT_LIMIT = 10000


def _fa(value):
    return utils.fa_digits(value)


def _norm(text):
    return utils.normalize(str(text or "")).strip(" .!?؟،,").lower()


def _answer_ok(text, answers):
    t = _norm(text)
    return bool(t) and any(t == _norm(a) for a in answers)


def _add_points(g, uid, amount):
    pts = g.setdefault("points", {})
    pts[str(uid)] = int(pts.get(str(uid), 0)) + int(amount)
    return pts[str(uid)]


def _pick_question(g):
    last = g.get("quiz_last_idx")
    choices = [i for i in range(len(QUIZ_BANK)) if i != last] or [0]
    idx = random.choice(choices)
    g["quiz_last_idx"] = idx
    question, answers = QUIZ_BANK[idx]
    return question, tuple(answers)


async def _meow(ctx):
    g = db.feature_group(ctx.guid)
    uid = str(ctx.author)
    now = time.time()
    last_map = g.setdefault("meow_last", {})
    cooldown = int(getattr(config, "MEOW_COOLDOWN_SECONDS", 300))
    waited = now - float(last_map.get(uid, 0) or 0)
    if waited < cooldown:
        wait_min = max(1, math.ceil((cooldown - waited) / 60))
        await ctx.reply(f"🐱 هنوز نه! {_fa(wait_min)} دقیقهٔ دیگر می‌توانی دوباره میو بگویی.")
        return True
    lo = int(getattr(config, "MEOW_POINTS_MIN", 1))
    hi = int(getattr(config, "MEOW_POINTS_MAX", 10))
    points = random.randint(min(lo, hi), max(lo, hi))
    last_map[uid] = now
    total = _add_points(g, uid, points)
    db.save_feature_group(ctx.guid, g)
    minutes = max(1, math.ceil(cooldown / 60))
    await ctx.reply(
        f"🐱 میو! {_fa(points)} امتیاز گرفتی. مجموع امتیازت: {_fa(total)}\n"
        f"⏳ {_fa(minutes)} دقیقهٔ دیگر دوباره میو بگو."
    )
    return True


async def _check_quiz(ctx):
    """اگر کوییزی باز است و پاسخ درست است، جایزه داده و کوییز بسته می‌شود.

    بستن کوییز قبل از هر await انجام می‌شود تا دو پاسخ همزمان دو بار جایزه نگیرند.
    """
    g = db.feature_group(ctx.guid)
    quiz = g.get("quiz")
    if not quiz or not _answer_ok(ctx.text, quiz.get("answers", ())):
        return
    g["quiz"] = None
    prize = int(getattr(config, "QUIZ_PRIZE", 50))
    _add_points(g, ctx.author, prize)
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"🏆 جواب درست بود! {_fa(prize)} امتیاز برای تو. جواب: {quiz['answers'][0]}")


async def _my_points(ctx):
    pts = (db.feature_group(ctx.guid).get("points") or {}).get(str(ctx.author), 0)
    await ctx.reply(f"🏆 امتیاز تو: {_fa(pts)}")
    return True


async def _leaderboard(ctx):
    g = db.feature_group(ctx.guid)
    pts = g.get("points") or {}
    top = top_points(g, 10)
    if not top:
        await ctx.reply("هنوز کسی امتیاز نگرفته است. «میو» بگو یا منتظر کوییز بعدی باش 🎯")
        return True
    lines = ["🏆 جدول امتیاز گروه"]
    for i, (uid, n) in enumerate(top, 1):
        name = await ctx.target_link(uid)
        lines.append(f"{_fa(i)}. {name} — {_fa(n)} امتیاز")
    await ctx.reply("\n".join(lines))
    return True


async def _give_points(ctx):
    """دستور سازنده: روی پیام کاربر ریپلای می‌کند و می‌نویسد «پوینت ۲۰» تا امتیاز بدهد (عدد منفی کم می‌کند)."""
    m = POINT_CMD.fullmatch(utils.normalize(ctx.text or "").strip())
    if not m:
        return False
    if ranks.rank(ctx.guid, ctx.author) < ranks.CREATOR:
        return False
    amount = int(m.group(1))
    if abs(amount) > POINT_LIMIT:
        await ctx.reply(f"حداکثر {_fa(POINT_LIMIT)} امتیاز در هر بار.")
        return True
    if not ctx.reply_id:
        await ctx.reply("روی پیام کاربر ریپلای کن و بنویس: پوینت ۲۰")
        return True
    target = await ctx.target()
    if not target or str(target) == str(getattr(config, "BOT_GUID", "")):
        await ctx.reply("این کاربر قابل امتیاز دادن نیست.")
        return True
    g = db.feature_group(ctx.guid)
    pts = g.setdefault("points", {})
    new_total = max(0, int(pts.get(str(target), 0)) + amount)
    pts[str(target)] = new_total
    db.save_feature_group(ctx.guid, g)
    sign = "+" if amount > 0 else ""
    await ctx.reply(f"✅ {sign}{_fa(amount)} امتیاز به کاربر داده شد. مجموع: {_fa(new_total)}")
    return True


TITLE_STEPS = ((0, "تازه‌وارد"), (50, "فعال"), (150, "ستاره"), (400, "افسانه"), (1000, "اسطوره"))
VOICE_CMD = re.compile(r"ویس\s+(?!قفل)(.+)")


def title_for(points):
    label = TITLE_STEPS[0][1]
    for threshold, name in TITLE_STEPS:
        if int(points or 0) >= threshold:
            label = name
    return label


def top_points(g, n=5):
    pts = g.get("points") or {}
    rows = [(uid, int(v)) for uid, v in pts.items() if int(v or 0) > 0]
    return sorted(rows, key=lambda item: (-item[1], str(item[0])))[:n]


async def _bonus(ctx):
    g = db.feature_group(ctx.guid)
    uid = str(ctx.author)
    now = time.time()
    last = g.setdefault("bonus_last", {})
    period = int(getattr(config, "BONUS_COOLDOWN_HOURS", 24)) * 3600
    waited = now - float(last.get(uid, 0) or 0)
    if waited < period:
        left_h = max(1, math.ceil((period - waited) / 3600))
        await ctx.reply(f"🎁 بونوس امروزت را گرفته‌ای. {_fa(left_h)} ساعت دیگر دوباره بیا.")
        return True
    amount = int(getattr(config, "BONUS_POINTS", 20))
    last[uid] = now
    total = _add_points(g, uid, amount)
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"🎁 بونوس روزانه! {_fa(amount)} امتیاز گرفتی. مجموع: {_fa(total)} • عنوان: {title_for(total)}")
    return True


_LOG = logging.getLogger("fbi.games")


class NoVoiceEngine(RuntimeError):
    """هیچ موتور صوتی روی سرور نصب نیست."""


def _espeak_bin():
    name = str(getattr(config, "ESPEAK_BIN", "") or "espeak-ng")
    return shutil.which(name) or shutil.which("espeak")


def _synth_default(text, base):
    """ویس می‌سازد: اول espeak-ng (آفلاین، بدون اینترنت)، وگرنه gTTS (نیاز به اینترنت)."""
    exe = _espeak_bin()
    if exe:
        wav = base + ".wav"
        subprocess.run([exe, "-v", "fa", "-w", wav, text], check=True, timeout=60, capture_output=True)
        return wav
    try:
        from gtts import gTTS  # نصب: pip install gtts
    except ImportError as exc:
        raise NoVoiceEngine("espeak-ng و gtts هیچ‌کدام نصب نیستند") from exc
    mp3 = base + ".mp3"
    gTTS(text=text, lang="fa").save(mp3)
    return mp3


SYNTH = _synth_default


def _temp_dir():
    directory = str(getattr(config, "TEMP_DIR", "") or "") or tempfile.gettempdir()
    try:
        os.makedirs(directory, exist_ok=True)
        return directory
    except OSError:
        return tempfile.gettempdir()


def _voice_error(what, exc):
    detail = " ".join(str(exc).split())[:120]
    text = f"🎙 {what} ناموفق بود: {type(exc).__name__}"
    return text + (f" — {detail}" if detail else "")


async def _voice(ctx, speech):
    speech = speech.strip()[:int(getattr(config, "VOICE_MAX_CHARS", 200))]
    if not speech:
        return False
    base = os.path.join(_temp_dir(), f"voice_{int(time.time() * 1000)}")
    try:
        path = await asyncio.to_thread(SYNTH, speech, base)
    except NoVoiceEngine:
        await ctx.reply("🎙 موتور ساخت ویس روی سرور نصب نیست. یکی را نصب کنید: espeak-ng (بدون اینترنت) یا pip install gtts (با اینترنت).")
        return True
    except Exception as exc:
        _LOG.exception("voice synthesis failed")
        await ctx.reply(_voice_error("ساخت ویس", exc))
        return True
    try:
        sent = await ctx.api.send_music(ctx.guid, path, reply_to=ctx.message_id)
        if sent is None:
            _LOG.warning("voice send returned nothing chat=%s", ctx.guid)
            await ctx.reply("🎙 ارسال ویس انجام نشد: سرور پاسخی نداد.")
    except Exception as exc:
        _LOG.exception("voice send failed")
        await ctx.reply(_voice_error("ارسال ویس", exc))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return True


PET_SHOP = (
    ("گربه",300,"🐱","https://images.unsplash.com/photo-1514888286974-6c03e2ca1dba?w=900","میو می‌کند"),
    ("سگ",500,"🐶","https://images.unsplash.com/photo-1552053831-71594a27632d?w=900","به پیام‌ها واکنش می‌دهد و آقا/بانو صدایت می‌کند"),
    ("خرگوش",250,"🐰","https://images.unsplash.com/photo-1585110396000-c9ffd4e4b308?w=900","جست‌وخیز می‌کند"),
    ("جوجه",150,"🐥","https://images.unsplash.com/photo-1555852095-64e7428df0a2?w=900","جیک‌جیک می‌کند"),
    ("ماهی قرمز",100,"🐠","https://images.unsplash.com/photo-1524704654690-b56c05c78a00?w=900","حباب می‌سازد"),
    ("طوطی",650,"🦜","https://images.unsplash.com/photo-1552728089-57bdde30beb3?w=900","گاهی پیامت را تکرار می‌کند"),
    ("همستر",400,"🐹","https://images.unsplash.com/photo-1425082661705-1834bfd09dca?w=900","روی چرخ می‌دود"),
    ("لاک‌پشت",550,"🐢","https://images.unsplash.com/photo-1437622368342-7a3d73a34c8f?w=900","سرش را از لاک بیرون می‌آورد"),
)
PET_BUY_CMD = re.compile(r"خرید پت\s+(.+)")
PET_SELL_CMD = re.compile(r"فروش پت(?:\s+(\d+))?")
PET_SELECT_CMD = re.compile(r"(?:انتخاب پت|پت فعال)\s+(\d+)")
PET_IMAGE_CMD = re.compile(r"عکس پت\s*(\d*)")
PET_ACTION_CMD = re.compile(r"(غذا دادن|بازی با پت|نوازش پت)\s*(\d*)")
PET_FOOD_COST, PET_FOOD_HUNGER, PET_FISH_HUNGER = 10, 40, 30
PET_PLAY_HAPPY, PET_PET_HAPPY = 20, 10
PET_PLAY_COOLDOWN, PET_PET_COOLDOWN, FISH_COOLDOWN = 3600, 1800, 1800
PET_RUNAWAY_HOURS, HUNGER_PER_HOUR, HAPPY_PER_HOUR = 48, 4, 3
PET_REACTION_COOLDOWN, PET_SELL_PERCENT, DAY = 90, 50, 86400
PET_IMAGES = {i: row[3] for i, row in enumerate(PET_SHOP)}


def _clamp(value):
    return max(0, min(100, int(round(value))))


def _bar(value):
    filled = max(0, min(10, int(round(float(value) / 10))))
    return "▰" * filled + "▱" * (10 - filled)


def _pets(g):
    all_pets = g.setdefault("pets", {})
    # مهاجرت خودکار داده‌های نسخهٔ تک‌پتی
    for uid, value in list(all_pets.items()):
        if isinstance(value, dict) and "kind" in value:
            all_pets[uid] = {"1": value}
    return all_pets


def _user_pets(g, uid):
    return _pets(g).setdefault(str(uid), {})


def _active_pet_id(g, uid, user_pets=None):
    user_pets = user_pets if user_pets is not None else _user_pets(g, uid)
    active = g.setdefault("active_pets", {}).get(str(uid))
    if active in user_pets:
        return str(active)
    if user_pets:
        active = next(iter(user_pets))
        g["active_pets"][str(uid)] = active
        return active
    return None


def _spend_points(g, uid, amount):
    pts = g.setdefault("points", {})
    have = int(pts.get(str(uid), 0))
    if have < amount:
        return False
    pts[str(uid)] = have - amount
    return True


def _upkeep(price):
    return max(1, int(price) // 50)


def _pet_update(g, uid, now, guid=None):
    user_pets, notes = _user_pets(g, uid), []
    for pet_id, pet in list(user_pets.items()):
        try:
            kind = int(pet.get("kind", 0))
            name, price, emoji = PET_SHOP[kind][:3]
        except (ValueError, TypeError, IndexError):
            user_pets.pop(pet_id, None)
            continue
        hours = max(0, (now - float(pet.get("checked", now))) / 3600)
        pet["hunger"] = _clamp(float(pet.get("hunger", 80)) - HUNGER_PER_HOUR * hours)
        pet["happiness"] = _clamp(float(pet.get("happiness", 80)) - HAPPY_PER_HOUR * hours)
        pet["checked"] = now
        paid_until = float(pet.get("paid_until", now + DAY))
        due = 0 if now < paid_until else int((now - paid_until) // DAY) + 1
        unpaid = False
        for _ in range(min(due, 30)):
            if _spend_points(g, uid, _upkeep(price)):
                notes.append(f"💰 هزینهٔ روزانهٔ {name} شمارهٔ {pet_id}: {_fa(_upkeep(price))} امتیاز")
            else:
                pet["happiness"] = _clamp(pet["happiness"] - 15)
                if not unpaid:
                    notes.append(f"😢 برای نگهداری {name} امتیاز کافی نداشتی؛ خوشحالی‌اش کم شد.")
                    unpaid = True
            paid_until += DAY
        pet["paid_until"] = paid_until
        if pet["hunger"] == 0 and pet["happiness"] == 0:
            pet.setdefault("neglect_since", now)
            if now - float(pet["neglect_since"]) >= PET_RUNAWAY_HOURS * 3600:
                user_pets.pop(pet_id, None)
                notes.append(f"🐾 {name} به دلیل بی‌توجهی فرار کرد.")
        else:
            pet.pop("neglect_since", None)
    if user_pets:
        _active_pet_id(g, uid, user_pets)
    else:
        g.setdefault("active_pets", {}).pop(str(uid), None)
    if guid:
        db.save_feature_group(guid, g)
    return notes


def _pet_choice(g, uid, choice=None):
    user_pets = _user_pets(g, uid)
    if not user_pets:
        return None, None
    # وقتی چند پت وجود دارد، برای غذا/بازی/نوازش شماره باید صریح باشد.
    if choice is None and len(user_pets) > 1:
        return None, None
    pet_id = str(choice) if choice else _active_pet_id(g, uid, user_pets)
    return (pet_id, user_pets[pet_id]) if pet_id in user_pets else (None, None)


async def _pet_photo(ctx, pet, caption):
    try:
        await ctx.api.send_photo(ctx.guid, PET_IMAGES[int(pet["kind"])], caption=caption, reply_to=ctx.message_id)
    except Exception as exc:
        _LOG.debug("pet photo send failed, text fallback: %r", exc)
        await ctx.reply(caption)


async def _pet_shop(ctx):
    lines = ["🛒 فروشگاه پت‌ها", "هر تعداد پت بخواهی می‌توانی بخری؛ برای هرکدام هزینهٔ روزانه داری:"]
    for i, (name, price, emoji, _url, trait) in enumerate(PET_SHOP, 1):
        lines.append(f"{_fa(i)}. {emoji} {name} — {_fa(price)} امتیاز | روزانه {_fa(_upkeep(price))} امتیاز\nویژگی: {trait}")
    lines.append("\nخرید: خرید پت [شماره یا اسم]")
    await ctx.reply("\n".join(lines))
    return True


def _shop_index(choice):
    choice = utils.normalize(choice).strip()
    if choice.isdigit():
        n = int(choice)
        return n - 1 if 1 <= n <= len(PET_SHOP) else None
    for i, row in enumerate(PET_SHOP):
        if utils.normalize(row[0]) == choice:
            return i
    return None


async def _buy_pet(ctx, choice):
    g, uid, now = db.feature_group(ctx.guid), str(ctx.author), time.time()
    _pet_update(g, uid, now, ctx.guid)
    idx = _shop_index(choice)
    if idx is None:
        await ctx.reply("این پت در فروشگاه نیست. «فروشگاه پت» را بزن.")
        return True
    name, price, emoji, _url, trait = PET_SHOP[idx]
    if not _spend_points(g, uid, price):
        await ctx.reply(f"💸 امتیاز کافی نداری؛ قیمت {name}: {_fa(price)} امتیاز.")
        return True
    user_pets = _user_pets(g, uid)
    pet_id = str(max([int(x) for x in user_pets if str(x).isdigit()] or [0]) + 1)
    pet = {"kind": idx, "name": name, "hunger": 80, "happiness": 80, "bought_at": now,
           "checked": now, "paid_until": now + DAY, "last_play": 0, "last_pet": 0, "last_reaction": 0}
    user_pets[pet_id] = pet
    g.setdefault("active_pets", {}).setdefault(uid, pet_id)
    db.save_feature_group(ctx.guid, g)
    await _pet_photo(ctx, pet, f"🎉 {emoji} پت جدیدت: {name}\nشماره: {_fa(pet_id)}\nویژگی: {trait}\nهزینهٔ روزانه: {_fa(_upkeep(price))} امتیاز\nانتخاب: انتخاب پت {pet_id}")
    return True


async def _pet_status(ctx):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    notes = _pet_update(g, uid, time.time(), ctx.guid)
    user_pets = _user_pets(g, uid)
    if not user_pets:
        await ctx.reply("🐾 هنوز پت نداری. «فروشگاه پت» را بزن.")
        return True
    active = _active_pet_id(g, uid, user_pets)
    points = int((g.get("points") or {}).get(uid, 0))
    lines = [f"🐾 تعداد پت‌ها: {_fa(len(user_pets))} | پت فعال: {_fa(active)} | امتیاز: {_fa(points)}"]
    for pet_id, pet in user_pets.items():
        name, price, emoji = PET_SHOP[int(pet["kind"])][:3]
        mark = " ⭐ فعال" if pet_id == active else ""
        lines.append(f"\n{emoji} شمارهٔ {pet_id}: {name}{mark}\nگرسنگی: {_bar(pet['hunger'])} {_fa(pet['hunger'])}٪ | خوشحالی: {_bar(pet['happiness'])} {_fa(pet['happiness'])}٪\nهزینهٔ روزانه: {_fa(_upkeep(price))} امتیاز")
    lines += notes
    lines.append("\nانتخاب: انتخاب پت [شماره] | فروش: فروش پت [شماره]")
    await ctx.reply("\n".join(lines))
    return True


async def _show_pet_photo(ctx, pet_id=None):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    user_pets = _user_pets(g, uid)
    if not user_pets:
        await ctx.reply("🐾 هنوز پت نداری.")
        return True
    if pet_id is None and len(user_pets) > 1:
        await ctx.reply("شمارهٔ پت را مشخص کن: عکس پت [شماره]")
        return True
    pet_id, pet = _pet_choice(g, uid, pet_id)
    if not pet:
        await ctx.reply("شمارهٔ پت پیدا نشد.")
        return True
    name = PET_SHOP[int(pet["kind"])][0]
    await _pet_photo(ctx, pet, f"🐾 عکس پت شمارهٔ {pet_id}: {name}")
    return True


async def _select_pet(ctx, pet_id):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    _pet_update(g, uid, time.time(), ctx.guid)
    user_pets = _user_pets(g, uid)
    if str(pet_id) not in user_pets:
        await ctx.reply("شمارهٔ پت پیدا نشد. «پت من» را ببین.")
        return True
    g.setdefault("active_pets", {})[uid] = str(pet_id)
    db.save_feature_group(ctx.guid, g)
    pet = user_pets[str(pet_id)]
    await ctx.reply(f"⭐ پت فعال انتخاب شد: {PET_SHOP[int(pet['kind'])][2]} {pet['name']} (شمارهٔ {_fa(pet_id)})")
    return True


async def _sell_pet(ctx, pet_id=None):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    _pet_update(g, uid, time.time(), ctx.guid)
    user_pets = _user_pets(g, uid)
    if not user_pets:
        await ctx.reply("🐾 پت فروشی نداری.")
        return True
    if pet_id is None:
        if len(user_pets) != 1:
            await ctx.reply("شمارهٔ پت را مشخص کن: فروش پت [شماره]")
            return True
        pet_id = next(iter(user_pets))
    pet = user_pets.get(str(pet_id))
    if not pet:
        await ctx.reply("شمارهٔ پت پیدا نشد.")
        return True
    name, price, emoji = PET_SHOP[int(pet["kind"])][:3]
    refund = max(1, price * PET_SELL_PERCENT // 100)
    user_pets.pop(str(pet_id))
    pts = g.setdefault("points", {})
    pts[uid] = int(pts.get(uid, 0)) + refund
    if g.setdefault("active_pets", {}).get(uid) == str(pet_id):
        g["active_pets"].pop(uid, None)
        _active_pet_id(g, uid, user_pets)
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"🤝 {emoji} {name} فروخته شد؛ {_fa(refund)} امتیاز (۵۰٪ قیمت خرید) برگشت.")
    return True


async def _feed(ctx, pet_id=None):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    _pet_update(g, uid, time.time(), ctx.guid)
    pet_id, pet = _pet_choice(g, uid, pet_id)
    if not pet:
        await ctx.reply("🐾 پت نداری یا شماره اشتباه است. اگر چند پت داری، شماره را مشخص کن؛ مثلاً «غذا دادن ۲».")
        return True
    if pet["hunger"] >= 90:
        await ctx.reply(f"🍗 {pet['name']} سیر است.")
        return True
    if not _spend_points(g, uid, PET_FOOD_COST):
        await ctx.reply(f"💸 غذا {_fa(PET_FOOD_COST)} امتیاز است؛ موجودی کافی نداری.")
        return True
    pet["hunger"] = _clamp(pet["hunger"] + PET_FOOD_HUNGER)
    pet["happiness"] = _clamp(pet["happiness"] + 5)
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"🍗 {pet['name']} شمارهٔ {pet_id} غذا خورد! گرسنگی: {_fa(pet['hunger'])}٪")
    return True


async def _pet_action(ctx, kind, pet_id=None):
    g, uid, now = db.feature_group(ctx.guid), str(ctx.author), time.time()
    _pet_update(g, uid, now, ctx.guid)
    pet_id, pet = _pet_choice(g, uid, pet_id)
    if not pet:
        await ctx.reply("🐾 پت نداری یا شماره اشتباه است. اگر چند پت داری، شماره را مشخص کن؛ مثلاً «بازی با پت ۲».")
        return True
    if kind == "play":
        cooldown, gain, label = PET_PLAY_COOLDOWN, PET_PLAY_HAPPY, "بازی"
    else:
        cooldown, gain, label = PET_PET_COOLDOWN, PET_PET_HAPPY, "نوازش"
    key = "last_" + kind
    waited = now - float(pet.get(key, 0) or 0)
    if waited < cooldown:
        await ctx.reply(f"😴 {pet['name']} استراحت می‌خواهد؛ {_fa(max(1, math.ceil((cooldown-waited)/60)))} دقیقهٔ دیگر.")
        return True
    pet["happiness"] = _clamp(pet["happiness"] + gain)
    if kind == "play":
        pet["hunger"] = _clamp(pet["hunger"] - 5)
    pet[key] = now
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"💞 {label} با {pet['name']} شمارهٔ {pet_id} انجام شد! خوشحالی: {_fa(pet['happiness'])}٪")
    return True


async def _pet_reaction(ctx):
    text = (ctx.text or "").strip()
    if not text or len(text) < 2 or text.startswith(("/", "!", "خرید پت", "فروش پت", "غذا دادن", "بازی با پت", "نوازش پت")):
        return False
    g, uid, now = db.feature_group(ctx.guid), str(ctx.author), time.time()
    pet_id, pet = _pet_choice(g, uid, _active_pet_id(g, uid))
    if not pet or now - float(pet.get("last_reaction", 0) or 0) < PET_REACTION_COOLDOWN:
        return False
    kind = int(pet["kind"])
    name = pet.get("name") or PET_SHOP[kind][0]
    gender = g.setdefault("pet_gender", {}).get(uid)
    if kind == 1:
        if gender not in {"پسر", "دختر"}:
            last_ask = float(g.setdefault("pet_gender_prompt", {}).get(uid, 0) or 0)
            if now - last_ask > DAY:
                g["pet_gender_prompt"][uid] = now
                pet["last_reaction"] = now
                db.save_feature_group(ctx.guid, g)
                await ctx.reply("🐶 سگت می‌پرسد صاحبش پسر است یا دختر؟ بنویس: جنسیت من پسر / جنسیت من دختر")
            return False
        reply = f"🐶 هاپ! من سگِ {'آقا' if gender == 'پسر' else 'بانو'} هستم! 🐾"
    elif kind == 0:
        reply = f"🐱 میووو! {name} صدات را شنید!"
    elif kind == 5:
        reply = f"🦜 {name} می‌گه: {text[:45]}"
    elif kind == 2:
        reply = f"🐰 {name} جست‌وخیز کرد!"
    elif kind == 3:
        reply = f"🐥 جیک‌جیک! {name} اینجاست!"
    elif kind == 4:
        reply = f"🐠 {name} حباب فرستاد: بلب بلب!"
    elif kind == 6:
        reply = f"🐹 {name} روی چرخ دوید!"
    else:
        reply = f"🐢 {name} سرش را از لاک بیرون آورد!"
    pet["last_reaction"] = now
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(reply)
    return False


async def _fish(ctx):
    g = db.feature_group(ctx.guid)
    uid = str(ctx.author)
    now = time.time()
    last = g.setdefault("fish_last", {})
    waited = now - float(last.get(uid, 0) or 0)
    if waited < FISH_COOLDOWN:
        mins = max(1, math.ceil((FISH_COOLDOWN - waited) / 60))
        await ctx.reply(f"🎣 هنوز قلاب را جمع نکرده‌ای؛ {_fa(mins)} دقیقهٔ دیگر.")
        return True
    last[uid] = now
    roll = random.random()
    if roll < 0.50:
        await ctx.reply("🎣 هیچی نگرفتی. دفعهٔ بعد شانس بیشتری داری!")
    elif roll < 0.80:
        fish = g.setdefault("fish", {})
        fish[uid] = int(fish.get(uid, 0)) + 1
        await ctx.reply(f"🐟 یک ماهی گرفتی! ماهی‌های تو: {_fa(fish[uid])} (با «ماهی بده به پت [شماره]» به پتت بده)")
    elif roll < 0.95:
        amount = random.randint(5, 30)
        total = _add_points(g, uid, amount)
        await ctx.reply(f"💰 گنج پیدا کردی! {_fa(amount)} امتیاز. مجموع: {_fa(total)}")
    elif roll < 0.99:
        have = int((g.get("points") or {}).get(uid, 0))
        lost = min(5, have)
        if lost:
            _spend_points(g, uid, lost)
        await ctx.reply(f"🥾 یک کفش قدیمی گرفتی! {_fa(lost)} امتیاز از دست رفت.")
    else:
        total = _add_points(g, uid, 100)
        await ctx.reply(f"🌟 ماهی طلایی! ۱۰۰ امتیاز گرفتی. مجموع: {_fa(total)}")
    db.save_feature_group(ctx.guid, g)
    return True


async def _feed_fish(ctx, pet_id=None):
    g, uid = db.feature_group(ctx.guid), str(ctx.author)
    _pet_update(g, uid, time.time(), ctx.guid)
    pet_id, pet = _pet_choice(g, uid, pet_id)
    if not pet:
        await ctx.reply("🐾 پت نداری یا شماره اشتباه است. اگر چند پت داری، شماره را مشخص کن؛ مثلاً «ماهی بده به پت ۲».")
        return True
    fish = g.setdefault("fish", {})
    if int(fish.get(uid, 0)) < 1:
        await ctx.reply("🐟 ماهی نداری. اول «ماهی گیری» کن.")
        return True
    if pet["hunger"] >= 90:
        await ctx.reply(f"🍗 {pet['name']} سیر است.")
        return True
    fish[uid] = int(fish[uid]) - 1
    pet["hunger"] = _clamp(pet["hunger"] + PET_FISH_HUNGER)
    pet["happiness"] = _clamp(pet["happiness"] + 5)
    db.save_feature_group(ctx.guid, g)
    await ctx.reply(f"🐟 {pet['name']} شمارهٔ {pet_id} ماهی خورد! گرسنگی: {_fa(pet['hunger'])}٪")
    return True


async def handle(ctx) -> bool:
    if not getattr(ctx, "is_group", False) or not ctx.author or not ctx.guid:
        return False
    await _check_quiz(ctx)
    if await _give_points(ctx):
        return True
    text = (ctx.text or "").strip()
    if text == "میو":
        return await _meow(ctx)
    if text == "امتیاز من":
        return await _my_points(ctx)
    if text in ("جدول امتیاز", "جدول امتیازها"):
        return await _leaderboard(ctx)
    if text == "بونوس":
        return await _bonus(ctx)
    m_voice = VOICE_CMD.fullmatch(text)
    if m_voice:
        return await _voice(ctx, m_voice.group(1))
    if text.startswith(("فروشگاه پت", "خرید پت", "پت من", "پتم", "غذا دادن", "بازی با پت", "نوازش پت", "ماهی")):
        _LOG.info("pet/fish command chat=%s user=%s text=%s", ctx.guid, ctx.author, text)
    if text == "فروشگاه پت":
        return await _pet_shop(ctx)
    m = PET_BUY_CMD.fullmatch(text)
    if m:
        return await _buy_pet(ctx, m.group(1))
    if text in ("پت من", "پتم", "پت هام", "پت‌هام", "پت های من"):
        return await _pet_status(ctx)
    m = PET_SELL_CMD.fullmatch(text)
    if m:
        return await _sell_pet(ctx, m.group(1))
    m = PET_SELECT_CMD.fullmatch(text)
    if m:
        return await _select_pet(ctx, m.group(1))
    m = PET_IMAGE_CMD.fullmatch(text)
    if m:
        return await _show_pet_photo(ctx, m.group(1) or None)
    m = PET_ACTION_CMD.fullmatch(text)
    if m:
        action, pet_id = m.group(1), m.group(2) or None
        if action == "غذا دادن":
            return await _feed(ctx, pet_id)
        if action == "بازی با پت":
            return await _pet_action(ctx, "play", pet_id)
        return await _pet_action(ctx, "pet", pet_id)
    gender = re.fullmatch(r"جنسیت من\s+(پسر|دختر)", utils.normalize(text))
    if gender:
        g = db.feature_group(ctx.guid)
        g.setdefault("pet_gender", {})[str(ctx.author)] = gender.group(1)
        db.save_feature_group(ctx.guid, g)
        await ctx.reply("✅ جنسیت برای رفتار پت ثبت شد.")
        return True
    if text == "ماهی گیری":
        return await _fish(ctx)
    m = re.fullmatch(r"ماهی بده به پت(?:\s+(\d+))?", text)
    if m:
        return await _feed_fish(ctx, m.group(1))
    await _pet_reaction(ctx)
    return False


async def _send(api, guid, text):
    try:
        await api.send(guid, text)
    except Exception:
        pass


async def tick_once(api, guids, now=None):
    """کوییزهای خودکار را می‌فرستد و کوییزهای بی‌پاسخ را می‌بندد. خروجی: (تعداد فرستاده، تعداد بسته)."""
    now = time.time() if now is None else float(now)
    interval = max(1, int(getattr(config, "QUIZ_INTERVAL_MINUTES", 60))) * 60
    timeout = max(1, int(getattr(config, "QUIZ_TIMEOUT_MINUTES", 10))) * 60
    prize = int(getattr(config, "QUIZ_PRIZE", 50))
    posted = closed = 0
    for guid in guids:
        g = db.feature_group(str(guid))
        if not g.get("active") or g.get("manual_disabled") or g.get("left_at"):
            continue
        if not g.get("auto_quiz", True):
            continue
        quiz = g.get("quiz")
        if quiz:
            if now - float(quiz.get("started", 0)) >= timeout:
                g["quiz"] = None
                db.save_feature_group(guid, g)
                await _send(api, guid, f"⏰ کسی جواب نداد. جواب درست: {quiz['answers'][0]}")
                closed += 1
            continue
        if "last_quiz_at" not in g:
            g["last_quiz_at"] = now  # اولین بار: فقط زمان ثبت می‌شود و کوییزی همان لحظه فرستاده نمی‌شود
            db.save_feature_group(guid, g)
            continue
        if now - float(g.get("last_quiz_at") or 0) < interval:
            continue
        question, answers = _pick_question(g)
        g["quiz"] = {"q": question, "answers": list(answers), "started": now}
        g["last_quiz_at"] = now
        db.save_feature_group(guid, g)
        await _send(api, guid, f"🧠 کوییز! اولین نفری که جواب درست بدهد {_fa(prize)} امتیاز می‌گیرد.\n❓ {question}")
        posted += 1
    return posted, closed


async def loop(api, guids_fn, log=None):
    await asyncio.sleep(90)
    while True:
        try:
            await tick_once(api, await guids_fn())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if log is not None:
                log.warning("games loop failed: %s", exc)
        await asyncio.sleep(60)
