# تست‌های typi3t

> وضعیت: **۷۰ تست پاس + ۱ تست live** — contract، schema، WAV، متن، session، CLI، bench، IPC، کلاینت ویندوز و تزریق.

## اجرا

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
pip install -e "clients\windows"
python -m unittest discover -s tests -v
```

## تست تزریق واقعی (اختیاری)

تست `test_client_inject_live.py` یک پنجرهٔ Tk باز می‌کند و فقط وقتی آن پنجره foreground باشد متن واقعی می‌فرستد؛ در غیر این صورت skip می‌شود.

```powershell
$env:TYPI3T_LIVE_INJECT = "1"
python -m unittest tests.test_client_inject_live -v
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
| `test_client_hotkey.py` | تجزیهٔ هات‌کی |
| `test_client_inject.py` | رویدادهای SendInput و مسدودسازی |
| `test_client_app.py` | ماشین حالت toggle |
| `test_client_ipc.py` | کلاینت ↔ سرور واقعی |
| `test_client_inject_live.py` | تزریق واقعی (gated) |
