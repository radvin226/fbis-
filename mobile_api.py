"""Secure native Android API for FBI SPLUS. All persistent state uses existing PostgreSQL/MySQL collections."""
from __future__ import annotations

import logging
import re
import secrets
import time
from types import SimpleNamespace

from aiohttp import web

import webpanel as panel
from core import ranks, subscription, utils
from core.context import Ctx
from core.db import db

log = logging.getLogger("fbi.mobile")
LOGIN_ATTEMPTS: dict[str, list[float]] = {}


def _hash(value: str) -> str:
    return panel._token_hash(value)


def issue_code(uid: str) -> str:
    uid = str(uid or "")
    if not uid or (not subscription.is_sudo(uid) and not panel.owned_groups(uid)):
        raise PermissionError("فقط سازنده یا مالک تأییدشدهٔ گروه اجازهٔ ورود دارد.")
    user = db.user(uid)
    now = time.time()
    previous = float((user.get("mobile_login") or {}).get("last_issued") or 0)
    if now - previous < 30:
        raise RuntimeError("برای دریافت کد جدید، ۳۰ ثانیه صبر کنید.")
    code = "%06d" % secrets.randbelow(1000000)
    user["mobile_login"] = {
        "code_hash": _hash(code), "expires_at": now + 300,
        "last_issued": now, "attempts": 0,
    }
    db.save("users")
    return code


def handle_private(ctx) -> bool:
    if str(ctx.text or "").strip() not in {"کد اپ", "کد ورود اپ", "کد برنامه"}:
        return False
    try:
        code = issue_code(str(ctx.author or ""))
        ctx.reply("🔐 کد ورود FBI CONTROL:\n\n`%s`\n\n⏳ اعتبار: ۵ دقیقه\n⚠️ این کد را فقط داخل اپ خودت وارد کن." % code, reply=False)
    except Exception as exc:
        ctx.reply("❌ دریافت کد انجام نشد: %s" % str(exc), reply=False)
    return True


def _auth(request):
    header = str(request.headers.get("Authorization") or "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    if not 32 <= len(token) <= 200:
        return None
    digest, now = _hash(token), time.time()
    for uid, user in db.data.get("users", {}).items():
        session = user.get("mobile_session") or {}
        if float(session.get("expires_at") or 0) <= now:
            continue
        if secrets.compare_digest(str(session.get("token_hash") or ""), digest):
            if str(session.get("owner") or "") != str(uid):
                return None
            if not subscription.is_sudo(str(uid)) and not panel.owned_groups(str(uid)):
                return None
            return str(uid)
    return None


def _groups(uid):
    if subscription.is_sudo(uid):
        return [(str(gid), g) for gid, g in db.data.get("groups", {}).items() if isinstance(g, dict)]
    return panel.owned_groups(uid)


def _group(uid, guid):
    guid = str(guid or "")
    if not re.fullmatch(r"-?\d{1,40}", guid):
        return None
    group = db.data.get("groups", {}).get(guid)
    if not isinstance(group, dict):
        return None
    if not subscription.is_sudo(uid) and panel._real_owner(group) != str(uid):
        return None
    return guid, group


async def verify(request):
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "درخواست نامعتبر است."}, status=400)
    code = str(payload.get("code") or "").strip()
    if not re.fullmatch(r"\d{6}", code):
        return web.json_response({"error": "کد باید ۶ رقم باشد."}, status=400)
    ip, now = str(request.remote or "unknown"), time.time()
    recent = [t for t in LOGIN_ATTEMPTS.get(ip, []) if now - t < 600]
    if len(recent) >= 12:
        LOGIN_ATTEMPTS[ip] = recent
        return web.json_response({"error": "تلاش بیش از حد؛ بعداً دوباره امتحان کنید."}, status=429)
    recent.append(now)
    LOGIN_ATTEMPTS[ip] = recent
    # Reload the authoritative PostgreSQL users document before OTP lookup.
    # The bot command and HTTP handler can run in different workers/processes;
    # an in-memory users snapshot would otherwise reject a freshly issued code.
    try:
        latest_users = db._load_postgres("users")
        if not isinstance(latest_users, dict):
            raise RuntimeError("users document is not a dictionary")
        db.data["users"] = latest_users
    except Exception:
        log.exception("OTP verification could not refresh users from PostgreSQL")
        return web.json_response({"error": "خواندن اطلاعات ورود از دیتابیس ناموفق بود؛ چند لحظه بعد دوباره تلاش کنید."}, status=503)

    digest, found = _hash(code), None
    for uid, user in db.data.get("users", {}).items():
        challenge = user.get("mobile_login") or {}
        if float(challenge.get("expires_at") or 0) <= now or int(challenge.get("attempts") or 0) >= 5:
            continue
        if secrets.compare_digest(str(challenge.get("code_hash") or ""), digest):
            found = (str(uid), user)
            break
    if not found:
        return web.json_response({"error": "کد اشتباه یا منقضی شده است."}, status=401)
    uid, user = found
    if not subscription.is_sudo(uid) and not panel.owned_groups(uid):
        user.pop("mobile_login", None)
        db.save("users")
        return web.json_response({"error": "دسترسی مالک تأیید نشد."}, status=403)
    user.pop("mobile_login", None)
    token = secrets.token_urlsafe(48)
    user["mobile_session"] = {
        "owner": uid, "token_hash": _hash(token),
        "expires_at": now + 12 * 3600, "issued_at": now,
    }
    db.save("users")
    return web.json_response({"ok": True, "token": token, "expires_in": 43200})


async def dashboard(request):
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر یا منقضی شده است."}, status=401)
    groups, allowed = [], set()
    for guid, _ in _groups(uid):
        allowed.add(guid)
        g = db.feature_group(guid)
        rows = db.data.get("stats", {}).get(guid, {}) or {}
        total = sum(int(v.get("total") or 0) for v in rows.values() if isinstance(v, dict))
        groups.append({
            "id": guid, "name": str(g.get("title") or g.get("name") or ("گروه " + guid))[:100],
            "members": int(g.get("member_count") or 0), "messages": total,
            "active": bool(g.get("active")),
        })
    groups.sort(key=lambda x: x["messages"], reverse=True)
    messages_by_user, points_by_user = {}, {}
    for guid in allowed:
        for user_id, stat in (db.data.get("stats", {}).get(guid) or {}).items():
            if isinstance(stat, dict):
                messages_by_user[str(user_id)] = messages_by_user.get(str(user_id), 0) + int(stat.get("total") or 0)
        points = db.feature_group(guid).get("points") or {}
        for user_id, points_value in points.items():
            points_by_user[str(user_id)] = points_by_user.get(str(user_id), 0) + int(points_value or 0)
    def rank_rows(source):
        result = []
        for user_id, score in sorted(source.items(), key=lambda x: x[1], reverse=True)[:50]:
            profile = db.data.get("users", {}).get(user_id) or {}
            result.append({
                "id": user_id,
                "name": str(profile.get("full_name") or profile.get("name") or profile.get("first_name") or ("کاربر " + user_id))[:80],
                "avatar": str(profile.get("avatar_url") or profile.get("profile_photo_url") or profile.get("photo_url") or ""),
                "score": score, "group": "مجموع گروه‌های مجاز",
            })
        return result
    return web.json_response({"ok": True, "owner_id": uid,
                              "creator_access": bool(str(uid) == "56597421" and subscription.is_sudo(str(uid))),
                              "groups": groups,
                              "leaderboard": rank_rows(points_by_user),
                              "top_chatters": rank_rows(messages_by_user),
                              "group_leaderboard": groups[:20]})


async def add_group(request):
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر است."}, status=401)
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "JSON نامعتبر است."}, status=400)
    guid = str(data.get("group_id") or "").strip()
    if not _group(uid, guid):
        return web.json_response({"error": "گروه پیدا نشد یا مالکیت زندهٔ شما تأیید نشده است."}, status=403)
    return web.json_response({"ok": True, "group_id": guid})


async def group_detail(request):
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر است."}, status=401)
    item = _group(uid, request.match_info.get("guid"))
    if not item:
        return web.json_response({"error": "به این گروه دسترسی ندارید."}, status=403)
    guid, _ = item
    g, learn = db.feature_group(guid), db.learn(guid)
    stats = db.data.get("stats", {}).get(guid, {}) or {}
    speaker = [{"word": str(k), "answers": v if isinstance(v, list) else [str(v)]}
               for k, v in list(learn.items())[:300]]
    return web.json_response({
        "ok": True, "id": guid, "name": str(g.get("title") or g.get("name") or guid),
        "members": int(g.get("member_count") or 0),
        "locks": {str(k): bool(v) for k, v in (g.get("locks") or {}).items()},
        "bio_link_mute": bool(g.get("bio_link_mute", True)),
        "admins": [str(x) for x in g.get("admins", [])],
        "banned": [str(x) for x in g.get("block", [])],
        "muted": [str(x) for x in (g.get("mute") or {}).keys()],
        "warned": [str(x) for x in (g.get("warns") or {}).keys()],
        "bad_words": list(g.get("bad_words") or []), "speaker": speaker,
        "member_messages": sum(int(v.get("total") or 0) for v in stats.values() if isinstance(v, dict)),
    })


async def group_locks(request):
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر است."}, status=401)
    item = _group(uid, request.match_info.get("guid"))
    if not item:
        return web.json_response({"error": "به این گروه دسترسی ندارید."}, status=403)
    guid, group = item
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "JSON نامعتبر است."}, status=400)
    key = str(data.get("lock") or "")
    enabled = bool(data.get("enabled"))
    if key == "bio_link_mute":
        group["bio_link_mute"] = enabled
        db.save("groups")
        return web.json_response({"ok": True, "lock": key, "enabled": enabled})
    allowed = {"link", "forward", "username", "hyperlink", "badword", "photo", "video",
               "voice", "file", "sticker", "english", "phone", "tag", "join", "leave", "game", "music"}
    if key not in allowed:
        return web.json_response({"error": "نوع قفل مجاز نیست."}, status=400)
    group.setdefault("locks", {})[key] = enabled
    db.save("groups")
    return web.json_response({"ok": True, "lock": key, "enabled": group["locks"][key]})


async def group_manage(request):
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر است."}, status=401)
    item = _group(uid, request.match_info.get("guid"))
    if not item:
        return web.json_response({"error": "به این گروه دسترسی ندارید."}, status=403)
    guid, group = item
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "JSON نامعتبر است."}, status=400)
    action, value = str(data.get("action") or ""), str(data.get("value") or "").strip()
    if not value or len(value) > 300:
        return web.json_response({"error": "مقدار ورودی معتبر نیست."}, status=400)
    if action in {"ban", "unban", "warn", "add_admin", "remove_admin"}:
        if not re.fullmatch(r"-?\d{1,32}", value) or value in {guid, str(panel._ME_GUID)}:
            return web.json_response({"error": "شناسهٔ کاربر معتبر نیست."}, status=400)
        try:
            ctx = Ctx(panel._CLIENT, panel._API,
                SimpleNamespace(object_guid=guid, author_guid=uid, message_id="", text="",
                                 is_group=True, is_private=False, is_channel=False), panel._ME_GUID)
            ctx.g, ctx.rank = group, ranks.OWNER
            if action in {"ban", "warn", "add_admin"}:
                protection = await ctx.protection_reason(value)
                if protection:
                    return web.json_response({"error": protection}, status=403)
            if action == "ban":
                await panel._API.ban(guid, value)
            elif action == "unban":
                await panel._API.unban(guid, value)
                try:
                    await panel._API.add_member(guid, value)
                except Exception:
                    pass
            elif action == "warn":
                warns = group.setdefault("warns", {})
                count = int(warns.get(value, 0) or 0) + 1
                maximum = max(1, int(group.get("max_warn") or 5))
                warns[value] = count
                if count >= maximum:
                    warns.pop(value, None)
                    await panel._API.ban(guid, value)
            elif action == "add_admin":
                await panel._API.set_admin(guid, value, access="full")
                if value not in group.setdefault("admins", []):
                    group["admins"].append(value)
                if value not in group.setdefault("full_admins", []):
                    group["full_admins"].append(value)
            else:
                await panel._API.unset_admin(guid, value)
                group["admins"] = [str(x) for x in group.get("admins", []) if str(x) != value]
                group["full_admins"] = [str(x) for x in group.get("full_admins", []) if str(x) != value]
            db.save("groups")
            return web.json_response({"ok": True})
        except Exception as exc:
            log.exception("mobile moderation failed group=%s action=%s", guid, action)
            return web.json_response({"error": "عملیات ناموفق بود: " + type(exc).__name__}, status=502)
    if action in {"add_badword", "remove_badword"}:
        items = group.setdefault("bad_words", [])
        if action == "add_badword":
            if value.casefold() not in [str(x).casefold() for x in items]:
                items.append(value)
        else:
            group["bad_words"] = [x for x in items if str(x).casefold() != value.casefold()]
        db.save("groups")
        return web.json_response({"ok": True})
    if action in {"speaker_add", "speaker_remove"}:
        parts = value.split("|", 1)
        word = parts[0].strip()
        if not word:
            return web.json_response({"error": "کلمه سخنگو خالی است."}, status=400)
        learn = db.learn(guid)
        if action == "speaker_add":
            answer = parts[1].strip() if len(parts) > 1 else ""
            if not answer:
                return web.json_response({"error": "قالب افزودن سخنگو: کلمه|پاسخ"}, status=400)
            answers = learn.setdefault(utils.normalize(word), [])
            if answer not in answers:
                answers.append(answer)
        else:
            learn.pop(utils.normalize(word), None)
        db.save("learn")
        return web.json_response({"ok": True})
    return web.json_response({"error": "عملیات ناشناخته است."}, status=400)



async def creator_command(request):
    """Run an existing private creator command through the bot's real dispatcher."""
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر یا منقضی شده است."}, status=401)
    if uid != "56597421" or not subscription.is_sudo(uid):
        return web.json_response({"error": "این بخش فقط برای سازندهٔ اصلی FBI فعال است."}, status=403)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "درخواست JSON معتبر نیست."}, status=400)
    command = str(payload.get("command") or "").strip()
    if not command or len(command) > 1500:
        return web.json_response({"error": "دستور خالی یا بیش از حد طولانی است."}, status=400)
    normalized = utils.normalize(command)
    allowed = (
        normalized == "/owner"
        or normalized in {"لغو اشتراک", "تبلیغات", "تبلیغات لغو", "لغو تبلیغات",
                          "لیست ادمین", "لیست ویژه", "مقامم", "زیرپرچم من",
                          "لغو زیرپرچم", "لیست زیرپرچم", "فعال سازی سراسری",
                          "عضویت مالکان", "وضعیت عضویت مالکان", "لغو",
                          "پیوی", "گروه", "هردو"}
        or bool(re.fullmatch(r"(?:تمدید اشتراک|لغو اشتراک|هدیه اشتراک تکی)\s+-?\d{1,40}", normalized))
        or bool(re.fullmatch(r"هدیه اشتراک سراسری\s+\d{1,4}", normalized))
        or bool(re.fullmatch(r"هدیه اشتراک تکی\s+-?\d{1,40}\s+\d{1,4}", normalized))
        or bool(re.fullmatch(r"اطلاع\s?رسانی\s+.{1,1400}", command, re.S))
        or bool(re.fullmatch(r"برکناری\s+-?\d{1,40}", normalized))
        or bool(re.fullmatch(r"\d{1,4}", normalized))
    )
    if not allowed:
        return web.json_response({"error": "این دستور در پنل سازنده مجاز نیست."}, status=400)
    if panel._DISPATCH is None:
        return web.json_response({"error": "مسیریاب اصلی ربات در دسترس نیست."}, status=503)
    fake_message = SimpleNamespace(
        chat_id=uid, sender_id=uid, id="", message_id="",
        raw_text=command, text=command, is_group=False,
        is_private=True, is_channel=False, is_me=False, out=False,
    )
    try:
        await panel._DISPATCH(fake_message, internal=True)
        return web.json_response({"ok": True, "message": "دستور اجرا شد؛ پاسخ و نتیجه در پیوی FBI ارسال می‌شود."})
    except Exception as exc:
        log.exception("creator desktop command failed")
        return web.json_response({"error": "اجرای دستور ناموفق بود: " + type(exc).__name__}, status=502)


async def creator_broadcast(request):
    """Text-only creator advertisement broadcast from the desktop control panel."""
    uid = _auth(request)
    if not uid:
        return web.json_response({"error": "نشست نامعتبر یا منقضی شده است."}, status=401)
    if uid != "56597421" or not subscription.is_sudo(uid):
        return web.json_response({"error": "این بخش فقط برای سازندهٔ اصلی FBI فعال است."}, status=403)
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"error": "درخواست JSON معتبر نیست."}, status=400)
    message = str(payload.get("message") or "").strip()[:3000]
    target = str(payload.get("target") or "both")
    if not message or target not in {"users", "groups", "both"}:
        return web.json_response({"error": "متن یا مقصد تبلیغ معتبر نیست."}, status=400)
    users = [str(x) for x in db.data.get("users", {})
             if str(x).lstrip("-").isdigit() and not subscription.is_sudo(str(x))
             and str(x) != str(panel._ME_GUID)]
    groups = [str(gid) for gid, group in db.data.get("groups", {}).items()
              if group.get("active") and not group.get("manual_disabled")]
    sent_users = sent_groups = failed = 0
    body = "📢 تبلیغات FBI\n\n" + message
    if target in {"users", "both"}:
        for recipient in dict.fromkeys(users):
            try:
                if await panel._API.send(recipient, body) is not None:
                    sent_users += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
    if target in {"groups", "both"}:
        for recipient in groups:
            try:
                if await panel._API.send(recipient, body) is not None:
                    sent_groups += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
    return web.json_response({"ok": True, "sent_users": sent_users,
                              "sent_groups": sent_groups, "failed": failed})


async def logout(request):
    uid = _auth(request)
    if uid:
        db.data.get("users", {}).get(uid, {}).pop("mobile_session", None)
        db.save("users")
    return web.json_response({"ok": True})


def register_routes(app):
    app.router.add_post("/api/mobile/auth/verify", verify)
    app.router.add_post("/api/mobile/auth/logout", logout)
    app.router.add_post("/api/mobile/creator/command", creator_command)
    app.router.add_post("/api/mobile/creator/broadcast", creator_broadcast)
    app.router.add_get("/api/mobile/dashboard", dashboard)
    app.router.add_post("/api/mobile/groups", add_group)
    app.router.add_get("/api/mobile/groups/{guid}", group_detail)
    app.router.add_post("/api/mobile/groups/{guid}/locks", group_locks)
    app.router.add_post("/api/mobile/groups/{guid}/manage", group_manage)
