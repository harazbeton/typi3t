# هستهٔ typi3t (core)

هستهٔ بدون UI که صدا را می‌گیرد، متن می‌سازد و از طریق IPC در اختیار کلاینت‌ها می‌گذارد.

> وضعیت: **فاز ۰ در حال اجرا** — اسکلت، پروتکل، پردازش WAV، CLI و پل WebSocket آماده‌اند.

## پیاده‌شده

- `audio/` — خواندن WAV، تبدیل به PCM16 mono 16kHz، downmix و resample
- `text/` — نرمال‌سازی فارسی (ی/ک عربی، اعداد، فاصله، علائم)
- `asr/` — رابط `Transcriber`، بک‌اند `fake`، آداپتر `shenava` و بک‌اند اختیاری `tinyasr` (ctypes)
- `protocol/` — پیام‌های v1، کدهای خطا و اعتبارسنجی JSON Schema (jsonschema)
- `session.py` — نشست دیکتهٔ batch و محدودیت صدا
- `bench.py` — سنجش تأخیر (p50/p95) با ترنسیشن واقعی
- `server/ipc.py` — پل WebSocket محلی با توکن و بررسی Origin
- `cli.py` — `transcribe`، `serve` و `bench`

## ماژول‌های برنامه‌ریزی‌شده

```text
core/voicecore/
├─ audio/       # capture, pre-roll, VAD, device management
├─ asr/         # router, streaming, batch, local, cloud
├─ llm/         # gateway + fallback (الگو از پروژهٔ مرجع)
├─ tts/         # piper / api
├─ live/        # realtime duplex
├─ text/        # normalize, punctuation, ITN, commands
├─ config/      # schema, migration, secrets (keychain)
├─ models/      # manifest, download, integrity
├─ protocol/    # v1 messages + validation
└─ server/      # IPC server, sessions, auth
```

## قواعد

- هیچ HTML، پنجره یا tray در هسته نیست.
- هیچ کد وابسته به پلتفرم برای تزریق متن در هسته نیست؛ تزریق سمت کلاینت است.
- هر قابلیت جدید اول در پروتکل تعریف می‌شود.
- APIهای عمومی پایدار می‌مانند تا تست‌های contract نشکنند.

## باقی‌ماندهٔ فاز ۰

1. ترابری named pipe (ویندوز) و Unix socket (مک/لینوکس)
2. تست latency خودکار در CI با WAVهای ثابت
3. بهبود دقت Shenava (نمونهٔ «ضربج» → «ضربدر») و آداپتر ITN

جزئیات در [سند معماری](../docs/architecture.md) و [پروتکل v1](../protocol/v1/README.md).
