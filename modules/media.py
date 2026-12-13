# -*- coding: utf-8 -*-
"""
FBI — سیستم پخش موزیک Voice Chat

FFmpeg:
    تبدیل فایل به PCM 16bit / 48kHz / stereo

Voice Chat:
    RubPy voice_chat_player

نکته:
    Connection برگشتی از voice_chat_player توسط API نگه داشته می‌شود.
"""

import os
import glob
import difflib
import asyncio
import logging
import subprocess
import time
import uuid
import wave
import contextlib
import shutil

import config

from core import api as api_mod
from core import ranks, utils
from core.db import db
from core import web_search


log = logging.getLogger("fbi.media")

# resolved lazily in _require_ffmpeg()
FFMPEG_EXE: str | None = None


AUDIO_EXTS = (
    "mp3",
    "m4a",
    "ogg",
    "wav",
    "flac",
    "aac",
    "opus",
    "webm",
)


# ================================================================
# FFmpeg
# ================================================================

def _find_ffmpeg():
    # مسیر صریح config، مسیر پروژه و در نهایت PATH سیستم.
    configured = getattr(config, "FFMPEG_CANDIDATES", ())
    for path in configured:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    found = shutil.which("ffmpeg")
    return found


def _require_ffmpeg():
    global FFMPEG_EXE
    if FFMPEG_EXE and os.path.isfile(FFMPEG_EXE):
        return FFMPEG_EXE
    FFMPEG_EXE = _find_ffmpeg()
    if not FFMPEG_EXE:
        FFMPEG_EXE = config.first_existing_ffmpeg()
    if FFMPEG_EXE:
        log.info("[VoiceChat] FFmpeg found: %s", FFMPEG_EXE)
        return FFMPEG_EXE
    raise RuntimeError(
        "FFmpeg پیدا نشد.\n\n"
        "روی Railway فایل nixpacks.toml را چک کنید یا FBI_FFMPEG را ست کنید.\n"
        "مسیرهای معمول: /usr/bin/ffmpeg"
    )


# ================================================================
# Temp
# ================================================================

def _cleanup_old_temp():

    try:

        os.makedirs(
            config.TEMP_DIR,
            exist_ok=True,
        )

        now = time.time()

        for name in os.listdir(
            config.TEMP_DIR
        ):

            if not name.lower().endswith(
                ".wav"
            ):
                continue

            path = os.path.join(
                config.TEMP_DIR,
                name,
            )

            try:

                if (
                    now
                    - os.path.getmtime(path)
                    > 6 * 3600
                ):
                    os.remove(path)

            except OSError:
                pass

    except Exception:
        log.exception(
            "temp cleanup failed"
        )


# ================================================================
# Normalize
# ================================================================

def _normalize_audio(path):

    if not os.path.isfile(path):
        raise FileNotFoundError(path)

    ffmpeg = _require_ffmpeg()

    os.makedirs(
        config.TEMP_DIR,
        exist_ok=True,
    )

    _cleanup_old_temp()

    out = os.path.join(
        config.TEMP_DIR,
        (
            f"fbi_audio_"
            f"{int(time.time() * 1000)}_"
            f"{uuid.uuid4().hex[:8]}.wav"
        ),
    )

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        path,
        "-vn",
        "-map",
        "0:a:0",
        "-ac",
        "2",
        "-ar",
        "48000",
        "-c:a",
        "pcm_s16le",
        out,
    ]

    log.info(
        "[VoiceChat] تبدیل صوت: %s -> %s",
        path,
        out,
    )

    try:

        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )

    except subprocess.TimeoutExpired:

        raise RuntimeError(
            "تبدیل فایل صوتی با FFmpeg "
            "بیش از 120 ثانیه طول کشید."
        )

    except FileNotFoundError:

        raise RuntimeError(
            "FFmpeg اجرا نشد."
        )

    if proc.returncode != 0:

        try:
            if os.path.exists(out):
                os.remove(out)
        except OSError:
            pass

        detail = (
            proc.stderr or ""
        ).strip()

        raise RuntimeError(
            "FFmpeg نتوانست فایل صوتی را تبدیل کند:\n"
            + detail[-1200:]
        )

    if (
        not os.path.isfile(out)
        or os.path.getsize(out) < 128
    ):

        raise RuntimeError(
            "FFmpeg خروجی صوتی معتبر تولید نکرد."
        )

    return out


# ================================================================
# مدت WAV
# ================================================================

def _audio_duration(path):

    try:

        with contextlib.closing(
            wave.open(path, "rb")
        ) as wf:

            frames = wf.getnframes()
            rate = wf.getframerate()

            if rate:
                return frames / float(rate)

    except Exception as exc:

        log.warning(
            "[VoiceChat] duration read failed: %s",
            exc,
        )

    return 0.0


# ================================================================
# Voice info
# ================================================================

async def _active_voice_chat(ctx):
    try:
        return await ctx.api.active_voice_id(ctx.guid)
    except Exception:
        return None


# ================================================================
# Create voice
# ================================================================

async def _group_call_title(ctx):
    """Use the group title as the call name; fall back to FBI."""
    try:
        info = await ctx.api.group_info(ctx.guid)
        title = ((info or {}).get("group") or {}).get("group_title") or ""
        title = str(title).strip()
        if title and title not in ("گروه", "گروه نامشخص"):
            return title
    except Exception:
        pass
    try:
        g = ctx.g or {}
        title = str(g.get("title") or g.get("name") or "").strip()
        if title:
            return title
    except Exception:
        pass
    return "FBI"


async def _ensure_voice_chat(ctx):

    vid = await _active_voice_chat(ctx)

    if vid:
        return vid, False, None

    ok, result = await ctx.api.voice_create(
        ctx.guid,
        title=await _group_call_title(ctx),
    )

    if not ok:
        return None, False, result

    vid = None

    for obj in (
        result,
        api_mod._val(
            result,
            "data",
        ),
        api_mod._val(
            result,
            "update",
        ),
    ):

        if not obj:
            continue

        vid = (
            api_mod.deep(
                obj,
                "group_voice_chat_update",
                "voice_chat_id",
            )
            or api_mod.deep(
                obj,
                "voice_chat",
                "voice_chat_id",
            )
            or api_mod._val(
                obj,
                "voice_chat_id",
            )
        )

        if vid:
            break

    return (
        str(vid) if vid else None,
        True,
        result,
    )


# ================================================================
# Library
# ================================================================

def _library():

    os.makedirs(
        config.MUSIC_DIR,
        exist_ok=True,
    )

    files = []

    for ext in AUDIO_EXTS:

        files.extend(
            glob.glob(
                os.path.join(
                    config.MUSIC_DIR,
                    f"**/*.{ext}",
                ),
                recursive=True,
            )
        )

        files.extend(
            glob.glob(
                os.path.join(
                    config.MUSIC_DIR,
                    f"**/*.{ext.upper()}",
                ),
                recursive=True,
            )
        )

    return sorted(
        set(files)
    )


def _search(query):

    files = _library()

    if not files:
        return None, []

    names = {
        os.path.splitext(
            os.path.basename(f)
        )[0]: f
        for f in files
    }

    norm_query = utils.clean_key(
        query
    )

    exact = [
        path
        for name, path in names.items()
        if norm_query
        in utils.clean_key(name)
    ]

    if exact:
        return (
            exact[0],
            exact[:5],
        )

    close = difflib.get_close_matches(
        query,
        list(names),
        n=5,
        cutoff=0.4,
    )

    if close:

        return (
            names[close[0]],
            [
                names[c]
                for c in close
            ],
        )

    return None, []


# ================================================================
# Play
# ================================================================

async def _play_in_voice(
    ctx,
    path,
    title,
):

    if not os.path.isfile(path):

        await ctx.err(
            "فایل صوتی پیدا نشد."
        )

        return False

    vid, created, create_result = (
        await _ensure_voice_chat(ctx)
    )

    if not created and not vid:

        await ctx.err(
            "❌ ویس‌کال فعال نیست و ساخت آن هم موفق نشد.\n"
            "حساب اجراکننده باید دسترسی مدیریت ویس‌کال گروه را داشته باشد."
        )

        return False

    try:

        normalized = await asyncio.to_thread(
            _normalize_audio,
            path,
        )

    except Exception as exc:

        log.exception(
            "[VoiceChat] audio normalization failed"
        )

        await ctx.err(
            "❌ تبدیل فایل صوتی انجام نشد.\n\n"
            f"{exc}"
        )

        return False

    duration = await asyncio.to_thread(
        _audio_duration,
        normalized,
    )

    if duration <= 0:
        duration = 10.0

    keep_alive = (
        duration
        + 8.0
    )

    log.info(
        "[VoiceChat] کال آماده است | "
        "guid=%s | voice_id=%s | "
        "audio=%s | size=%s | duration=%.2fs",
        ctx.guid,
        vid,
        normalized,
        os.path.getsize(normalized),
        duration,
    )

    ok, result = await ctx.api.voice_play(
        ctx.guid,
        normalized,
        keep_alive=keep_alive,
    )

    if not ok:

        detail = (
            str(result)
            if result
            else "خطای نامشخص"
        )

        await ctx.err(
            "❌ اتصال ویس‌کال برقرار شد، "
            "اما voice_chat_player اجرا نشد.\n\n"
            f"خطای فنی: {detail}"
        )

        try:
            if os.path.exists(normalized):
                os.remove(normalized)
        except OSError:
            pass

        return False

    log.info(
        "[VoiceChat] پخش شروع شد | "
        "guid=%s | duration=%.2fs | keep_alive=%.2fs",
        ctx.guid,
        duration,
        keep_alive,
    )

    if created:

        await ctx.reply(
            f"🎙 ویس‌کال آماده شد و "
            f"پخش «{title}» شروع شد."
        )

    else:

        await ctx.reply(
            f"🎙 پخش «{title}» "
            f"داخل ویس‌کال شروع شد."
        )

    async def _cleanup_audio():

        try:

            await asyncio.sleep(
                keep_alive
            )

            if os.path.exists(
                normalized
            ):

                os.remove(
                    normalized
                )

                log.info(
                    "[VoiceChat] فایل موقت حذف شد: %s",
                    normalized,
                )

        except asyncio.CancelledError:

            pass

        except Exception:

            log.exception(
                "[VoiceChat] audio cleanup failed"
            )

    asyncio.create_task(
        _cleanup_audio()
    )

    return True


def _state(g):
    return g.setdefault("music_state", {
        "queue": [], "current": None, "current_path": None,
        "volume": 100, "speed": 1.0, "muted": False,
        "position": 0, "target": None, "recent": [], "repeat": False,
    })


def _item_path(item):
    if isinstance(item, dict):
        return item.get("path")
    return item


def _item_title(item):
    if isinstance(item, dict):
        return item.get("title") or os.path.splitext(os.path.basename(item.get("path") or ""))[0]
    return os.path.splitext(os.path.basename(str(item)))[0]


async def _online_download(ctx, query):
    try:
        results = await web_search.search(query, 6)
    except Exception as e:
        await ctx.err(f"❌ جست‌وجوی موزیک انجام نشد: {e}")
        return None, []
    if not results:
        await ctx.err("❌ نتیجه‌ای برای این آهنگ پیدا نشد.")
        return None, []
    try:
        path = await web_search.download_audio(results[0]["url"], config.MUSIC_DIR)
    except Exception as e:
        await ctx.err(f"❌ دانلود آهنگ انجام نشد: {e}")
        return None, results
    return path, results


async def play_path(ctx, path, title=None, add_to_queue=False):
    title = title or os.path.splitext(os.path.basename(path))[0]
    g = ctx.g
    m = _state(g)
    item = {"path": os.path.abspath(path), "title": title}
    if add_to_queue:
        m["queue"].append(item)
        db.save("groups")
        return True
    ok = await _play_in_voice(ctx, path, title)
    if ok:
        old = m.get("current_path")
        if old and old != path:
            m.setdefault("recent", []).append({"path": old, "title": m.get("current") or _item_title(old)})
            m["recent"] = m["recent"][-50:]
        m["current"] = title
        m["current_path"] = os.path.abspath(path)
        db.save("groups")
    return ok



def _extract_call_slug(text: str):
    """Extract the slug from Soroush Plus meet/call links or a bare slug."""
    import re

    raw = (text or "").strip()
    if not raw:
        return None

    # Soroush Plus meeting links use /meet/<slug>; some valid slugs are short.
    patterns = (
        r"(?:https?://)?(?:www\.)?splus\.ir/meet/([A-Za-z0-9_-]{6,64})",
        r"(?:https?://)?[^\s/]+/(?:meet|call|groupcall|group_call|voice|voicecall)/([A-Za-z0-9_-]{6,64})",
        r"[?&](?:slug|call_id|id)=([A-Za-z0-9_-]{6,64})",
    )
    for pattern in patterns:
        match = re.search(pattern, raw, re.I)
        if match:
            return match.group(1).rstrip(".,);]")

    if re.fullmatch(r"[A-Za-z0-9_-]{6,64}", raw):
        return raw
    return None


async def handle(ctx) -> bool:
    text = ctx.text or ""

    # Join from a shared meeting link or by replying to FBI's call announcement.
    try:
        slug = _extract_call_slug(ctx.raw_text or text)
        vs = (ctx.g or {}).get("voice_state") or {}
        announce_mid = str(vs.get("last_announce_mid") or "")
        reply_mid = str(getattr(ctx, "reply_id", None) or "")
        replying_to_announce = bool(announce_mid and reply_mid and announce_mid == reply_mid)

        if not slug and replying_to_announce:
            slug = _extract_call_slug(vs.get("last_link") or "")

        join_requested = bool(slug or replying_to_announce)
        if join_requested:
            if not slug and not await _active_voice_chat(ctx):
                await ctx.err("لینک یا کال فعالی برای جوین پیدا نکردم.")
                return True

            if slug:
                ok, info = await ctx.api.voice_join_by_slug(ctx.guid, slug)
            else:
                ok, info = await ctx.api.voice_join(ctx.guid)

            if ok:
                try:
                    voice_state = ctx.g.setdefault("voice_state", {})
                    voice_state["active"] = True
                    if slug:
                        voice_state["slug"] = str(slug)
                        voice_state["last_link"] = (ctx.raw_text or text).strip()
                    db.save("groups")
                except Exception as state_exc:
                    log.debug("could not persist joined call state: %s", state_exc)
                await ctx.ok("به کال جوین شدم. 🎙")
            else:
                detail = str(info) if info else "علت مشخص نیست."
                log.warning("voice join rejected chat=%s slug=%s: %s", ctx.guid, slug, detail)
                await ctx.err("جوین به کال ناموفق بود.\n" + detail[:700])
            return True
    except Exception as exc:
        log.exception("call-link join handler failed chat=%s", getattr(ctx, "guid", None))
        try:
            await ctx.err("پردازش لینک کال با خطا روبه‌رو شد: " + str(exc)[:500])
        except Exception:
            pass
        return True

    if text in (
        "لیست اهنگ",
        "لیست آهنگ",
        "لیست موزیک",
    ):

        files = _library()

        if not files:

            await ctx.err(
                "کتابخانه‌ی آهنگ خالی است. "
                "فایل‌های صوتی را در پوشه‌ی "
                f"«{config.MUSIC_DIR}» بگذارید."
            )

            return True

        names = [
            os.path.splitext(
                os.path.basename(f)
            )[0]
            for f in files
        ]

        chunk, page, total = (
            utils.paginate(
                names,
                1,
            )
        )

        await ctx.reply(
            f"🎵 آهنگ‌های موجود "
            f"({utils.fa_digits(len(names))}):\n\n"
            + "\n".join(
                f"• {n}"
                for n in chunk
            )
        )

        return True

    if text == "کال":

        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و مالک است.")
            return True

        call_link = ""
        try:
            call_link = (ctx.api._voice_links or {}).get(str(ctx.guid), "") or ""
        except Exception:
            call_link = ""

        vid, created, create_result = await _ensure_voice_chat(ctx)

        # Prefer the call's own join link from API after create.
        try:
            call_link = (ctx.api._voice_links or {}).get(str(ctx.guid), "") or call_link
        except Exception:
            pass
        if not call_link and isinstance(create_result, dict):
            call_link = str(create_result.get("link") or "")

        if not vid:
            msg = "نتونستم کال بسازم"
            if call_link:
                msg += f"\nلینک کال:\n{call_link}"
            else:
                # Still try to surface any active-call link the API may know.
                try:
                    existing = await ctx.api.active_voice_id(ctx.guid)
                    if existing:
                        call_link = (ctx.api._voice_links or {}).get(str(ctx.guid), "") or ""
                        if call_link:
                            msg += f"\nلینک کال:\n{call_link}"
                except Exception:
                    pass
            sent = await ctx.reply(msg)
            try:
                mid = getattr(sent, "message_id", None) or getattr(sent, "id", None)
                if mid:
                    vs = ctx.g.setdefault("voice_state", {})
                    vs["last_announce_mid"] = str(mid)
                    vs["last_link"] = call_link or ""
                    db.save("groups")
            except Exception:
                pass
            return True

        # Join LiveKit so the bot is actually in the call.
        try:
            await ctx.api.voice_join(ctx.guid)
        except Exception:
            pass

        if created:
            msg = "🎙 کال گروه ساخته شد و فعال است.\n"
        else:
            msg = "🎙 کال گروه از قبل فعال بود.\n"
        msg += f"نام کال: {await _group_call_title(ctx)}\n"
        if call_link:
            msg += f"لینک کال:\n{call_link}"
        else:
            msg += "برای پیوستن به کال، وارد گروه شده و روی نوار ویس‌چت بالای صفحه بزنید."

        sent = await ctx.reply(msg)
        try:
            mid = getattr(sent, "message_id", None) or getattr(sent, "id", None)
            vs = ctx.g.setdefault("voice_state", {})
            vs["active"] = True
            if mid:
                vs["last_announce_mid"] = str(mid)
            if call_link:
                vs["last_link"] = call_link
            db.save("groups")
        except Exception:
            pass
        return True

    if text in ("لفت", "لفت کال", "خروج از کال", "قطع کال"):
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و مالک است.")
            return True

        vid = await ctx.api.active_voice_id(ctx.guid)
        ok, res = await ctx.api.voice_discard(ctx.guid, vid)
        try:
            vs = ctx.g.setdefault("voice_state", {})
            vs["active"] = False
            db.save("groups")
        except Exception:
            pass
        if not ok:
            await ctx.err("خروج از کال ناموفق بود.")
        else:
            await ctx.ok("از کال لفت دادم. 📴")
        return True

    if text in ("توقف", "قطع پخش", "توقف پخش", "قطع موزیک", "استاپ آهنگ", "استاپ موزیک", "پایان پخش"):

        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و مالک است.")
            return True

        vid = await ctx.api.active_voice_id(ctx.guid)
        ok, res = await ctx.api.voice_discard(ctx.guid, vid)

        if not ok:
            await ctx.err("قطع پخش ناموفق بود.")
        else:
            await ctx.ok("پخش موزیک متوقف و ویس‌چت قطع شد. 🔇")

        return True

    if text in ("لیست اعضای کال", "اعضای کال", "لیست کال"):
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("این دستور فقط برای ادمین ویژه و مالک است.")
            return True
        vid = await ctx.api.active_voice_id(ctx.guid)
        if not vid:
            await ctx.err("کال فعالی در این گروه نیست.")
            return True
        try:
            parts = await ctx.api.voice_participants(ctx.guid, vid)
        except Exception as exc:
            await ctx.err(f"دریافت اعضای کال ناموفق بود: {type(exc).__name__}")
            return True
        if not parts:
            await ctx.reply("🎙 کسی داخل کال نیست یا لیست اعضا از سرور نیامد.")
            return True
        lines = [f"🎙 اعضای کال ({len(parts)} نفر):", ""]
        for i, p in enumerate(parts, 1):
            uid = p.get("id") or "?"
            name = p.get("name") or uid
            mute = "🔇" if p.get("muted") else "🔊"
            # ID on its own line so it is easy to copy for commands.
            lines.append(f"{i}. {mute} {name}")
            lines.append(f"`{uid}`")
        await ctx.reply("\n".join(lines))
        return True

    if text == "دانلود" or text.startswith("دانلود "):
        if ctx.rank < ranks.SPECIAL:
            await ctx.err("فقط ادمین ویژه و مالک."); return True
        query = text[6:].strip()
        path = None
        if ctx.reply_id and not query:
            path = await ctx.api.download_message_file(ctx.guid, ctx.reply_id, config.MUSIC_DIR)
        elif query:
            path, _ = _search(query)
        if path and os.path.isfile(path):
            await ctx.ok(f"فایل آماده شد: {os.path.basename(path)}")
        else:
            await ctx.err("فایل قابل دانلود/پیدا کردن نیست. روی فایل صوتی ریپلای کنید یا نام آن را بنویسید.")
        return True

    if text.startswith("فایل"):
        query = text[4:].strip()
        if not query:
            await ctx.err("نام یا شماره فایل را بنویسید."); return True
        path, _ = _search(query)
        if path and os.path.isfile(path):
            await ctx.api.send_music(ctx.guid, path, os.path.basename(path), ctx.message_id)
        else:
            await ctx.err("فایل پیدا نشد.")
        return True

    if not (
        text == "پخش"
        or text.startswith("پخش ")
    ):
        return False

    if (
        ctx.rank == ranks.USER
        and ctx.disabled("پخش")
    ):

        await ctx.err(
            "این دستور برای کاربران عادی غیرفعال است."
        )

        return True

    query = text[4:].strip()

    if not query and ctx.reply_id:

        local_path = (
            await ctx.api.download_message_file(
                ctx.guid,
                ctx.reply_id,
                config.TEMP_DIR,
            )
        )

        if not local_path:

            await ctx.err(
                "فایل ریپلای‌شده قابل دانلود نیست؛ "
                "روی یک ویس/موزیک معتبر ریپلای کنید."
            )

            return True

        await play_path(ctx, local_path, "فایل ریپلای‌شده")

        return True

    if not query:

        await ctx.err(
            "نام آهنگ را بنویسید یا روی یک ویس/موزیک ریپلای بزنید.\n"
            "مثال: پخش آهنگ من"
        )

        return True

    path, matches = _search(query)
    online_results = []
    if not path:
        path, online_results = await _online_download(ctx, query)
        if not path:
            return True
        matches = [path]

    name = os.path.splitext(
        os.path.basename(path)
    )[0]

    try:

        requester = await ctx.target_link(
            ctx.author
        )

        caption = (
            f"🎵 {name}\n"
            f"▶️ درخواست: {requester}"
        )

        res = await ctx.api.send_music(
            ctx.guid,
            path,
            caption,
            ctx.message_id,
        )

        if res is None:

            log.warning(
                "send_music failed for %s",
                path,
            )

    except Exception:

        log.exception(
            "send_music failed"
        )

    state = _state(ctx.g)
    active = await ctx.api.active_voice_id(ctx.guid)
    if active and state.get("current_path") and os.path.abspath(path) != os.path.abspath(state.get("current_path")):
        state["queue"].append({"path": os.path.abspath(path), "title": name})
        db.save("groups")
        await ctx.ok(f"🎵 «{name}» به پلی‌لیست اضافه شد. برای پخش آن: بعدی")
    else:
        await play_path(ctx, path, name, add_to_queue=False)

    if len(matches) > 1:

        others = "\n".join(
            f"• {os.path.splitext(os.path.basename(m))[0]}"
            for m in matches[1:]
        )

        await ctx.reply(
            f"🔎 نتایج مشابه دیگر:\n"
            f"{others}"
        )

    try:

        db.bump(
            ctx.guid,
            ctx.author,
            "media",
        )

    except Exception:

        log.exception(
            "media db bump failed"
        )

    return True
