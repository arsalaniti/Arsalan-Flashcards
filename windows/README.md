# VocabCast 0.3.0 for Windows

واژه‌های محتوای انگلیسی را به بستهٔ فلش‌کارت فارسی و انگلیسی تبدیل کن. کارت‌ها، مرور و ترجمهٔ محلی به حساب کاربری یا API پولی نیاز ندارند.

- [شروع سریع و نصب](START_HERE_FA.md)
- [چیدمان ویندوز](docs/WINDOWS_DESIGN_FA.md)
- [یادداشت‌های انتشار و محدودیت‌ها](docs/RELEASE_0.3.0_FA.md)
- [مآخذ لغت‌نامه و مدل ترجمه](vocabcast/assets/lexical-attribution.md)
- [وضعیت ورودی‌های آنلاین](docs/PROVIDERS.md)

## ساخت ویندوز

Windows x64، Python 3.12 x64 و Inno Setup 6 فقط در محیط ساخت لازم‌اند. از ریشهٔ سورس:

```powershell
.\scripts\build-windows.ps1
```

نتیجه `release/VocabCast-0.3.0-Windows-x64-Setup.exe` است. خود نصاب Python، محیط اجرا و کتابخانهٔ رسانه را همراه دارد. مدل‌های گفتار و ترجمه به انتخاب کاربر جداگانه دانلود می‌شوند. گردش ساخت در مخزن اصلی، نصب آزمایشی روی runner ویندوز و آزمون مدل‌های واقعی را هم انجام می‌دهد.

## اجرای تست

```bash
python -m pip install --require-hashes -r requirements.lock
python -m pytest -q -m "not integration"
python -m vocabcast --desktop-smoke release/screenshots
python -m vocabcast --provision-models --accept-model-downloads --models-dir /path/to/models
python -m vocabcast --self-test --models-dir /path/to/models --report release/media.json
python scripts/evaluate-translation-030.py --models-dir /path/to/models --report release/translation.json
```

برای آخرین دستور، اگر پروژه در محیط نصب نشده، مسیر سورس را در `PYTHONPATH` بگذار. روی اجرای headless، `QT_QPA_PLATFORM=offscreen` را تنظیم کن. فرمان‌های مدل حجم فایل را از اینترنت دریافت می‌کنند. برای ساخت شاخص کنارگزیدهٔ ویکی‌واژه از `scripts/build-wiktionary-index.py` و خروجی JSONL فشردهٔ معرفی‌شده در مآخذ استفاده کن.
