# هستهٔ typi3t (core)

هستهٔ بدون UI که صدا را می‌گیرد، متن می‌سازد و از طریق IPC در اختیار کلاینت‌ها می‌گذارد.

> وضعیت: **خالی** — فاز ۰ در حال شروع است.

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

## وظایف فاز ۰

1. ساخت بستهٔ `voicecore` و skeleton ماژول‌ها
2. پیاده‌سازی `protocol/` و validator
3. IPC server (named pipe / Unix socket)
4. CLI آزمایشی: WAV → متن
5. تست‌های contract و latency

جزئیات در [سند معماری](../docs/architecture.md) و [پروتکل v1](../protocol/v1/README.md).
