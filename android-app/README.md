# FBI CONTROL — Android

Native Android (Jetpack Compose) client for the FBI SPLUS owner-control panel.

## Current status

This is the first Android UI milestone:
- Dark FBI-style login screen for a one-time bot-issued code.
- Dashboard shell, owned-groups list, add-group dialog, group controls and leaderboard UI.
- HTTPS-only API client; bearer token is kept in app memory and cleared on logout.
- No local database, avatar cache, logs, or uploaded media are stored by this app.

**Important:** the Android client is not yet production-connected. Its /api/mobile/... endpoints must be implemented in the FBI SPLUS server before login and management can work. No APK has been built or runtime-tested yet.

## Build

Open the android-app directory in Android Studio (JDK 17, Android SDK 35), then build:

    gradle :app:assembleDebug

The debug APK is normally produced at app/build/outputs/apk/debug/app-debug.apk.

## API contract expected by this client

- POST /api/mobile/auth/verify — JSON {code: value}, returns {token: value}.
- GET /api/mobile/dashboard — Bearer token; returns groups[] and leaderboard[].
- POST /api/mobile/groups — JSON {group_id: value}; server must verify that the authenticated owner is the live/verified group owner.
- GET /api/mobile/groups/{id} — returns group metadata and locks.
- POST /api/mobile/groups/{id}/locks — JSON {lock: link, enabled: true}.
- POST /api/mobile/groups/{id}/manage — allowlisted moderation/list/speaker actions only.

The server must issue short-lived, single-use OTPs only to verified owners/creators, hash OTPs at rest, rate-limit verification, and authorize every group request independently. Never trust a group ID supplied by the Android client without checking ownership on the server.
