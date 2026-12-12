# FBI SPLUS — چهار دیتابیس

## مسیر ذخیره‌سازی
- PostgreSQL: groups, users
- MySQL: stats, history
- MongoDB: learn, backups, ai_memory, campaign
- Redis: logs

## راه‌اندازی
در Railway چهار سرویس PostgreSQL، MySQL، MongoDB و Redis بساز.
در متغیرهای سرویس ربات این URLهای اتصال داخلی را به متغیرهای زیر متصل کن:
- FBI_POSTGRES_URL
- FBI_MYSQL_URL
- FBI_MONGODB_URL
- FBI_REDIS_URL

کد برای سازگاری، DATABASE_URL را هم به‌عنوان fallback برای PostgreSQL می‌پذیرد.
نام‌های MYSQL_URL، MONGO_URL/MONGODB_URL و REDIS_URL نیز fallback هستند.

## مهاجرت داده‌های قدیمی
این commit مسیر ذخیره‌سازی را تقسیم می‌کند؛ خودش داده‌های دیتابیس قبلی را منتقل نمی‌کند.
برای مهاجرت، LEGACY_DATABASE_URL را موقتاً روی URL دیتابیس قبلی تنظیم کن و اجرا کن:
python tools/migrate_legacy_postgres.py

این اسکریپت فقط از جدول قدیمی می‌خواند و چیزی را در دیتابیس قدیمی حذف نمی‌کند.
اگر دیتابیس قدیمی به دلیل پرشدن Volume بالا نمی‌آید، ابتدا باید آن را از مسیر امن بازیابی کرد.
تا زمان تأیید صحت انتقال، دیتابیس و Volume قبلی را حذف نکن.

## توجه به Redis
اگر persistence برای Redis فعال نباشد، لاگ‌ها ممکن است بعد از restart پاک شوند.
اطلاعات حیاتی گروه‌ها و کاربران در PostgreSQL نگهداری می‌شود.
