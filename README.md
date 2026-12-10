# typi3t

**تایپ صوتی در هر جا.** یک هستهٔ صوتی محلی (local voice core) + کلاینت‌های نازک برای ویندوز، اندروید و وب.

> وضعیت: **فاز ۱ در حال اجرا** — هسته، پروتکل v1، CLI و کلاینت بومی ویندوز کار می‌کنند؛ پوستهٔ Tauri و overlay هنوز شروع نشده‌اند.

---

## ایده

به‌جای یک اپ مستقل دیگر، typi3t یک **هستهٔ مشترک** می‌سازد که هر جا نشانگر (caret) هست، صدا را به متن تبدیل می‌کند و همان‌جا تایپ می‌کند:

- **ویندوز:** دکمهٔ شناور + دیکته در Notepad، مرورگر، VS Code و …
- **اندروید:** صفحه‌کلید صوتی (IME) + حباب شناور
- **وب:** افزونهٔ مرورگر برای فیلدهای متنی
- **وب دمو:** رابط Flask برای آزمایش pipeline

هسته هیچ UI ندارد؛ کلاینت‌ها UI، ضبط صدا و تزریق متن (text injection) را انجام می‌دهند.

---

## اصول

1. **Core/UI separation** — هسته فقط IPC و pipeline.
2. **Dictation ≠ Assistant** — دیکته بدون LLM؛ دستیار جداگانه.
3. **Focus-safe** — پنجرهٔ شناور هرگز فوکوس برنامهٔ مقصد را نمی‌دزدد.
4. **Local-first** — مسیر پیش‌فرض محلی؛ ابر فقط با انتخاب کاربر.
5. **No silent rewrite** — متن کاربر بدون اجازه بازنویسی نمی‌شود.
6. **Protocol first** — هر قابلیت اول در پروتکل، بعد در کلاینت‌ها.

---

## مستندات

- [معماری کامل](docs/architecture.md) — مؤلفه‌ها، پروتکل v1، امنیت، ریسک‌ها و نقشهٔ راه
- [پروتکل v1](protocol/v1/README.md)
- [تصمیمات معماری (ADR)](docs/decisions/README.md)

---

## ساختار مخزن

```text
typi3t/
├─ docs/
│  ├─ architecture.md        # سند مرجع معماری
│  └─ decisions/             # ADRها
├─ protocol/
│  └─ v1/                    # قرارداد IPC (JSON Schema + نمونه‌ها)
├─ core/
│  └─ voicecore/             # هستهٔ بدون UI (Python)
├─ clients/
│  ├─ windows-tauri/
│  ├─ android-ime/
│  ├─ browser-ext/
│  └─ web-demo/
├─ tests/                    # contract / latency / e2e
├─ notes/                    # لاگ تصمیم‌ها و کارهای باقی‌مانده
└─ README.md
```

پوشه‌های `core/` و `clients/` فعلاً فقط مستندات برنامه‌ریزی دارند.

---

## نقشهٔ راه

| فاز | خروجی | وضعیت |
|-----|-------|-------|
| ۰ | بازآرایی، پروتکل v1، daemon بدون UI | ✅ تمام |
| ۱ | MVP ویندوز (overlay + دیکته batch) | 🔄 در حال اجرا |
| ۲ | streaming + نتیجهٔ جزئی + پروفایل per-app | ⬜ |
| ۳ | اندروید (IME + bubble) | ⬜ |
| ۴ | افزونهٔ مرورگر | ⬜ |
| ۵ | سخت‌سازی، امضا، انتشار | ⬜ |

جزئیات و معیار پذیرش هر فاز در [سند معماری](docs/architecture.md) آمده است.

---

## پیش‌نیازهای توسعه (برای فازهای بعد)

- Python 3.12+
- Node.js 20+ (برای کلاینت‌های وب/Tauri)
- Rust + Tauri (برای ویندوز)
- Android Studio + Kotlin (برای IME اندروید)

در فاز ۰ فقط پایتون برای daemon و تست‌های contract لازم است.

---

## شروع سریع (فاز ۰)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
```

دیکتهٔ یک فایل WAV با بک‌اند آزمایشی:

```powershell
python -m voicecore transcribe path\to\audio.wav --backend fake --text "سلام، این یک تست است." --json
```

اجرای پل محلی WebSocket (فاز ۰):

```powershell
python -m voicecore serve --backend fake --token test
```

برای بک‌اند محلی Shenava:

```powershell
pip install -e ".[server,asr]"
python -m voicecore transcribe path\to\audio.wav --backend shenava --model-dir path\to\shenava
```

> بک‌اند `fake` فقط برای تست دودی است؛ برای دیکتهٔ واقعی از `shenava` یا آداپتر ابری (فاز ۲) استفاده می‌شود.

### سنجش تأخیر (latency)

```powershell
python -m voicecore bench path\to\audio.wav --backend shenava --model-dir path\to\shenava --iterations 3 --json
```

اندازه‌گیری روی CPU (بدون GPU، warmup=1، مدل Shenava Koochik):

| مدت صدا | p50 | p95 | RTF تقریبی |
|---------|-----|-----|------------|
| ۳٫۵ ثانیه | ۱۳۱۰ms | ۱۴۴۲ms | ۰٫۳۷ |
| ۴٫۸ ثانیه | ۱۰۱۸ms | ۱۱۶۷ms | ۰٫۲۱ |

> اعداد به سخت‌افزار وابسته‌اند؛ فقط برای ثبت مبنای فاز ۰ هستند.

### کلاینت ویندوز (فاز ۱)

```powershell
pip install -e "clients\windows[ui]"
python -m voicecore serve --port 8765 --token test --backend shenava --model-dir path\to\shenava
python -m typi3t_client --config path\to\client.json run
```

- هات‌کی پیش‌فرض `ctrl+alt+space` در حالت **push-to-talk** (نگه دار = ضبط، رها کن = پایان) و تزریق با `SendInput`.
- **streaming پیش‌فرض روشن است:** متن در سکوت‌های کوتاه حین حرف‌زدن تایپ می‌شود؛ `run --no-stream` خاموشش می‌کند.
- **پیش‌نمایش زنده در overlay:** هر ۱٫۵s آخرین ۴s گفتار دوباره رونویسی و در overlay نشان داده می‌شود (بدون تایپ)؛ `run --no-preview` خاموشش می‌کند.
- حالت جایگزین: `run --mode toggle`.
- overlay همیشه‌بالا وضعیت ضبط و سطح صدا را نشان می‌دهد؛ tray اختیاری است.
- **پس‌پردازش فارسی روشن است:** اعداد گفتاری → رقم و «می/نمی» جدا → چسبیده (`serve --no-fa-post` خاموشش می‌کند).
- میکروفن پایدار: `python -m typi3t_client devices` و `python -m typi3t_client probe --save`.
- خروج: `ctrl+alt+shift+q` یا منوی tray.
- عیب‌یابی: `python -m typi3t_client selftest`
- بسته‌بندی: `clients/windows/packaging/build.ps1 -Installer` (PyInstaller onedir + Inno Setup per-user)
- جزئیات: [clients/windows/README.md](clients/windows/README.md)

---

## رابطه با `persian-voice-conversation`

- typi3t یک **پروژهٔ مستقل** با ریپوی جداگانه است.
- پروژهٔ [persian-voice-conversation](https://github.com/harazbeton/persian-voice-conversation) به‌عنوان **پیاده‌سازی مرجع و آزمایشگاه** باقی می‌ماند.
- typi3t از صفر شروع می‌کند و هیچ وابستگی کدی به آن ندارد؛ فقط تجربه و الگوهایش را مبنا می‌گیرد.
- بهبودهای آیندهٔ آن پروژه در صورت نیاز به‌صورت انتخابی منتقل می‌شوند، نه ادغام خودکار.

---

## امنیت

- ضبط بدون نشانگر بصری ممنوع.
- صدا/متن پیش‌فرض ذخیره نمی‌شود.
- تزریق در فیلدهای رمز، secure desktop و صفحهٔ قفل ممنوع است.
- کلیدهای API فقط در keychain سیستم‌عامل.
- IPC محلی با توکن و محدود به کاربر جاری.

---

## مجوز

مجوز پروژه هنوز انتخاب نشده است (ADR-008). تا آن زمان، همهٔ حقوق محفوظ است.
