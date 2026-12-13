# راه‌اندازی Ollama خصوصی برای FBI SPLUS روی Railway

این اتصال اختیاری است. اگر `FBI_OLLAMA_URL` خالی باشد یا سرویس مدل پاسخ ندهد، FBI به سخنگوی داخلی قبلی برمی‌گردد و از کار نمی‌افتد.

## معماری

- سرویس FBI همان سرویس فعلی باقی می‌ماند.
- یک سرویس جداگانه با ایمیج رسمی `ollama/ollama` در همان پروژه Railway اجرا می‌شود.
- ارتباط فقط از شبکهٔ خصوصی Railway است؛ برای Ollama دامنهٔ عمومی نسازید.
- فایل وزن‌های مدل روی Volume سرویس Ollama در مسیر `/root/.ollama` می‌ماند.
- تاریخچهٔ گفت‌وگوهای AI که خطاب مستقیم به FBI هستند، در مجموعهٔ `ai_memory` دیتابیس PostgreSQL بات نگهداری می‌شود؛ لاگ‌های عملیاتی در فایل ذخیره نمی‌شوند.

## ساخت سرویس Ollama

1. در همان Railway Project یک Service جدید اضافه کنید و Docker Image را روی `ollama/ollama:0.32.5` قرار دهید.
2. یک Volume برای این سرویس در مسیر `/root/.ollama` متصل کنید. بدون Volume مدل بعد از راه‌اندازی مجدد دوباره دانلود می‌شود.
3. دامنهٔ عمومی برای سرویس Ollama ایجاد نکنید.
4. متغیرهای زیر را روی سرویس Ollama تنظیم کنید:

```env
OLLAMA_HOST=[::]:11434
OLLAMA_NO_CLOUD=1
OLLAMA_KEEP_ALIVE=5m
OLLAMA_CONTEXT_LENGTH=4096
OLLAMA_NUM_PARALLEL=1
OLLAMA_MAX_LOADED_MODELS=1
PORT=11434
```

5. سرویس را Deploy کنید. فرمان اجرا باید `ollama serve` باشد.
6. از Shell همان سرویس، مدل کوچک را دریافت کنید:

```bash
ollama pull qwen3:0.6b
```

مدل‌های بزرگ‌تر روی CPU ممکن است بسیار کند یا باعث کمبود RAM شوند. Railway برای این معماری GPU ارائه نمی‌کند؛ مدل 0.6B برای شروع انتخاب کم‌مصرف‌تری است؛ اگر RAM کافی داشتی می‌توانی مدل را به 1.7B ارتقا بدهی. نسخهٔ 1.7B حدود 1.4 گیگابایت وزن دانلودی دارد و حافظهٔ بیشتری هنگام اجرا مصرف می‌کند.

## اتصال سرویس FBI

در Variables سرویس FBI این مقدارها را اضافه کنید. اگر نام سرویس Ollama را چیز دیگری گذاشتید، دامنهٔ خصوصی همان سرویس را جایگزین کنید:

```env
FBI_OLLAMA_URL=http://ollama.railway.internal:11434
FBI_OLLAMA_MODEL=qwen3:0.6b
FBI_OLLAMA_TIMEOUT=35
FBI_OLLAMA_MEMORY=1
```

سرویس FBI و Ollama باید در یک Railway Project و در شبکهٔ خصوصی قابل دسترسی باشند. آدرس خصوصی دقیق را از بخش Networking سرویس Ollama بردارید؛ آن را حدس نزنید.

## رفتار بات

- مدل فقط وقتی پاسخ می‌دهد که کاربر FBI را مستقیم خطاب کند یا به پیام FBI ریپلای بزند.
- تنظیمات گروه `speaker` و `ai_chat` همچنان رعایت می‌شوند.
- اگر مدل خاموش، در دسترس‌نباشد یا Timeout شود، پاسخ‌گویی قانون‌محور قبلی اجرا می‌شود.
- حافظه فقط مکالمه‌های AI خطاب‌شده را نگه می‌دارد و حداکثر ۵ رفت‌وبرگشت برای هر کاربر در هر گروه ذخیره می‌کند.
- برای خاموش کردن حافظه، `FBI_OLLAMA_MEMORY=0` بگذارید.
- برای خاموش کردن کامل AI محلی، `FBI_OLLAMA_URL` را خالی کنید.

## هزینه و منابع

Ollama رایگان و متن‌باز است، اما CPU، RAM و Volume در Railway رایگانِ نامحدود نیستند. اجرای مدل روی Railway با CPU انجام می‌شود و ممکن است هزینهٔ جداگانه داشته باشد. پیش از Deploy، مصرف منابع و اعتبار باقی‌ماندهٔ Railway را بررسی کنید. اگر RAM کافی نباشد، مدل ممکن است OOM شود یا پاسخ ندهد.

منابع:
- Railway Ollama deployment guide: https://railway.com/deploy/ollama--ollama-railway
- Ollama configuration FAQ: https://github.com/ollama/ollama/blob/main/docs/faq.mdx
