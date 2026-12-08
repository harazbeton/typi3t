# پروتکل typi3t — نسخهٔ ۱

وضعیت: **پیاده‌سازی‌شده در پایتون (فاز ۰)** — `control.schema.json` با `jsonschema` به‌صورت رسمی اعتبارسنجی می‌شود؛ ترابری named pipe در فاز ۱ اضافه می‌شود.

این پوشه قرارداد ارتباط کلاینت‌ها با هسته را نگه می‌دارد. مرجع توضیحی کامل، بخش ۶ سند معماری است:

- [معماری — پروتکل v1](../../docs/architecture.md)

## اصول

- کنترل: پیام‌های **JSON**
- صدا: فریم‌های **binary** (PCM16 LE, 16kHz, mono, 20ms)
- هر نشست `session_id` دارد
- هر utterance یک `segment` و هر نتیجهٔ جزئی یک `revision` دارد
- `partial` قابل‌حذف است؛ `final` تضمین‌شده است
- نسخه در همهٔ پیام‌ها: `"v": 1`

## خانوادهٔ پیام‌ها

| خانواده | نمونه |
|---------|-------|
| Handshake | `hello`, `hello.ok` |
| Session | `session.start`, `session.stop`, `cancel` |
| ASR | `partial`, `final`, `error` |
| Injection | `inject.report` |
| Assistant | `assistant.ask`, `answer.text`, `answer.audio` |
| RPC | `config.get`, `config.patch`, `models.list`, `models.install`, `health.check` |

## فایل‌ها

```text
v1/
├─ control.schema.json      # JSON Schema پیام‌های کنترلی
├─ errors.json              # کدهای خطا و retryable
├─ audio-frame.md           # (برنامه‌ریزی‌شده) ساختار فریم binary
└─ examples/                # نمونه‌های معتبر برای تست contract
```

## قواعد سازگاری

- تغییرات افزایشی (افزودن فیلد اختیاری) در v1 مجاز است.
- تغییر ناسازگار → `v2` و مسیر جدید.
- کلاینت باید فیلدهای ناشناخته را نادیده بگیرد.
