# کلاینت ویندوز typi3t

کلاینت بومی ویندوز برای فاز ۱: هات‌کی سراسری **push-to-talk** (نگه‌داشتن = ضبط، رهاکردن = تایپ)، ضبط میکروفن، ارسال به هسته، تزریق متن با `SendInput` و **overlay شیشه‌ای وضعیت**.

> وضعیت: **MVP کارکننده** — مسیر کامل میکروفن → Shenava → تزریق + overlay/tray + push-to-talk تست شده است.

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
  "hotkey_mode": "push-to-talk",
  "language": "fa",
  "sample_rate": 16000,
  "device": null,
  "device_key": null,
  "inject_method": "sendinput",
  "max_seconds": 120.0,
  "show_partial": false,
  "streaming": true,
  "stream_threshold": 0.02,
  "stream_silence_seconds": 1.2,
  "stream_min_seconds": 0.6,
  "stream_max_seconds": 10.0,
  "preview": true,
  "preview_interval_seconds": 1.5,
  "preview_window_seconds": 4.0
}
```

> گزینه‌های `--config` باید **قبل** از نام دستور بیایند: `python -m typi3t_client --config path run`

## انتخاب و پایداری میکروفن

اندیس خام دستگاه بین بوت‌ها و اتصال/قطع USB جابه‌جا می‌شود. به همین دلیل کلاینت
علاوه بر `device`، یک `device_key` پایدار (نام دستگاه + Host API) هم نگه می‌دارد.
هنگام شروع ضبط این زنجیره امتحان می‌شود:

1. کلید پایدار (`device_key`)
2. اندیس ذخیره‌شده (`device`)
3. همان دستگاه روی Host APIهای دیگر (MME/WASAPI/WDM-KS/DirectSound)
4. میکروفن پیش‌فرض ویندوز

```powershell
python -m typi3t_client devices            # اندیس، Host API و کلید پایدار
python -m typi3t_client probe --save       # اندازه‌گیری همه، انتخاب قوی‌ترین و ذخیره
python -m typi3t_client run --device-key "Microphone (Realtek) [Windows WASAPI]"
```

`probe` چند لحظه هر میکروفن را باز می‌کند و peak را نشان می‌دهد؛ اگر همه ساکت
باشند، قوی‌ترین (حتی ۰) انتخاب می‌شود — قبل از `--save` حرف بزن.

## تایپ حین حرف‌زدن (streaming)

پیش‌فرض `streaming=true` است: هنگام نگه‌داشتن هات‌کی، صدا به قطعه‌های گفتاری تقسیم می‌شود و هر قطعه **بلافاصله** تبدیل و تایپ می‌شود؛ رهاکردن کلید فقط بقیهٔ صدا را تمام می‌کند.

- قطعه وقتی تمام می‌شود که ۱٫۲ ثانیه سکوت باشد (`stream_silence_seconds`).
- اگر پیوسته حرف بزنی، هر ۱۰ ثانیه یک‌بار قطعه بسته می‌شود (`stream_max_seconds`).
- `stream_threshold` آستانهٔ صدا (RMS نرمال‌شده ۰..۱) است؛ در محیط پرنویز کمی بالاتر بگذار.
- هر قطعه قبل از ارسال به هسته ۰٫۲ ثانیه سکوت در دو سر می‌گیرد و اگر دامنه‌اش کم باشد تا سقف ۴× تقویت می‌شود (مدل CTC روی قطعه‌های کوتاه/کم‌صدا متن خالی می‌دهد).
- اگر رونویسی یک قطعه خالی برگردد، صدایش دور ریخته نمی‌شود و به قطعهٔ بعدی می‌چسبد (تا سقف ۱۵ ثانیه).
- خاموش‌کردن: `run --no-stream` یا `"streaming": false` (آن‌وقت متن فقط بعد از رهاکردن کلید تایپ می‌شود).

### پیش‌نمایش زنده در overlay

پیش‌فرض `preview=true` است: تا وقتی جمله تمام نشده، هر ۱٫۵ ثانیه آخرین ۴ ثانیهٔ گفتار دوباره رونویسی و **فقط در overlay** نشان داده می‌شود؛ هیچ متنی تایپ نمی‌شود. به‌محض بسته‌شدن قطعه (سکوت کوتاه یا سقف ۱۰ ثانیه)، متن نهایی تایپ می‌شود و پیش‌نمایش پاک می‌شود.

- ترتیب اولویت: اول قطعه‌های تمام‌شده تایپ می‌شوند، بعد اگر وقت بود پیش‌نمایش به‌روز می‌شود.
- هزینه: هر پیش‌نمایش یک inference کامل است. بنچمارک این ماشین (Shenava Koochik، ۴ رشته، CPU): پنجرهٔ ۴s ≈ ۴۹۰ms، ۵s ≈ ۶۱۰ms، ۶s ≈ ۷۰۰ms، ۱۰s ≈ ۱۱۲۰ms (RTF≈۰٫۱۲)؛ پس تیک ۱٫۵ ثانیه‌ای جا می‌شود.
- تنظیم: `preview`, `preview_interval_seconds`, `preview_window_seconds` در `client.json`؛ یا `run --no-preview`.
- این پیش‌نمایش «partial واقعی» نیست: پنجره دوباره رمزگشایی می‌شود و ممکن است ابتدای متن با هر بار کمی تغییر کند.


> محدودیت مدل Shenava: offline/CTC است و partial کلمه‌به‌کلمه نمی‌دهد؛ بنابراین تایپ «در سکوت‌های کوتاه» انجام می‌شود، نه با هر کلمه.
>
> اگر هات‌کی شامل `Ctrl/Alt/Shift` باشد، کلاینت قبل از هر تزریق آن‌ها را به‌صورت منطقی رها می‌کند تا برنامهٔ مقصد کاراکترها را دور نریزد. بین دو دیکته، کلیدها را کامل رها کن.

## پس‌پردازش فارسی (هسته)

هسته بعد از نرمال‌سازی، این اصلاح‌ها را روی هر متن نهایی اعمال می‌کند:

- **اعداد گفتاری → رقم:** «بیست و سه» → `23`، «سه ممیز چهارده» → `3.14`، «دو هزار و پانصد» → `2500`؛ رقم‌های تک‌واژه‌ای کوچک («یک کتاب») به‌صورت واژه می‌مانند.
- **چسباندن پیشوند فعلی:** «می کنم» → «می‌کنم»، «نمی روم» → «نمی‌روم» (با نیم‌فاصله).
- فقط برای `language`های شروع‌شده با `fa` فعال است؛ خاموش‌کردن: `serve --no-fa-post` یا `transcribe --no-fa-post` یا `SessionConfig(post_process=False)`.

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
READY hotkey=ctrl+alt+space mode=push-to-talk stream=on core=127.0.0.1:8765 inject=sendinput ui=overlay quit=ctrl+alt+shift+q
hold the hotkey and speak; text is typed at short pauses, release to finish
```

**حالت پیش‌فرض push-to-talk + streaming است:** هات‌کی را نگه دار و حرف بزن → overlay «در حال ضبط» است و متن در سکوت‌های کوتاه همان‌جا تایپ می‌شود؛ رها کن → بقیهٔ صدا تبدیل و تایپ می‌شود. خودِ کلید هات‌کی خورده می‌شود و در فیلد مقصد تایپ نمی‌شود.

اگر حالت toggle را ترجیح می‌دهی:

```powershell
python -m typi3t_client run --mode toggle
```

یا در `client.json` مقدار `"hotkey_mode": "toggle"` را بگذار.

### overlay و tray

- overlay یک نوار کوچک و همیشه‌بالا پایین صفحه است: نقطهٔ وضعیت، متن وضعیت، زمان ضبط و ۱۴ ستون سطح صدا.
- پنجره با `WS_EX_NOACTIVATE` ساخته می‌شود، پس فوکوس فیلد فعال را نمی‌دزدد و در Alt+Tab دیده نمی‌شود.
- tray اختیاری است (نیازمند `pystray` + `Pillow`): کلیک → شروع/توقف، منوی «خروج».
- خروج بدون tray: هات‌کی `ctrl+alt+shift+q`.
- غیرفعال‌کردن: `run --no-overlay` / `run --no-tray` / `run --no-quit-hotkey`.

## دستورهای عیب‌یابی

| دستور | کار |
|-------|-----|
| `devices` | فهرست میکروفن‌ها با Host API و کلید پایدار |
| `probe --save` | اندازه‌گیری میکروفن‌ها و ذخیرهٔ قوی‌ترین |
| `selftest` | بررسی ویندوز، sounddevice، میکروفن، SendInput، پیکربندی و هسته |
| `inject "متن"` | تزریق مستقیم متن به فیلد فعال |
| `once --seconds 3` | ضبط ۳ ثانیه و چاپ متن |
| `once --seconds 3 --inject` | ضبط ۳ ثانیه و تزریق متن |

## امنیت

- فیلد رمز با `EM_GETPASSWORDCHAR` تشخیص داده و مسدود می‌شود.
- وقتی هیچ پنجرهٔ فعالی نیست (secure desktop/UAC)، تزریق رد می‌شود.
- روش `clipboard` کلیپ‌بورد قبلی را بعد از ۰٫۶ ثانیه برمی‌گرداند؛ اگر کلیپ‌بورد عکس/فایل داشته باشد (قابل بازیابی نیست) به‌جای کلیپ‌بورد از تایپ مستقیم استفاده می‌شود.
- هیچ صدایی روی دیسک ذخیره نمی‌شود؛ بافر فقط در حافظه است.

## محدودیت‌های فعلی

- اتصال به هسته فقط WebSocket loopback است؛ named pipe در فاز ۱ بعدی.
- هر قطعه/توقف، یک session تازه روی هسته می‌سازد (batch)؛ partial واقعی نیازمند مدل streaming است.
- تقسیم قطعه بر پایهٔ انرژی صدا (VAD ساده) است، نه VAD عصبی؛ در نویز شدید آستانه را بالا ببر.
- push-to-talk از low-level keyboard hook استفاده می‌کند.
- overlay روی مانیتور اصلی و پایین صفحه است (جابه‌جایی/چند‌مانیتور در آینده).
- پوستهٔ Tauri نیازمند نصب Rust و MSVC Build Tools است؛ برای توزیع فعلی استفاده نمی‌شود.
- بستهٔ ویندوز با PyInstaller onedir + Inno Setup ساخته می‌شود: [packaging/README.md](packaging/README.md).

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
├─ launcher.py    # اجرای هسته + کلاینت با هم (بستهٔ ویندوز)
├─ app.py         # ماشین حالت start/stop + streaming
├─ streaming.py   # تقسیم صدا به قطعه‌های گفتاری (silence/max)
├─ controller.py  # صف thread-safe برای هات‌کی/tray
├─ overlay.py     # پنجرهٔ وضعیت همیشه‌بالا (Tkinter)
├─ tray.py        # آیکن tray اختیاری (pystray)
├─ capture.py     # ضبط میکروفن + سطح صدا
├─ inject.py      # SendInput / کلیپ‌بورد / تشخیص فیلد حساس
├─ hotkey.py      # RegisterHotKey (toggle) + low-level hook (push-to-talk)
├─ ipc.py         # کلاینت WebSocket پروتکل v1
└─ config.py      # client.json
```
