# FBI SPLUS — فقط دو دیتابیس

## اتصال‌های موردنیاز
در Railway فقط این دو متغیر را در سرویس ربات تنظیم کن:
- `FBI_POSTGRES_URL` — اتصال PostgreSQL
- `FBI_MYSQL_URL` — اتصال MySQL

## تقسیم داده‌ها
- PostgreSQL: `groups`, `users`, `learn`, `backups`, `ai_memory`, `campaign`
- MySQL: `stats`, `history`
- `logs`: فقط حافظه موقت RAM؛ هیچ‌وقت در دیتابیس یا فایل ذخیره نمی‌شود.
- عکس‌ها و رسانه‌ها: آرشیو دائمی نمی‌شوند؛ فایل‌های لازم برای پردازش موقت هستند.

MongoDB و Redis دیگر لازم نیستند و وابستگی‌هایشان حذف شده است.
