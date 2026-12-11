# مجوزها و اجزای شخص ثالث

typi3t خودش هنوز فایل `LICENSE` ندارد. تصمیم مجوز پروژه باید گرفته شود؛ این سند فقط
اجزای شخص ثالث و شرایطشان را شفاف می‌کند.

## اجزای پیش‌فرض (داخل نصب‌کننده)

| جزء | نقش | مجوز | لینک |
| --- | --- | --- | --- |
| **sherpa-onnx** | اجرای مدل NeMo CTC | Apache-2.0 | <https://github.com/k2-fsa/sherpa-onnx> |
| **Shenava Koochik** | مدل ASR فارسی پیش‌فرض | طبق مجوز سازندهٔ مدل | — |
| **websockets** | IPC هسته↔کلاینت | BSD-3-Clause | <https://github.com/python-websockets/websockets> |
| **jsonschema** | اعتبارسنجی پیام‌ها | MIT | <https://github.com/python-jsonschema/jsonschema> |
| **sounddevice / PortAudio** | ضبط صدا | MIT / MIT | <https://github.com/spatialaudio/python-sounddevice> |
| **numpy** | پردازش نمونه‌ها | BSD-3-Clause | <https://numpy.org> |
| **Pillow** (اختیاری، tray) | آیکون tray | MIT-CMU | <https://python-pillow.org> |
| **pystray** (اختیاری، tray) | tray | LGPL-3.0 | <https://github.com/moses-palmer/pystray> |

## tinyasr (اختیاری — به‌طور پیش‌فرض بسته‌بندی نمی‌شود)

| جزء | نقش | مجوز |
| --- | --- | --- |
| **tinyasr** (`tinyasr.dll`) | موتور ASR جایگزین | **GPL-3.0** |
| **en-fa.tzf** | مدل فارسی + انگلیسی (~۳۴MB) | **GPL-3.0** |
| **silero_vad.onnx** | VAD عصبی | MIT (Silero) |

- منبع: <https://github.com/dkaraush/tinyasr>
- دانلود: `scripts/get-tinyasr.ps1`
- به‌دلیل **GPL-3.0**، فایل‌های tinyasr فقط برای **ارزیابی محلی** و به‌صورت اختیاری
  گرفته می‌شوند؛ داخل نصب‌کننده پیش‌فرض نیستند.
- اگر روزی tinyasr به‌صورت پیش‌فرض یا همراه بسته توزیع شود، توزیع typi3t باید شرایط
  GPL-3.0 (از جمله انتشار سورس) را رعایت کند. برای بیلد همراه آن:
  `build.ps1 -TinyAsrDir .\models\tinyasr`.

## سیاست

- هیچ جزء GPL به‌طور پیش‌فرض داخل نصب‌کننده نیست.
- فایل‌های مدل در گیت نگه‌داری نمی‌شوند (`.gitignore`).
- هنگام افزودن هر جزء جدید، این جدول و `models/README.md` به‌روزرسانی شود.
