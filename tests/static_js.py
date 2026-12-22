"""
static_js.py — «سامانهٔ خودآزمای جاوااسکریپت»

این فایل بدون نیاز به مرورگر، کد `static/app.js` را می‌خواند و دنبال خطاهایی می‌گردد
که در v1.9.0 باعث شدند دکمهٔ «شروع دوربین» در حالت ساده کار نکند:

  • فراخوانی تابعی که وجود ندارد (مثل `ez.hideProblem()` که تابعش `ezHideProblem()` بود)
  • فراخوانی متدی روی شیء `ez` که در `const ez = {...}` تعریف نشده
  • استفاده از شناسهٔ HTML (`$('#...')`) که در `static/index.html` نیست
  • فراخوانی `api('/api/...')` برای مسیری که در `server.py` وجود ندارد

هر خطا با شمارهٔ خط و پیشنهاد اصلاح چاپ می‌شود و خروج از برنامه غیر صفر است.
اجرا:  python3 tests/static_js.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "static" / "app.js"
HTML = ROOT / "static" / "index.html"
SERVER = ROOT / "server.py"

errors: list[str] = []
notes: list[str] = []


def fail(line_no: int, msg: str) -> None:
    errors.append(f"app.js:{line_no}: {msg}")


def strip_js_noise(src: str) -> str:
    """حذف رشته‌ها و کامنت‌ها (با حفظ شمارهٔ خط) تا جست‌وجو دقیق باشد."""
    out = []
    i, n = 0, len(src)
    state = None            # None | "'" | '"' | '`' | '//' | '/*'
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state is None:
            if ch in ("'", '"', "`"):
                state = ch
                out.append(" ")
            elif ch == "/" and nxt == "/":
                state = "//"
                out.append("  ")
                i += 1
            elif ch == "/" and nxt == "*":
                state = "/*"
                out.append("  ")
                i += 1
            else:
                out.append(ch)
        elif state in ("'", '"', "`"):
            if ch == "\\":
                out.append("  ")
                i += 1
            elif ch == state:
                state = None
                out.append(" ")
            else:
                out.append("\n" if ch == "\n" else " ")
        elif state == "//":
            if ch == "\n":
                state = None
                out.append("\n")
            else:
                out.append(" ")
        else:  # /* */
            if ch == "*" and nxt == "/":
                state = None
                out.append("  ")
                i += 1
            else:
                out.append("\n" if ch == "\n" else " ")
        i += 1
    return "".join(out)


def line_of(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def main() -> int:
    src = APP.read_text("utf-8")
    clean = strip_js_noise(src)
    html = HTML.read_text("utf-8")
    server = SERVER.read_text("utf-8")

    # ── ۱) همهٔ توابع تعریف‌شده (declaration + function expression + arrow const) ──
    defined = set(re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", clean))
    defined |= set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)", clean))
    defined |= set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(", clean))

    # ── ۲) فراخوانی‌های «نقطه‌ای» روی اشیای محلی که ممکن است وجود نداشته باشند ──
    # شیء `ez` در v1.9.0 حالت ساده اضافه شد؛ هر متدش باید در همان شیء تعریف شده باشد.
    m = re.search(r"const\s+ez\s*=\s*\{(.*?)\n\};", clean, re.S)
    ez_keys: set[str] = set()
    if m:
        ez_keys = set(re.findall(r"([A-Za-z_$][\w$]*)\s*:", m.group(1)))
    for mm in re.finditer(r"\bez\.([A-Za-z_$][\w$]*)\s*\(", clean):
        name = mm.group(1)
        if name not in ez_keys:
            fail(line_of(clean, mm.start()),
                 f"`ez.{name}()` صدا زده شده ولی در شیء ez تعریف نشده (تابع‌های کمکی با پیشوند ez نوشته شدند؟)")

    # ── ۳) فراخوانی توابع ساده که هیچ‌جا تعریف نشده‌اند ──
    # فقط نام‌هایی که خودمان با پیشوند «ez» ساخته‌ایم بررسی می‌شوند (سایرین ممکن است
    # عضوی از DOM یا کتابخانه باشند).
    for mm in re.finditer(r"(?<![.\w$])(ez[A-Z]\w*)\s*\(", clean):
        name = mm.group(1)
        if name not in defined:
            fail(line_of(clean, mm.start()), f"تابع `{name}` تعریف نشده است")

    # ── ۴) شناسه‌های HTML که در index.html نیستند ──
    ids_in_html = set(re.findall(r'id="([^"]+)"', html))
    # شناسه‌هایی که در خود جاوااسکریپت با createElement ساخته یا با setAttribute داده می‌شوند
    ids_made_in_js = set(re.findall(r'\.id\s*=\s*[\'"]([^\'"]+)[\'"]', src))
    ids_made_in_js |= set(re.findall(r'id="([^"]+)"', src))
    for mm in re.finditer(r"\$\('#([A-Za-z0-9_-]+)'\)", clean):
        i = mm.group(1)
        if i not in ids_in_html and i not in ids_made_in_js:
            fail(line_of(clean, mm.start()), f"عنصر `#{i}` در index.html پیدا نشد")

    # ── ۵) مسیرهای API که در server.py نیست ──
    routes: set[str] = set()
    for mm in re.finditer(r'@app\.(?:get|post|put|delete|patch)\("([^"]+)"', server):
        r = mm.group(1)
        r = re.sub(r"\{[^}]+\}", "{}", r)
        routes.add(r)
    for mm in re.finditer(r"api\(\s*[`'\"]((?:/api)[^`'\"]*)[`'\"]", clean):
        p = mm.group(1)
        p = p.split("?")[0]
        p = re.sub(r"\$\{[^}]+\}", "{}", p)
        if p not in routes and not any(r.rstrip("/") == p.rstrip("/") for r in routes):
            fail(line_of(clean, mm.start()), f"مسیر `{p}` در server.py وجود ندارد")

    # ── ۶) وضعیت: هیچ تابعی دوبار تعریف نشده باشد (یکی روی دیگری را سایه می‌اندازد) ──
    decls = re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", clean)
    seen: dict[str, int] = {}
    for name in decls:
        seen[name] = seen.get(name, 0) + 1
    for name, n in seen.items():
        if n > 1:
            notes.append(f"هشدار: تابع `{name}` {n} بار تعریف شده است (یکی روی دیگری سایه می‌اندازد)")

    # ── ۷) نکته‌های سلامت: webcam باید واقعاً getUserMedia را صدا بزند ──
    if "getUserMedia" not in src:
        fail(0, "هیچ فراخوانی getUserMedia در app.js نیست")
    if "navigator.mediaDevices" not in src:
        fail(0, "دسترسی به navigator.mediaDevices حذف شده است")

    # ── گزارش ──
    print(f"app.js: {len(defined)} تابع/متغیر تعریف‌شده · {len(ids_in_html)} شناسه در HTML · {len(routes)} مسیر API")
    for n in notes:
        print("  ℹ", n)
    if errors:
        print(f"\n✗ {len(errors)} ایراد پیدا شد:")
        for e in errors:
            print("  -", e)
        return 1
    print("\n✓ همهٔ بررسی‌های ایستا درست است")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
