# کلاینت ویندوز typi3t

کلاینت بومی ویندوز برای فاز ۱: هات‌کی سراسری، ضبط میکروفن، ارسال به هسته، تزریق متن با `SendInput` و **overlay شیشه‌ای وضعیت**.

> وضعیت: **MVP کارکننده** — مسیر کامل میکروفن → Shenava → تزریق + overlay/tray تست شده است.

## نصب

```powershell
cd C:\path\to\typi3t
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
pip install -e "clients\windows[ui]"   # [ui] فقط برای tray لازم است
```

## پیکربندی

فایل پیش‌فرض: `%APPDATA%\typi3t\client.json`

```powershell
python -m typi3t_client config --init     # ساخت فایل پیش‌فرض
python -m typi3t_client config            # نمایش مقدارها
```

```json
{
  "host": "127.0.0.1",
  "port": 8765,
  "token": "test",
  "hotkey": "ctrl+alt+space",
  "language": "fa",
  "sample_rate": 16000,
  "device": null,
  "inject_method": "sendinput",
  "max_seconds": 120.0,
  "show_partial": false
}
```

> گزینه‌های `--config` باید **قبل** از نام دستور بیایند: `python -m typi3t_client --config path run`

## اجرا

۱. هسته را بالا بیاور (یک ترمینال جدا):

```powershell
python -m voicecore serve --port 8765 --token test --backend shenava --model-dir "C:\path\to\shenava"
```

۲. کلاینت را اجرا کن:

```powershell
python -m typi3t_client run
```

خروجی موفق:

```text
core: 0.1.0 (capabilities: batch, dictation, assistant)
READY hotkey=ctrl+alt+space core=127.0.0.1:8765 inject=sendinput ui=overlay quit=ctrl+alt+shift+q
press the hotkey to start/stop dictation
```

هات‌کی را بزن → پنجرهٔ overlay «در حال ضبط» و سطح صدا را نشان می‌دهد؛ دوباره بزن → «در حال تبدیل» و بعد متن در فیلد فعال تایپ می‌شود.

### overlay و tray

- overlay یک نوار کوچک و همیشه‌بالا پایین صفحه است: نقطهٔ وضعیت، متن وضعیت، زمان ضبط و ۱۴ ستون سطح صدا.
- پنجره با `WS_EX_NOACTIVATE` ساخته می‌شود، پس فوکوس فیلد فعال را نمی‌دزدد و در Alt+Tab دیده نمی‌شود.
- tray اختیاری است (نیازمند `pystray` + `Pillow`): کلیک → شروع/توقف، منوی «خروج».
- خروج بدون tray: هات‌کی `ctrl+alt+shift+q`.
- غیرفعال‌کردن: `run --no-overlay` / `run --no-tray` / `run --no-quit-hotkey`.

## دستورهای عیب‌یابی

| دستور | کار |
|-------|-----|
| `devices` | فهرست میکروفن‌ها |
| `selftest` | بررسی ویندوز، sounddevice، میکروفن، SendInput، پیکربندی و هسته |
| `inject "متن"` | تزریق مستقیم متن به فیلد فعال |
| `once --seconds 3` | ضبط ۳ ثانیه و چاپ متن |
| `once --seconds 3 --inject` | ضبط ۳ ثانیه و تزریق متن |

## امنیت

- فیلد رمز با `EM_GETPASSWORDCHAR` تشخیص داده و مسدود می‌شود.
- وقتی هیچ پنجرهٔ فعالی نیست (secure desktop/UAC)، تزریق رد می‌شود.
- روش `clipboard` کلیپ‌بورد قبلی را بعد از نیم‌ثانیه برمی‌گرداند.
- هیچ صدایی روی دیسک ذخیره نمی‌شود؛ بافر فقط در حافظه است.

## محدودیت‌های فعلی

- اتصال به هسته فقط WebSocket loopback است؛ named pipe در فاز ۱ بعدی.
- هر توقف، اتصال تازه می‌سازد (batch)؛ streaming در فاز ۲.
- هات‌کی به‌صورت toggle است، نه push-to-talk.
- overlay روی مانیتور اصلی و پایین صفحه است (جابه‌جایی/چند‌مانیتور در آینده).
- پوستهٔ Tauri نیازمند نصب Rust و MSVC Build Tools است و هنوز ساخته نشده.

## تست

```powershell
cd C:\path\to\typi3t
.venv\Scripts\python.exe -m unittest discover -s tests -v
# تست واقعی SendInput (یک پنجرهٔ Tk باز می‌کند):
$env:TYPI3T_LIVE_INJECT="1"
.venv\Scripts\python.exe -m unittest tests.test_client_inject_live -v
# تست واقعی overlay:
$env:TYPI3T_LIVE_UI="1"
.venv\Scripts\python.exe -m unittest tests.test_client_overlay_live -v
```

## ساختار

```text
typi3t_client/
├─ cli.py         # دستورها
├─ app.py         # ماشین حالت toggle
├─ controller.py  # صف thread-safe برای هات‌کی/tray
├─ overlay.py     # پنجرهٔ وضعیت همیشه‌بالا (Tkinter)
├─ tray.py        # آیکن tray اختیاری (pystray)
├─ capture.py     # ضبط میکروفن + سطح صدا
├─ inject.py      # SendInput / کلیپ‌بورد / تشخیص فیلد حساس
├─ hotkey.py      # RegisterHotKey سراسری
├─ ipc.py         # کلاینت WebSocket پروتکل v1
└─ config.py      # client.json
```
