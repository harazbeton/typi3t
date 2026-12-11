# بسته‌بندی ویندوز (PyInstaller + Inno Setup)

خروجی: یک پوشهٔ `dist\typi3t` با سه فایل اجرایی و یک نصب‌کنندهٔ per-user.

```text
dist\typi3t\
├─ typi3t.exe          # لانچر: هسته را بالا می‌آورد، بعد کلاینت را
├─ typi3t-core.exe     # voicecore serve (Shenava + sherpa-onnx)
├─ typi3t-client.exe   # typi3t_client run (هات‌کی، میکروفن، تزریق، overlay)
├─ models\shenava\     # اختیاری: model.onnx + tokens.txt
└─ _internal\          # کتابخانه‌ها و DLLهای PyInstaller
```

## ساختار بسته‌بندی

```text
clients\windows\packaging\
├─ typi3t.spec        # سه EXE در یک onedir
├─ entry_core.py      # from voicecore.cli import main
├─ entry_client.py    # from typi3t_client.cli import main
├─ build.ps1          # build + کپی مدل + Inno Setup
└─ typi3t.iss         # نصب‌کنندهٔ per-user
```

`entry_core.py` / `entry_client.py` لازم‌اند: PyInstaller اسکریپت را به‌عنوان
`__main__` اجرا می‌کند و import نسبی (`from .cli import main`) در بستهٔ frozen
با خطای `attempted relative import with no known parent package` شکسته می‌شود.

## پیش‌نیاز ساخت

- `.venv` با بسته‌های پروژه + `pyinstaller`
- Inno Setup 6 برای نصب‌کننده (per-user کافی است؛ نیازی به admin نیست)

نصب یک‌باره:

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
winget install --id JRSoftware.InnoSetup -e
```

## ساخت

```powershell
cd clients\windows\packaging
.\build.ps1                                            # فقط exeها
.\build.ps1 -ModelDir C:\models\shenava                # + کپی مدل داخل بسته
.\build.ps1 -ModelDir C:\models\shenava -Installer     # + نصب‌کننده
.\build.ps1 -ModelDir C:\models\shenava -TinyAsrDir .\models\tinyasr   # + موتور اختیاری
```

> `-TinyAsrDir` اختیاری است؛ tinyasr و مدلش **GPL-3.0** هستند و به‌طور پیش‌فرض
> بسته‌بندی نمی‌شوند (نگاه کن به `THIRD_PARTY_NOTICES.md`).

خروجی نصب‌کننده: `dist\installer\typi3t-setup-<version>.exe`

- نصب پیش‌فرض: `%LOCALAPPDATA%\Programs\typi3t` (بدون UAC).
- میان‌بر Start Menu همیشه؛ میان‌بر Desktop اختیاری.
- اگر مدل را کپی نکرده باشی، `typi3t.exe` با پیام واضح متوقف می‌شود و مسیر مدل را می‌خواهد.

## رفتار لانچر (`typi3t.exe`)

1. `%APPDATA%\typi3t\client.json` را می‌خواند (اگر نبود، پیش‌فرض‌ها).
2. اگر `token` خالی باشد، یکی می‌سازد و ذخیره می‌کند (هسته و کلاینت باید یکی داشته باشند).
3. مسیر مدل: `--model-dir` → `model_dir` در config → `%LOCALAPPDATA%\typi3t\models\shenava` → `<پوشهٔ برنامه>\models\shenava` → `TYPI3T_MODEL_DIR`.
4. اگر پورت از قبل باز باشد، فرض می‌کند هسته بالا است و دوباره اجرا نمی‌کند.
5. هسته را با `serve --backend shenava` اجرا می‌کند، تا باز شدن پورت صبر می‌کند (تا ۱۲۰ ثانیه؛ بارگذاری مدل)، بعد `typi3t-client.exe ... run` را اجرا می‌کند.
6. با خروج کلاینت، هسته هم بسته می‌شود.

اگر در `client.json` مقدار `"backend": "tinyasr"` باشد (یا `--backend tinyasr` بدهی)،
مسیر `tinyasr_dir` پیدا و پرچم‌های `--tinyasr-dir --beam --langs` به هسته پاس می‌شوند.
لانچر یک **mutex تک‌نمونه‌ای** دارد؛ اجرای دوباره با پیام `already running` خارج می‌شود
(با `--allow-multiple` می‌شود نادیده گرفت). اجرا در Startup ویندوز:
`typi3t.exe --autostart enable|disable|status`.

گزینه‌های مفید:

```powershell
.\typi3t.exe --model-dir C:\models\shenava --mode toggle --no-preview
.\typi3t.exe --backend fake          # فقط برای آزمون محیط، بدون مدل
.\typi3t.exe --backend tinyasr --tinyasr-dir .\models\tinyasr
.\typi3t.exe --autostart enable
```

> `--mode`, `--no-preview`, `--no-overlay` و بقیهٔ گزینه‌های `run` مستقیم به کلاینت پاس می‌شوند.

## آزمون سریع بسته

```powershell
dist\typi3t\typi3t-core.exe --version
dist\typi3t\typi3t-client.exe --version
dist\typi3t\typi3t.exe settings              # پنجرهٔ تنظیمات (بدون نیاز به هسته)
dist\typi3t\typi3t.exe --backend fake      # پنجره/overlay باز می‌شود؛ با ctrl+alt+shift+q ببند
```

## نکته‌ها و محدودیت‌ها

- حجم بسته با مدل ≈ ۵۰۰MB+؛ بدون مدل ≈ ۸۰–۱۲۰MB.
- مدل در مخزن گیت نیست؛ فقط در زمان build داخل `dist` کپی می‌شود.
- کنسول هر سه EXE روشن است و روی UTF-8 تنظیم می‌شود (متن فارسی در لاگ‌ها).
- PyInstaller + sherpa-onnx: DLLهای `sherpa_onnx\lib` و `onnxruntime.dll` با `collect_all` جمع می‌شوند. اگر نسخهٔ sherpa عوض شد، بعد از build یک دیکتهٔ واقعی تست کن.
- antivirus ممکن است به exeهای بدون امضا هشدار بدهد (Authenticode هنوز انجام نشده).
- auto-update و امضا در فاز ۵.
