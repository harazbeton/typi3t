# تست‌های typi3t

> وضعیت: **۹۹ تست پاس + ۲ تست live** — contract، schema، WAV، متن، session، CLI، bench، IPC، کلاینت ویندوز، overlay، push-to-talk و تزریق.

## اجرا

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
pip install -e "clients\windows[ui]"
python -m unittest discover -s tests -v
```

## تست‌های live (اختیاری)

- `test_client_inject_live.py` یک پنجرهٔ Tk باز می‌کند و فقط وقتی آن پنجره foreground باشد متن واقعی می‌فرستد؛ در غیر این صورت skip می‌شود.
- `test_client_overlay_live.py` overlay واقعی را باز می‌کند و وضعیت‌ها را بررسی می‌کند.

```powershell
$env:TYPI3T_LIVE_INJECT = "1"
python -m unittest tests.test_client_inject_live -v

$env:TYPI3T_LIVE_UI = "1"
python -m unittest tests.test_client_overlay_live -v
```

## پوشش

| فایل | موضوع |
|------|-------|
| `test_protocol.py` | پیام‌های v1 و validator |
| `test_schema.py` | اعتبارسنجی JSON Schema |
| `test_wav.py` | خواندن، downmix و resample |
| `test_text.py` | نرمال‌سازی فارسی |
| `test_session.py` | نشست دیکته |
| `test_asr.py` | خطای مدل Shenava |
| `test_bench.py` | سنجش تأخیر |
| `test_cli.py` | CLI هسته |
| `test_ipc.py` | سرور WebSocket |
| `test_client_config.py` | پیکربندی کلاینت |
| `test_client_hotkey.py` | تجزیهٔ هات‌کی + منطق push-to-talk |
| `test_client_inject.py` | رویدادهای SendInput و مسدودسازی |
| `test_client_app.py` | ماشین حالت toggle |
| `test_client_ipc.py` | کلاینت ↔ سرور واقعی |
| `test_client_capture.py` | محاسبهٔ سطح صدا |
| `test_client_controller.py` | صف thread-safe و وضعیت busy |
| `test_client_overlay.py` | برچسب/رنگ/زمان overlay |
| `test_client_inject_live.py` | تزریق واقعی (gated) |
| `test_client_overlay_live.py` | overlay واقعی (gated) |
