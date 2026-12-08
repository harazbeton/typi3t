# لاگ typi3t

## ۲۰۲۶-۱۲-۰۸ — آغاز پروژه

### انجام‌شده

- ریپوی مستقل `typi3t` ساخته شد: <https://github.com/harazbeton/typi3t>
- سند معماری از پروژهٔ مرجع منتقل و برای typi3t بازنویسی شد (`docs/architecture.md`).
- اسکلت پروژه ساخته شد: `core/`، `clients/`، `protocol/v1/`، `tests/`، `docs/decisions/`.
- `README.md`، `.gitignore`، `.editorconfig` و قالب ADR اضافه شد.
- commit اولیه: `dc79721`

### تصمیم‌ها

- **typi3t از `persian-voice-conversation` مستقل است.** آن پروژه به‌عنوان پیاده‌سازی مرجع و آزمایشگاه باقی می‌ماند.
- رابطهٔ دو پروژه: انتقال انتخابی بهبودها، بدون ادغام خودکار.
- معماری: هستهٔ بدون UI + کلاینت‌های نازک (ویندوز، اندروید IME، افزونهٔ مرورگر، وب دمو).
- تزریق متن سمت کلاینت است، نه هسته.
- دیکته (dictation) از دستیار (assistant) جدا است؛ LLM در دیکته پیش‌فرض خاموش.
- پیشنهاد اولیه: هسته Python، ویندوز Tauri، IPC محلی، رازها در keychain.

### کارهای باقی‌مانده

- [ ] نهایی‌کردن ADR-001 تا ADR-008 در `docs/decisions/`
- [ ] فاز ۰: ساخت بستهٔ `voicecore` و skeleton ماژول‌ها
- [ ] پروتکل v1: JSON Schema + نمونه‌های contract
- [ ] IPC server (named pipe / Unix socket)
- [ ] CLI آزمایشی: WAV → متن
- [ ] تست‌های contract و latency
- [ ] انتخاب مجوز پروژه (ADR-008)

### پرسش‌های باز

- مدل streaming فارسی: محلی، ابری، یا ترکیبی؟
- روش پیش‌فرض تزریق در ویندوز: `SendInput` یا کلیپ‌بورد؟
- آیا مدل‌ها در بستهٔ نصب باشند یا اولین اجرا دانلود شوند؟

---

## ۲۰۲۶-۱۲-۰۸ — فاز ۰ آغاز شد

### تصمیم‌های نهایی‌شده

- ADR-001: هسته Python 3.12+ به‌صورت sidecar.
- ADR-002: named pipe در ویندوز، Unix socket در مک/لینوکس، WebSocket loopback برای مرورگر.
- ADR-003: ASR ترکیبی (batch محلی برای MVP، streaming پشت رابط مشترک).
- ADR-004: کلاینت ویندوز Tauri 2 + helper Rust.
- ADR-005: UIA + SendInput، fallback کلیپ‌بورد، مسدودسازی فیلد حساس.
- ADR-006: رازها فقط در keychain سیستم‌عامل.

### پیاده‌شده

- `pyproject.toml` و پکیج `voicecore`
- پروتکل v1: پیام‌ها، validator، `control.schema.json`، `errors.json` و نمونه‌ها
- خواندن WAV، downmix و resample به 16kHz mono
- نرمال‌سازی فارسی
- بک‌اند `fake` و آداپتر `shenava`
- session دیکتهٔ batch
- پل WebSocket محلی با توکن و بررسی Origin
- CLI: `transcribe` و `serve`
- ۲۶ تست (contract، WAV، متن، session، CLI، IPC) — همه پاس

### باقی‌مانده

- [ ] named pipe / Unix socket
- [ ] اعتبارسنجی رسمی JSON Schema
- [ ] تست latency با WAVهای ثابت
- [ ] اتصال Shenava به مدل واقعی و اندازه‌گیری
- [ ] انتخاب مجوز (ADR-008)

### دستورهای تأیید

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
python -m unittest discover -s tests -v
python -m voicecore transcribe path\to\audio.wav --backend fake --json
```

---

## ۲۰۲۶-۱۲-۰۸ — تکمیل باقی‌ماندهٔ فاز ۰

### اضافه‌شده

- اعتبارسنجی رسمی پیام‌ها با `jsonschema` (Draft 2020-12) و پیش‌بارگذاری validator در شروع سرور.
- `voicecore/bench.py` و دستور `bench`: اندازه‌گیری p50/p95/min/max با warmup.
- تست‌های `test_schema.py` و `test_bench.py` — مجموع تست‌ها: ۳۱، همه پاس.

### اندازه‌گیری واقعی Shenava (CPU)

| مدت صدا | p50 | p95 | RTF |
|---------|-----|-----|-----|
| ۳٫۵۳s | ۱۳۱۰ms | ۱۴۴۲ms | ۰٫۳۷ |
| ۴٫۸۴s | ۱۰۱۸ms | ۱۱۶۷ms | ۰٫۲۱ |

- رونویسی درست: «سلام این یک آزمایش صدا است».
- خطای شناخته‌شده: «ضربدر» به «ضربج» تبدیل شد — نیاز به آداپتر ITN/اصلاح واژگان.

### باقی‌مانده (منتقل به فاز ۱)

- [ ] named pipe (ویندوز) / Unix socket (مک و لینوکس)
- [ ] تست latency خودکار در CI با WAVهای ثابت
- [ ] آداپتر ITN فارسی برای اصلاح خروجی ASR

### دستورهای تأیید

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m voicecore bench audio.wav --backend shenava --model-dir path\to\shenava --iterations 3
```
