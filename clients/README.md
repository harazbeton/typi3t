# کلاینت‌های typi3t

هر کلاینت یک پوستهٔ نازک است: UI، ضبط صدا و **تزریق متن در برنامهٔ مقصد**.

> وضعیت: **فاز ۱ در حال اجرا** — کلاینت بومی ویندوز (پایتون) کار می‌کند؛ پوستهٔ Tauri هنوز ساخته نشده است.

## کلاینت‌ها

| کلاینت | پلتفرم | فناوری | وضعیت |
|--------|--------|--------|-------|
| `windows/` | ویندوز | Python + `SendInput` + `sounddevice` + overlay | ✅ MVP |
| `windows-tauri` | ویندوز | Tauri 2 + helper بومی (Rust) | ⬜ (نیازمند Rust + MSVC) |
| `android-ime` | اندروید | Kotlin + InputMethodService | ⬜ |
| `browser-ext` | وب | Manifest V3 | ⬜ |
| `web-demo` | وب | Flask (پورت از پروژهٔ مرجع) | ⬜ |

## کلاینت ویندوز (فاز ۱)

```powershell
pip install -e "core"                    # هسته
pip install -e "clients\windows[ui]"      # کلاینت + sounddevice + tray
python -m voicecore serve --port 8765 --token test --backend shenava --model-dir path\to\shenava
python -m typi3t_client --config path\to\client.json run
```

- هات‌کی پیش‌فرض `ctrl+alt+space` با حالت **push-to-talk** است: نگه دار = ضبط و **تایپ حین حرف‌زدن** (در سکوت‌های کوتاه)، رها کن = پایان و تایپ بقیه. با `--mode toggle` یا `"hotkey_mode": "toggle"` به حالت کلیدی تغییر می‌کند.
- streaming پیش‌فرض روشن است؛ `--no-stream` آن را خاموش می‌کند (تایپ فقط بعد از رهاکردن).
- overlay همیشه‌بالا وضعیت ضبط، زمان و سطح صدا را نشان می‌دهد و فوکوس را نمی‌دزدد.
- `SendInput` با رویدادهای Unicode کار می‌کند، پس فارسی مستقیماً تایپ می‌شود (بدون کلیپ‌بورد).
- روش جایگزین: `inject_method = "clipboard"` (ذخیره و بازگردانی کلیپ‌بورد).
- فیلد رمز (از طریق `EM_GETPASSWORDCHAR`) و secure desktop مسدود می‌شوند.
- خروج: هات‌کی `ctrl+alt+shift+q`، آیکن tray، یا Ctrl+C در حالت بدون overlay.
- دستورهای عیب‌یابی: `devices`، `selftest`، `inject "متن"`، `once --seconds 3 --inject`.

جزئیات: [windows/README.md](windows/README.md).

## قاعدهٔ تزریق

هسته فقط متن نهایی را برمی‌گرداند. هر کلاینت آداپتر خودش را دارد:

- **ویندوز:** UI Automation + `SendInput` + fallback کلیپ‌بورد
- **اندروید:** `setComposingText` / `commitText`
- **وب:** native setter + `InputEvent`
- **مک/لینوکس:** Accessibility API / XTEST

## قواعد مشترک

- پنجرهٔ شناور نباید فوکوس را بدزدد.
- فیلدهای رمز/پرداخت و secure desktop مسدود هستند.
- وضعیت ضبط همیشه visible است.
- کلاینت باید بتواند «حالت آفلاین اجباری» را فعال کند.
