# FBI CONTROL — Android

Native Android (Jetpack Compose) client for the FBI SPLUS management bot.

## Included

- Dark FBI-style Android UI.
- One-time owner login code requested in the bot private chat with `کد اپ`.
- Owner dashboard and registered group list.
- Add group by ID (the bot must already know the group and have verified the owner's identity).
- Group locks, ban/unban/warn, admin list actions, forbidden-word list and speaker phrase controls.
- Three leaderboards: game points, most talkative users, and busiest groups.
- HTTPS API requests; no local database or media/log storage. Session token is held in memory while the app is running.

## Backend

The server API is implemented in the repository root file `mobile_api.py` and registered by `webpanel.py`. It stores OTP/session hashes in the existing PostgreSQL `users` collection; group stats and speaker data continue using the existing PostgreSQL/MySQL-backed collections. Each API request re-checks creator or verified group-owner access.

Endpoints:

- `POST /api/mobile/auth/verify`
- `POST /api/mobile/auth/logout`
- `GET /api/mobile/dashboard`
- `POST /api/mobile/groups`
- `GET /api/mobile/groups/{guid}`
- `POST /api/mobile/groups/{guid}/locks`
- `POST /api/mobile/groups/{guid}/manage`

OTP codes expire after five minutes and are single-use. App sessions expire after 12 hours. The public server URL must use HTTPS and point to the running FBI SPLUS web-panel service.

## Build APK

Open this directory in Android Studio with JDK 17 and Android SDK 35. Or run:

    gradle :app:assembleDebug --no-daemon

A GitHub Actions workflow at `.github/workflows/android-apk.yml` builds the debug APK and publishes it as the `FBI-CONTROL-debug` workflow artifact when the Android app files change. This repository source has not yet been confirmed by a completed Android build, so check the workflow result before installing.

## Important notes

- No APK is attached to this commit until the Android build workflow completes successfully.
- Group additions are accepted only for groups already registered in the bot database with verified ownership; the API does not trust a typed group ID by itself.
- Profile avatar URLs are displayed only if they already exist in the bot's user metadata. The current bot database does not guarantee that every user's profile photo is available.
