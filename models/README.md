# مدل‌های محلی

مدل‌های ASR/TTS در این پوشه قرار می‌گیرند و **در گیت نگه‌داری نمی‌شوند** (به `.gitignore` نگاه کن).

- هر مدل باید manifest با SHA-256، مجوز و حداقل منابع داشته باشد.
- دانلود باید resumable و قابل‌بررسی باشد.
- نسخهٔ اندروید ممکن است مدل کوچک‌تری دریافت کند.

## پوشه‌ها

| مسیر | مدل | مجوز | حجم |
| --- | --- | --- | --- |
| `models/shenava/` | Shenava Koochik (NeMo CTC) — پیش‌فرض | — | ~۴۵۸MB |
| `models/tinyasr/` | tinyasr `en-fa` (فارسی + انگلیسی) — اختیاری | **GPL-3.0** | ~۳۸MB |

`models/tinyasr/` را با `scripts/get-tinyasr.ps1` بگیر (شامل `tinyasr.dll`، `en-fa.tzf`،
`silero_vad.onnx`). چون GPL-3.0 است، به‌طور پیش‌فرض داخل نصب‌کننده بسته‌بندی نمی‌شود؛
برای بیلد با آن از `build.ps1 -TinyAsrDir .\models\tinyasr` استفاده کن.

مدیریت مدل‌ها در `core/voicecore/models/` پیاده‌سازی می‌شود.
