# سایت نمونهٔ داشبورد راهبند روی GitHub Pages

- **آدرس سایت:** https://aliam664.github.io/par/
- **فایل منبع صفحه:** `demo/barrier-dashboard-demo.html`
- **انتشار خودکار:** فایل `.github/workflows/pages.yml` — با هر `push` به شاخهٔ `main`
  (و فعلاً `arena/528f799d-par`)، این فایل به‌عنوان `index.html` روی GitHub Pages منتشر می‌شود.
- **فعال‌سازی اولیه (فقط یک بار):** در تنظیمات مخزن، مسیر `Settings → Pages` و در بخش
  «Build and deployment» گزینهٔ منبع روی **GitHub Actions** تنظیم شود:
  https://github.com/aliam664/par/settings/pages — بعد از آن انتشار روی هر Push خودکار است.

## چطور آپدیتش کنم؟

1. فایل `demo/barrier-dashboard-demo.html` را در گیت‌هاب ویرایش کنید (یا تغییر را Push کنید).
2. چند ثانیه تا حدود یک دقیقه صبر کنید تا Workflow سبز شود (تب **Actions** در گیت‌هاب).
3. صفحه را در https://aliam664.github.io/par/ با رفرش باز کنید — نسخهٔ جدید نمایش داده می‌شود.

> این صفحه کاملاً نمایشی/آفلاین است: هیچ اتصالی به دوربین، آردیونو یا سرور واقعی ندارد.
