"""
static_js.py — «سامانهٔ بررسی ایستای جاوااسکریپت» (بدون نیاز به مرورگر)

از v1.15.0 فرانت دو صفحهٔ مستقل دارد و این تست هر دو را بررسی می‌کند:
  • داشبورد:   static/index.html + js/core.js + js/about.js + js/dashboard.js + js/vehicle-stats.js
  • حالت ساده: static/easy.html  + js/core.js + js/appearance.js + js/about.js + js/easy.js

برای هر صفحه:
  • فراخوانی تابعی که در باندل همان صفحه تعریف نشده (بعد از حذف رشته/کامنت
    با lexer درستِ regex و template literal)
  • تعریف دوبارهٔ یک تابع در یک باندل (سایه‌اندازی)
  • شناسهٔ $('#...') لازم که نه در HTML صفحه هست و نه در JS ساخته شده
    (ارجاع اختیاری با ?. معاف است)
  • فراخوانی api('/api/...') برای مسیری که در server.py وجود ندارد
  • سلامت: getUserMedia در باندل حالت ساده

اجرا:  python3 tests/static_js.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server.py"

PAGES = [
    ("dashboard", ROOT / "static" / "index.html",
     [ROOT / "static" / "js" / "core.js", ROOT / "static" / "js" / "about.js", ROOT / "static" / "js" / "dashboard.js", ROOT / "static" / "js" / "vehicle-stats.js"]),
    ("easy", ROOT / "static" / "easy.html",
     [ROOT / "static" / "js" / "core.js", ROOT / "static" / "js" / "appearance.js", ROOT / "static" / "js" / "about.js", ROOT / "static" / "js" / "easy.js"]),
]

KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "function", "new",
            "typeof", "delete", "void", "in", "of", "else", "do", "await", "yield",
            "case", "throw", "instanceof", "async", "var", "let", "const"}
BUILTINS = {"setTimeout", "clearTimeout", "setInterval", "clearInterval",
            "requestAnimationFrame", "cancelAnimationFrame", "parseInt", "parseFloat",
            "isNaN", "isFinite", "Number", "String", "Boolean", "Array", "Object",
            "JSON", "Date", "Promise", "fetch", "alert", "confirm", "prompt",
            "encodeURIComponent", "decodeURIComponent", "escape", "unescape",
            "Intl", "FormData", "URL", "Blob", "FileReader", "Image", "Audio",
            "Map", "Set", "Symbol", "BigInt", "RegExp", "Error", "TypeError",
            "Event", "AbortController", "CustomEvent", "requestIdleCallback",
            "getComputedStyle", "scrollTo", "print", "structuredClone", "URLSearchParams"}
_REGEX_PREV_OK = {"", "(", ",", "=", ":", "[", "!", "&", "|", "?", "{", ";",
                  "+", "-", "*", "%", "<", ">", "^", "~",
                  "return", "typeof", "case", "in", "of", "new", "delete",
                  "void", "instanceof", "yield", "await", "do", "else"}

errors: list[str] = []


def fail(page: str, where: str, msg: str) -> None:
    errors.append(f"[{page}] {where}: {msg}")


def strip_js_noise(src: str) -> str:
    """حذف رشته‌ها/کامنت‌ها/regex با حفظ شمارهٔ خط.

    lexer سبک ولی درست: template literal با ${} توکار، regex literal
    (با تشخیص از روی توکن قبلی) و کلاس کاراکتری [...] داخل regex.
    """
    out: list[str] = []
    i, n = 0, len(src)
    stack: list[tuple[str, int]] = []      # ('tpl',0) | ('expr',brace_depth)
    mode = "code"                          # code|sq|dq|tpl|line|block|regex
    regex_class = False
    prev_tok = ""                          # آخرین توکن معنادار در حالت code
    word = ""

    def note(ch: str) -> None:
        nonlocal prev_tok, word
        if ch.isalnum() or ch in "_$":
            word += ch
            prev_tok = word
        elif not ch.isspace():
            word = ""
            prev_tok = ch

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if mode == "code":
            in_expr = bool(stack) and stack[-1][0] == "expr"
            if ch in ("'", '"'):
                mode = "sq" if ch == "'" else "dq"
                out.append(" ")
                note(ch)
            elif ch == "`":
                mode = "tpl"
                out.append(" ")
                stack.append(("tpl", 0))
                note(ch)
            elif ch == "/" and nxt == "/":
                mode = "line"
                out.append("  ")
                i += 1
            elif ch == "/" and nxt == "*":
                mode = "block"
                out.append("  ")
                i += 1
            elif ch == "/" and prev_tok in _REGEX_PREV_OK:
                mode = "regex"
                regex_class = False
                out.append(" ")
                note(ch)
            elif ch == "{":
                if in_expr:
                    stack[-1] = ("expr", stack[-1][1] + 1)
                out.append(ch)
                note(ch)
            elif ch == "}":
                if in_expr and stack[-1][1] == 0:
                    stack.pop()
                    mode = "tpl"
                    out.append(" ")
                    word = ""
                    i += 1
                    continue
                if in_expr:
                    stack[-1] = ("expr", stack[-1][1] - 1)
                out.append(ch)
                note(ch)
            else:
                out.append(ch)
                note(ch)
        elif mode in ("sq", "dq"):
            q = "'" if mode == "sq" else '"'
            if ch == "\\":
                out.append("  ")
                i += 1
                if i < n:
                    out.append("\n" if src[i] == "\n" else " ")
            elif ch == q:
                mode = "code"
                out.append(" ")
                note(q)
            else:
                out.append("\n" if ch == "\n" else " ")
        elif mode == "tpl":
            if ch == "\\":
                out.append("  ")
                i += 1
                if i < n:
                    out.append("\n" if src[i] == "\n" else " ")
            elif ch == "`":
                mode = "code"
                out.append(" ")
                note(ch)
                if stack and stack[-1][0] == "tpl":
                    stack.pop()
            elif ch == "$" and nxt == "{":
                stack.append(("expr", 0))
                mode = "code"
                out.append("  ")
                i += 1
                word = ""
                prev_tok = "{"
            else:
                out.append("\n" if ch == "\n" else " ")
        elif mode == "regex":
            if ch == "\\":
                out.append("  ")
                i += 1
                if i < n:
                    out.append("\n" if src[i] == "\n" else " ")
            elif ch == "[":
                regex_class = True
                out.append(" ")
            elif ch == "]":
                regex_class = False
                out.append(" ")
            elif ch == "/" and not regex_class:
                mode = "code"
                out.append(" ")
                note("/")
            elif ch == "\n":
                mode = "code"
                out.append("\n")
                word = ""
                prev_tok = ";"
            else:
                out.append(" ")
        elif mode == "line":
            if ch == "\n":
                mode = "code"
                out.append("\n")
            else:
                out.append(" ")
        else:  # block comment
            if ch == "*" and nxt == "/":
                mode = "code"
                out.append("  ")
                i += 1
                note("/")
            else:
                out.append("\n" if ch == "\n" else " ")
        i += 1
    return "".join(out)


def line_of(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def server_routes() -> list[str]:
    txt = SERVER.read_text(encoding="utf-8")
    return [re.sub(r"\{[^}]+\}", "{}", r)
            for r in re.findall(r'@app\.(?:get|post|put|delete|patch)\(\s*"([^"]+)"', txt)]


def route_exists(path: str, routes: list[str]) -> bool:
    p = path.split("?")[0].split("#")[0]
    p = re.sub(r"\$\{[^}]+\}", "{}", p)
    return p in routes or any(r.rstrip("/") == p.rstrip("/") for r in routes)


def defined_names(clean: str) -> set[str]:
    names = set(re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", clean))
    names |= set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=", clean))
    for m in re.finditer(r"\(([^()]*)\)\s*(?:=>|\{)", clean):
        for p in m.group(1).split(","):
            p = p.strip().split("=")[0].strip().lstrip(".")
            if re.fullmatch(r"[A-Za-z_$][\w$]*", p or ""):
                names.add(p)
    for m in re.finditer(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*=>", clean):
        names.add(m.group(1))
    for m in re.finditer(r"\bcatch\s*\(\s*([A-Za-z_$][\w$]*)", clean):
        names.add(m.group(1))
    return names


def check_page(name: str, html_path: Path, js_paths: list[Path], routes: list[str]) -> None:
    html = html_path.read_text(encoding="utf-8")
    ids_in_html = set(re.findall(r'id="([^"]+)"', html))

    raw_all = ""
    clean_all = ""
    for jp in js_paths:
        raw = jp.read_text(encoding="utf-8")
        raw_all += raw + "\n"
        clean_all += strip_js_noise(raw) + "\n"

    defined = defined_names(clean_all)
    # نام‌هایی که با typeof guard شده‌اند روی صفحهٔ دیگر ممکن است نباشند — مجاز
    defined |= set(re.findall(r"typeof\s+([A-Za-z_$][\w$]*)\s*===", clean_all))

    decls = re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", clean_all)
    seen: dict[str, int] = {}
    for fn in decls:
        seen[fn] = seen.get(fn, 0) + 1
    for fn, cnt in seen.items():
        if cnt > 1:
            fail(name, "bundle", f"تابع `{fn}` {cnt} بار تعریف شده (سایه‌اندازی)")

    reported: set[str] = set()
    for m in re.finditer(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(", clean_all):
        fn = m.group(1)
        if fn in KEYWORDS or fn in BUILTINS or fn in defined or fn in reported:
            continue
        reported.add(fn)
        fail(name, f"bundle:{line_of(clean_all, m.start())}",
             f"فراخوانی تابع تعریف‌نشدهٔ {fn}()")

    ids_made_in_js = set(re.findall(r"\.id\s*=\s*['\"]([^'\"]+)['\"]", raw_all))
    ids_made_in_js |= set(re.findall(r'id="([^"]+)"', raw_all))
    ids_made_in_js |= set(re.findall(r"id='([^']+)'", raw_all))
    # شناسه‌های ساخته‌شده با پیشوند (مثل plateInputHtml('pi-manual') و $('#pi-' + n))
    made_prefixes = set(re.findall(r"\$\('#([\w-]+)'\s*\+", raw_all))
    made_prefixes |= set(re.findall(r"plateInputHtml\('([\w-]+)'\)", raw_all))
    seen_ids: set[str] = set()
    for m in re.finditer(r"\$\('#([\w-]+)'\)(?!\?\.)|\$\$\('#([\w-]+)'\)", raw_all):
        el = m.group(1) or m.group(2)
        if el in seen_ids:
            continue
        seen_ids.add(el)
        if el not in ids_in_html and el not in ids_made_in_js \
                and not any(el.startswith(p) for p in made_prefixes):
            fail(name, f"bundle:{line_of(raw_all, m.start())}",
                 f"شناسهٔ #{el} نه در {html_path.name} است نه در JS ساخته می‌شود")

    for m in re.finditer(r"""api\(\s*(?:'([^']+)'|"([^"]+)"|`([^`]+)`)""", raw_all):
        p = next(g for g in m.groups() if g is not None)
        if p.startswith("/api") and not route_exists(p, routes):
            fail(name, f"bundle:{line_of(raw_all, m.start())}",
                 f"مسیر API ناموجود در سرور: {p}")

    for m in re.finditer(r'on\w+="([A-Za-z_$][\w$]*)\(', html):
        fn = m.group(1)
        if fn not in defined and fn not in BUILTINS:
            fail(name, html_path.name, f"هندلر inline تابع تعریف‌نشدهٔ {fn}()")

    print(f"[{name}] {len(defined)} نام تعریف‌شده · {len(ids_in_html)} شناسه در HTML · "
          f"{len(routes)} مسیر API")


def main() -> int:
    routes = server_routes()
    for name, html, js in PAGES:
        check_page(name, html, js, routes)

    bundle_easy = ""
    for p in (ROOT / "static" / "js" / "core.js", ROOT / "static" / "js" / "easy.js"):
        bundle_easy += p.read_text(encoding="utf-8")
    if "getUserMedia" not in bundle_easy:
        fail("easy", "bundle", "هیچ فراخوانی getUserMedia در باندل حالت ساده نیست")

    if errors:
        print("\nخطاها:")
        for e in errors:
            print("  ✗", e)
        print(f"\n✗ {len(errors)} خطا")
        return 1
    print("\n✓ همهٔ بررسی‌های ایستا درست است")
    return 0


if __name__ == "__main__":
    sys.exit(main())
