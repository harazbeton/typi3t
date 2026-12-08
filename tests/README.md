# تست‌های typi3t

> وضعیت: **۳۱ تست پاس** — contract، schema، WAV، متن، session، CLI، bench و IPC.

## اجرا

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[server]"
python -m unittest discover -s tests -v
```

## هرم تست

| سطح | هدف | ابزار پیشنهادی |
|-----|-----|-----------------|
| Unit | متن، ITN، VAD، config migration | pytest |
| Contract | پیام‌های پروتکل v1 | golden files + JSON Schema |
| Integration | ASR و injector جعلی | pytest + fake adapters |
| Latency | partial/final p50/p95 | harness با WAVهای ثابت |
| E2E ویندوز | Notepad/Chrome/VS Code | Playwright + helper |
| E2E اندروید | IME روی ایمولاتور/دستگاه | UI Automator |
| E2E وب | افزونه در صفحات | Playwright |

## قواعد

- CI نباید به میکروفون، شبکه یا مدل واقعی وابسته باشد؛ از fake استفاده کند.
- تست حریم خصوصی: تزریق در فیلد رمز باید رد شود.
- تست فوکوس: پنجرهٔ مقصد نباید فوکوس را از دست بدهد.
- آستانهٔ regression کیفیت فارسی: بیش از ۵٪ بدتر شدن = شکست.
