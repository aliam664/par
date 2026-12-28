"""
diagnose-relay.py — تشخیص حرفه‌ای نوع ماژول رلهٔ راهبند (نسخهٔ ۲)
--------------------------------------------------------------------
این برنامه دقیقاً مشخص می‌کند رلهٔ راهبند با ۰ ولت (GND) روشن می‌شود یا با ۵ ولت،
و هم‌زمان توضیح می‌دهد کل سیستم چطور کار می‌کند.

چرا «تشخیص» لازم است؟
  ماژول‌های رله دو جورند: اکتیو-لو (با ۰ ولت روشن) و اکتیو-های (با ۵ ولت روشن).
  آردوینو خودش نمی‌تواند بفهمد رله تق زده یا نه (سیمی از رله به آردوینو برنمی‌گردد)،
  پس برنامه هر حالت را جدا جدا و طولانی (۳ ثانیه) روشن می‌کند و شما با
  چشم/گوش جواب می‌دهید (چراغ روشن شد؟ صدای تق آمد؟)؛ برنامه از روی دو جواب،
  نوع رله را قطعی مشخص می‌کند، توضیح کامل می‌دهد و گزارش قابل ذخیره می‌سازد.

روند ویزارد:
  ۰) معرفی و نمودار مسیر (دکمه ← USB ← آردوینو ← رله ← کنتاکت ← راهبند)
  ۱) انتخاب پورت + تست اتصال (PING و INFO: نسخهٔ فریمور و STEP_MODE خوانده می‌شود)
  ۲) چک‌لیست ایمنی (سیم‌کشی و خالی‌بودن مسیر بوم) — تا تیک نخورد تست شروع نمی‌شود
  ۳) تست دو مرحله‌ای: TESTLOW 3000 (فقط ۰ ولت) و TESTHIGH 3000 (فقط ۵ ولت)،
     با شمارش معکوس، نوار پیشرفت، نمودار ماژول و دکمهٔ لغو (TESTOFF)
  ۴) نتیجه + توضیح + ذخیرهٔ گزارش (فایل diagnose-report-*.md) و کپی نتیجه

⚠️ در مرحله‌ای که رله تق بزند، راهبند یک پله حرکت می‌کند — طبیعی است.

پیش‌نیازها:
  * فریمور barrier-arduino.ino نسخهٔ ۲.۳ یا بالاتر با STEP_MODE=true روی آردوینو
    (در زیپ پروژه آماده است؛ برنامه با INFO نسخه را چک می‌کند).
  * کتابخانهٔ pyserial:  pip install pyserial

اجرا:  python diagnose-relay.py
"""

import json
import threading
import time
from datetime import datetime
from pathlib import Path

# ── تنظیمات ───────────────────────────────────────────────────────────────────
PORT = "COM5"          # پورت سریال پیش‌فرض آردوینو در ویندوز
BAUD = 115200          # باید با فریمور یکی باشد
TEST_MS = 3000         # هر مرحلهٔ تست چقدر طول بکشد (۳ ثانیه فرصت نگاه‌کردن)

_ser = None            # اتصال سریال (بین مراحل بسته می‌ماند تا پورت آزاد بماند)

_HERE = Path(__file__).resolve().parent
CONFIG_PATH = _HERE / "diagnose-relay-config.json"   # آخرین پورت انتخاب‌شده
LOG_PATH = _HERE / "diagnose-relay.log"              # ثبت اتفاق‌ها برای عیب‌یابی
HISTORY_PATH = _HERE / "diagnose-history.json"       # تاریخچهٔ تشخیص‌های قبلی


def log_event(msg):
    """یک خط در فایل لاگ کنار برنامه می‌نویسد (خطای لاگ برنامه را نمی‌خواباند)."""
    try:
        line = f"{datetime.now().isoformat(timespec='seconds')}  {msg}\n"
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def load_saved_port():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return str(json.load(f).get("port") or "")
    except Exception:
        return ""


def save_port(port):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"port": port}, f)
    except Exception:
        pass


def find_ports_detailed():
    """فهرست (device, برچسب نمایشی) پورت‌ها؛ آردوینو/USB اول فهرست می‌آید."""
    try:
        from serial.tools import list_ports
        ports = list(list_ports.comports())
    except Exception:
        return []
    keys = ("arduino", "ch340", "ch341", "usb serial", "usb-serial", "wch",
            "ftdi", "cp210", "silabs", "prolific", "atmel", "atmega")

    def score(p):
        blob = " ".join(str(getattr(p, a, "") or "") for a in
                        ("description", "manufacturer", "product", "hwid")).lower()
        return (0 if any(k in blob for k in keys) else 1, str(getattr(p, "device", "")))

    out = []
    for p in sorted(ports, key=score):
        dev = str(getattr(p, "device", "") or "")
        if not dev:
            continue
        desc = (str(getattr(p, "description", "") or "") or
                str(getattr(p, "product", "") or "") or
                str(getattr(p, "manufacturer", "") or "") or "پورت سریال")
        out.append((dev, f"{dev} — {desc}"))
    return out


def find_ports():
    """فقط نام پورت‌ها (برای سازگاری با کدهای قبلی)."""
    return [d for d, _ in find_ports_detailed()]


def best_port():
    """احتمالاً پورت آردوینو: پورت ذخیره‌شدهٔ قبلی (اگر هنوز هست)، وگرنه اولین USB."""
    ports = find_ports()
    saved = load_saved_port()
    if saved and saved in ports:
        return saved
    return ports[0] if ports else (saved or PORT)


def get_serial(port):
    """اتصال به آردوینو را باز می‌کند (باز شدن پورت، آردوینو را ری‌ست می‌کند؛ صبر برای بوت)."""
    global _ser
    if _ser is not None and getattr(_ser, "is_open", True):
        return _ser
    import serial  # داخلی تا نبودن pyserial جلوی بازشدن برنامه را نگیرد

    _ser = serial.Serial(port, BAUD, timeout=1.0)
    time.sleep(2.0)  # آردوینو با بازشدن پورت ری‌ست می‌شود؛ باید بوت شود
    try:
        _ser.reset_input_buffer()
    except Exception:
        pass
    return _ser


def close_serial():
    """اتصال سریال را می‌بندد تا پورت آزاد شود (برنامه‌های دیگر گیر نکنند)."""
    global _ser
    if _ser is not None:
        try:
            _ser.close()
        except Exception:
            pass
        _ser = None


def _cmd(ser, line):
    """یک خط فرمان می‌فرستد و آخرین خط پاسخ را برمی‌گرداند ('' یعنی بدون پاسخ)."""
    ser.write((line + "\n").encode("ascii"))
    ser.flush()
    try:
        data = ser.readline().decode("ascii", "ignore").strip()
    except Exception:
        return ""
    return data.splitlines()[-1].strip() if data else ""


def _parse_info(line):
    """پاسخ INFO فریمور („INFO FW=2.3.0 STEP_MODE=1 TEST=1“) را به dict تبدیل می‌کند."""
    if not line.upper().startswith("INFO"):
        return {}
    info = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            info[k.strip().upper()] = v.strip()
    return info


def _open_or_none(port):
    """اتصال را باز می‌کند؛ در خطا (ok=False, msg, {}) برمی‌گرداند."""
    try:
        return True, "", get_serial(port)
    except ImportError:
        log_event(f"[{port}] pyserial نصب نیست")
        return False, "کتابخانهٔ pyserial نصب نیست — دستور: pip install pyserial", None
    except Exception as exc:
        log_event(f"[{port}] باز نشدن پورت: {exc}")
        return False, f"پورت {port} باز نشد ({exc}) — کابل USB و شمارهٔ COM را بررسی کنید", None


def check_connection(port):
    """تست کامل اتصال: PING + خواندن INFO فریمور (نسخه و STEP_MODE). پورت آزاد می‌شود.

    برمی‌گرداند: (موفق؟, پیام, info) — info خالی یعنی فریمور INFO ندارد (قدیمی است).
    """
    ok, msg, ser = _open_or_none(port)
    if not ok:
        return False, msg, {}
    try:
        pong = _cmd(ser, "PING")
        if not pong.upper().startswith("PONG"):
            log_event(f"[{port}] پاسخ PING: «{pong or 'بدون پاسخ'}»")
            return False, (f"آردوینو به تست اتصال جواب نداد («{pong or 'بدون پاسخ'}») — "
                           "مطمئن شوید روی این پورت همان آردوینو با فریمور barrier-arduino "
                           "و سرعت 115200 است (در Arduino IDE برنامهٔ دیگری Serial Monitor را باز نکرده باشد)"), {}
        info = _parse_info(_cmd(ser, "INFO"))
    finally:
        close_serial()

    if not info:
        log_event(f"[{port}] فریمور INFO ندارد — نسخهٔ قدیمی")
        return False, ("آردوینو جواب داد ولی فریمور قدیمی است و خودش را معرفی نمی‌کند (INFO) — "
                       "فایل barrier-arduino.ino جدید داخل زیپ پروژه (نسخهٔ ۲.۳) را با Arduino IDE آپلود کنید"), {}
    if info.get("STEP_MODE") != "1":
        log_event(f"[{port}] STEP_MODE خاموش است: {info}")
        return False, (f"فریمور نسخهٔ {info.get('FW', '?')} روی برد هست ولی STEP_MODE خاموش است — "
                       "فایل arduino/barrier-arduino داخل زیپ پروژه را آپلود کنید (در آن از اول روشن تنظیم شده)"), info
    log_event(f"[{port}] اتصال سالم — {info}")
    return True, f"اتصال سالم است — فریمور نسخهٔ {info.get('FW', '?')}، حالت پله‌ای روشن، آمادهٔ تست ✓", info


TEST_COMMANDS = {
    "LOW": f"TESTLOW {TEST_MS}",    # پایهٔ ۱۲ فقط ۰ ولت، ۳ ثانیه
    "HIGH": f"TESTHIGH {TEST_MS}",  # پایهٔ ۱۲ فقط ۵ ولت، ۳ ثانیه
    "OFF": "TESTOFF",               # رها کردن فوری پایه
}


def send_test(port, which):
    """ارسال فرمان مرحلهٔ تست (با PING قبلی)؛ پورت در پایان آزاد می‌شود.

    برمی‌گرداند: (موفق؟, پیام) — پاسخ BUSY یعنی فرمان قبلی هنوز تمام نشده.
    """
    line = TEST_COMMANDS[which]
    ok, msg, ser = _open_or_none(port)
    if not ok:
        return False, msg
    try:
        pong = _cmd(ser, "PING")
        if not pong.upper().startswith("PONG"):
            log_event(f"[{port}] پاسخ PING: «{pong or 'بدون پاسخ'}»")
            return False, (f"آردوینو به تست اتصال جواب نداد («{pong or 'بدون پاسخ'}») — "
                           "مطمئن شوید روی این پورت همان آردوینو با فریمور barrier-arduino "
                           "و سرعت 115200 است")
        reply = _cmd(ser, line)
    finally:
        close_serial()

    if reply.startswith("OK"):
        log_event(f"[{port}] فرمان {line} ارسال شد (OK)")
        return True, f"فرمان {line} ارسال شد"
    if reply.startswith("BUSY"):
        log_event(f"[{port}] پاسخ BUSY به {line}")
        return False, "آردوینو هنوز مشغول فرمان قبلی است — چند لحظه صبر کنید و دوباره تلاش کنید"
    if "ERR" in reply.upper():
        log_event(f"[{port}] پاسخ ERR به {line} — STEP_MODE روی برد روشن نیست")
        return False, ("آردوینو جواب داد ولی فرمان تست را قبول نکرد (ERR) — روی برد باید فریمور "
                       "barrier-arduino.ino با STEP_MODE=true آپلود شده باشد؛ "
                       "در زیپ پروژه همین‌طور آماده است، فقط Upload کنید")
    log_event(f"[{port}] پاسخ نامشخص به {line}: «{reply or 'بدون پاسخ'}»")
    return False, f"پاسخ نامشخص از آردوینو: «{reply or 'بدون پاسخ'}» — دوباره تلاش کنید"


def conclude(low_clicked, high_clicked):
    """از روی دو جواب کاربر، نوع رله و توضیح کاملش را برمی‌گرداند (منطق خالص، قابل تست).

    برمی‌گرداند: dict با کلیدهای kind / title / detail / action
    """
    if low_clicked and not high_clicked:
        return {
            "kind": "active_low",
            "title": "نتیجه: رلهٔ شما اکتیو-لو است (با ۰ ولت کار می‌کند)",
            "detail": (
                "رله وقتی تق زد که پایهٔ ۱۲ آردوینو ۰ ولت شد — یعنی مثل وصل‌کردن سیم IN "
                "به GND یا پایهٔ ۱۳. اسم فنی‌اش Active-Low است.\n"
                "در برنامهٔ دکمه، فریمور همین حالت را اول امتحان می‌کند، پس تق باید فوری "
                "بیاید و مکث یک‌ثانیه‌ای نداشته باشید."
            ),
            "action": "کاری لازم نیست؛ با همین فریمور و برنامهٔ دکمه ادامه دهید.",
        }
    if high_clicked and not low_clicked:
        return {
            "kind": "active_high",
            "title": "نتیجه: رلهٔ شما اکتیو-های است (با ۵ ولت کار می‌کند)",
            "detail": (
                "رله وقتی تق زد که پایهٔ ۱۲ آردوینو ۵ ولت شد — یعنی مثل دست زدن سیم IN "
                "به 5V. اسم فنی‌اش Active-High است.\n"
                "در برنامهٔ دکمه، فریمور هر بار اول ۰ ولت (بی‌اثر روی رلهٔ شما) و بعد "
                "۵ ولت می‌فرستد؛ برای همین تق با حدود یک ثانیه مکث می‌آید — طبیعی است."
            ),
            "action": "اگر می‌خواهید این مکث حذف شود، بگویید تا فریمور مخصوص رلهٔ شما را بسازم که فقط ۵ ولت بفرستد و تق فوری بیاید.",
        }
    if not low_clicked and not high_clicked:
        return {
            "kind": "none",
            "title": "نتیجه: در هیچ‌کدام تق نزد — برق ماژول رسیده؟",
            "detail": (
                "نه با ۰ ولت و نه با ۵ ولت رله تق نزد؛ یعنی احتمالاً خودِ ماژول برق ندارد "
                "و اصلاً زنده نیست، نه این‌که نوعش اشتباه باشد.\n"
                "این‌ها را چک کنید:\n"
                "• سیم قرمز ماژول (VCC) روی پایهٔ 5V آردوینو و سیم آبی (GND) روی GND باشد.\n"
                "• جامپر کوچک کنار VCC روی ماژول (JD-VCC) سر جایش و سفت باشد.\n"
                "• سیم سبز (IN) محکم روی پایهٔ ۱۲ (D12) آردوینو باشد.\n"
                "• جامپر دستی بین پایهٔ ۱۲ و ۱۳ برداشته شده باشد."
            ),
            "action": "چک‌لیست برق ماژول را انجام دهید، بعد تست را دوباره بگیرید. اگر باز هم نزد، از سمت چپ ماژول یک عکس نزدیک بفرستید.",
        }
    return {
        "kind": "both",
        "title": "نتیجه: در هر دو حالت تق زد — یک جای سیم‌کشی را چک کنید",
        "detail": (
            "یک ماژول سالم فقط با یکی از ۰ ولت یا ۵ ولت روشن می‌شود. تق زدن در هر دو یعنی "
            "احتمالاً سیم IN درست وصل نیست (آزاد است یا روی پایهٔ اشتباه)، یا ماژول خراب است.\n"
            "چک کنید:\n"
            "• سیم سبز (IN) حتماً محکم روی پایهٔ ۱۲ (D12) باشد — نه ۱۳ و نه جای دیگر.\n"
            "• جامپر دستی بین ۱۲ و ۱۳ برداشته شده باشد."
        ),
        "action": "سیم IN روی پایهٔ ۱۲ را اصلاح کنید و تست را دوباره بگیرید.",
    }


def build_report(port, info, low_clicked, high_clicked, conclusion, when=None):
    """گزارش کامل تشخیص را به صورت متن Markdown می‌سازد (منطق خالص، قابل تست)."""
    when = when or datetime.now()
    fw = info.get("FW", "?") if info else "?"
    step = info.get("STEP_MODE", "?") if info else "?"
    lines = [
        "# گزارش تشخیص نوع رلهٔ راهبند",
        "",
        f"- **تاریخ و ساعت:** {when.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **پورت سریال:** {port}",
        f"- **فریمور آردوینو:** نسخهٔ {fw} (STEP_MODE={step})",
        f"- **مدت هر مرحلهٔ تست:** {TEST_MS} میلی‌ثانیه",
        "",
        "## جواب تست‌ها",
        "",
        f"- مرحلهٔ LOW (پایهٔ ۱۲ فقط ۰ ولت، مثل IN به GND/۱۳): **{'تق زد ✓' if low_clicked else 'تق نزد ✗'}**",
        f"- مرحلهٔ HIGH (پایهٔ ۱۲ فقط ۵ ولت، مثل IN به 5V): **{'تق زد ✓' if high_clicked else 'تق نزد ✗'}**",
        "",
        "## نتیجه",
        "",
        f"**{conclusion['title']}**",
        "",
        conclusion["detail"],
        "",
        "## کار بعدی پیشنهادی",
        "",
        conclusion.get("action", ""),
        "",
        "---",
        "این گزارش با diagnose-relay.py ساخته شده است. راهنمای کامل: فایل «توضیح-کارکرد-رله.md»",
        "",
    ]
    return "\n".join(lines)


def save_report(text, folder=None):
    """گزارش را با نام زمان‌دار کنار برنامه ذخیره می‌کند؛ مسیر فایل را برمی‌گرداند."""
    folder = Path(folder) if folder else _HERE
    path = folder / f"diagnose-report-{datetime.now():%Y%m%d-%H%M%S}.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _read_history():
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return [data] if isinstance(data, dict) else []
    except Exception:
        return []


def save_history(entry):
    """نتیجهٔ تشخیص را به تاریخچه اضافه می‌کند."""
    hist = _read_history()
    hist.append(entry)
    try:
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(hist[-20:], f, ensure_ascii=False, indent=1)  # فقط ۲۰ تای آخر بماند
    except Exception:
        pass


def load_history():
    """آخرین تشخیص ذخیره‌شده را برمی‌گرداند (یا None اگر چیزی نیست)."""
    hist = _read_history()
    return hist[-1] if hist else None


def _beep(freq=880, dur_ms=140):
    """صدای بوق کوتاه هنگام تمام‌شدن شمارش (فقط ویندوز؛ در خطا بی‌صدا رد می‌شود)."""
    try:
        import winsound
        winsound.Beep(freq, dur_ms)
    except Exception:
        pass


HOW_IT_WORKS = (
    "رله‌ها دو جورند: بعضی با ۰ ولت (GND) روشن می‌شوند، بعضی با ۵ ولت. "
    "این ویزارد هر حالت را ۳ ثانیه جدا روی پایهٔ ۱۲ امتحان می‌کند؛ شما به ماژول نگاه "
    "می‌کنید (چراغ/صدای تق) و جواب می‌دهید. در پایان، نوع رله قطعی مشخص و گزارشش ذخیره می‌شود.\n"
    "مسیر کار: دکمهٔ برنامه ← USB ← آردوینو (پایهٔ ۱۲) ← ورودی IN ماژول ← تق رله ← "
    "کنتاکت COM/NO مثل یک شستی دستی ← راهبند یک پله حرکت می‌کند."
)

SAFETY_ITEMS = [
    "سیم قرمز ماژول روی 5V و سیم آبی روی GND آردوینو وصل است.",
    "جامپر کوچک کنار VCC روی ماژول (JD-VCC) سر جایش و سفت است.",
    "سیم سبز (IN) محکم روی پایهٔ ۱۲ است و جامپر دستی ۱۲–۱۳ برداشته شده.",
    "مسیر بوم خالی است و می‌دانم در تست، بوم یک پله حرکت می‌کند.",
]


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """مستطیل گوشه‌گرد روی Canvas (با چندضلعی نرم‌شده)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def build_gui(win):
    """ویزارد چهارمرحله‌ای تشخیص: معرفی ← اتصال ← ایمنی ← تست ← نتیجه + پنل رویدادها."""
    import tkinter as tk
    from tkinter import ttk

    win.title("تشخیص نوع رلهٔ راهبند — نسخهٔ حرفه‌ای")
    win.geometry("560x690")
    win.configure(bg="#eef2f5")

    state = {"stage": None, "low": None, "high": None, "busy": False,
             "cancelled": False, "run_id": 0, "info": {}, "port": "",
             "conclusion": None, "report": ""}

    # ── سربرگ مراحل + بدنهٔ صفحه‌ها + پنل رویدادها (پایین، همیشه دیده می‌شود) ──
    steps_lbl = tk.Label(win, text="", bg="#263238", fg="white",
                         font=("Tahoma", 11, "bold"), pady=7)
    steps_lbl.pack(fill="x")

    body = tk.Frame(win, bg="#eef2f5")
    body.pack(fill="both", expand=True)

    log_frame = tk.Frame(win, bg="#eef2f5")
    log_frame.pack(fill="x", padx=14, pady=(0, 8))
    tk.Label(log_frame, text="رویدادها:", bg="#eef2f5", fg="#546e7a",
             font=("Tahoma", 9, "bold"), anchor="w").pack(fill="x")
    log_text = tk.Text(log_frame, height=5, font=("Tahoma", 9), bg="#ffffff",
                       fg="#37474f", relief="solid", bd=1, wrap="word")
    log_text.pack(fill="x")
    log_text.config(state="disabled")

    def append_log(msg):
        log_text.config(state="normal")
        log_text.insert("end", f"[{datetime.now():%H:%M:%S}] {msg}\n")
        log_text.see("end")
        log_text.config(state="disabled")

    pages = {}
    STEP_TITLES = {
        "intro": "مرحلهٔ ۰ از ۴ — معرفی و نحوهٔ کار",
        "conn": "مرحلهٔ ۱ از ۴ — انتخاب پورت و تست اتصال",
        "safety": "مرحلهٔ ۲ از ۴ — چک‌لیست ایمنی",
        "test": "مرحلهٔ ۳ از ۴ — تست رله: LOW و HIGH",
        "result": "مرحلهٔ ۴ از ۴ — نتیجه و گزارش",
    }

    def show(name):
        for f in pages.values():
            f.pack_forget()
        pages[name].pack(fill="both", expand=True, padx=16, pady=10)
        steps_lbl.config(text=STEP_TITLES[name])
        state["page"] = name

    def new_page(name):
        f = tk.Frame(body, bg="#eef2f5")
        pages[name] = f
        return f

    def nav_row(page, back_cmd=None, next_btn=None):
        row = tk.Frame(page, bg="#eef2f5")
        row.pack(fill="x", pady=(10, 0))
        if back_cmd:
            tk.Button(row, text="‹ برگشت", font=("Tahoma", 11),
                      command=back_cmd).pack(side="left")
        if next_btn:
            next_btn.pack(side="right")
        return row

    def big_btn(page, text, cmd, color="#2e9e4f"):
        return tk.Button(page, text=text, bg=color, fg="white",
                         font=("Tahoma", 13, "bold"), activebackground=color,
                         pady=7, command=cmd)

    # ══════════ صفحهٔ معرفی ══════════
    p_intro = new_page("intro")
    tk.Label(p_intro, text="تشخیص نوع رلهٔ راهبند", bg="#eef2f5", fg="#263238",
             font=("Tahoma", 16, "bold")).pack(pady=(2, 6))
    tk.Label(p_intro, text=HOW_IT_WORKS, bg="#eef2f5", fg="#37474f", wraplength=510,
             justify="right", font=("Tahoma", 11)).pack(fill="x")

    # نمودار مسیر (کامپیوتر ← آردوینو ← رله ← کنتاکت ← راهبند)
    art = tk.Canvas(p_intro, width=520, height=96, bg="#eef2f5", highlightthickness=0)
    art.pack(pady=(10, 2))
    boxes = [("کامپیوتر\nدکمه", "#546e7a"), ("آردوینو\nD12", "#1565c0"),
             ("ماژول رله\nIN", "#6a1b9a"), ("کنتاکت\nCOM/NO", "#ef6c00"),
             ("راهبند\nSTART", "#2e7d32")]
    bw, gap, total = 92, 14, 0
    total = bw * len(boxes) + gap * (len(boxes) - 1)
    x = (520 - total) // 2
    for i, (txt, col) in enumerate(boxes):
        _round_rect(art, x, 26, x + bw, 74, 10, fill=col, outline="")
        art.create_text(x + bw // 2, 50, text=txt, fill="white",
                        font=("Tahoma", 10, "bold"))
        if i < len(boxes) - 1:
            art.create_line(x + bw + 2, 50, x + bw + gap - 2, 50, fill="#78909c", width=2)
            art.create_polygon([x + bw + gap - 2, 50, x + bw + gap - 7, 46,
                                x + bw + gap - 7, 54], fill="#78909c")
        x += bw + gap
    art.create_text(260, 88, text="هر کلیک: پایهٔ ۱۲ یک پالس می‌خورد ← رله تق می‌زند ← راهبند یک پله جلو می‌رود",
                    fill="#546e7a", font=("Tahoma", 9))

    prev = load_history()
    prev_lbl = tk.Label(p_intro, text="", bg="#eef2f5", fg="#1565c0", wraplength=510,
                        justify="right", font=("Tahoma", 10))
    prev_lbl.pack(fill="x", pady=(6, 0))
    if prev:
        prev_lbl.config(text=f"آخرین تشخیص شما: {prev.get('title', '')} — {prev.get('when', '')}\n"
                             "اگر سخت‌افزار عوض نشده، همین نتیجه درست است و لازم نیست تست بگیرید.")
        append_log(f"تشخیص قبلی یافت شد: {prev.get('kind')} در {prev.get('when')}")

    intro_next = big_btn(p_intro, "شروع تشخیص ‹", lambda: show("conn"))
    nav_row(p_intro, next_btn=intro_next)

    # ══════════ صفحهٔ اتصال ══════════
    p_conn = new_page("conn")
    tk.Label(p_conn, text="پورت سریال آردوینو:", bg="#eef2f5", anchor="w",
             font=("Tahoma", 11)).pack(fill="x", pady=(2, 0))
    port_var = tk.StringVar()
    combo = ttk.Combobox(p_conn, textvariable=port_var, font=("Consolas", 11))
    combo.pack(fill="x", pady=(2, 4))
    label_to_device = {}

    def refresh_ports():
        label_to_device.clear()
        details = find_ports_detailed()
        labels = []
        for dev, lbl in details:
            label_to_device[lbl] = dev
            labels.append(lbl)
        combo.configure(values=labels or [PORT])
        cur = label_to_device.get(port_var.get(), "")
        want = best_port()
        if cur not in labels:
            port_var.set(next((l for d, l in details if d == want), want))

    def selected_device():
        lbl = port_var.get().strip()
        return label_to_device.get(lbl, lbl) or PORT

    tk.Button(p_conn, text="به‌روزرسانی فهرست پورت‌ها", font=("Tahoma", 10),
              command=refresh_ports).pack(pady=(0, 8))
    refresh_ports()

    lamp = tk.Canvas(p_conn, width=24, height=24, bg="#eef2f5", highlightthickness=0)
    lamp.pack()
    conn_status = tk.Label(p_conn, text="هنوز تست اتصال انجام نشده است", bg="#eef2f5",
                           fg="#546e7a", wraplength=510, justify="right", font=("Tahoma", 11))
    conn_status.pack(fill="x", pady=(2, 6))

    def set_lamp(color):
        lamp.delete("all")
        lamp.create_oval(4, 4, 20, 20, fill=color, outline="#90a4ae")

    set_lamp("#b0bec5")

    def on_check():
        port = selected_device()
        state["port"] = port
        conn_status.config(text="در حال تست اتصال به آردوینو…", fg="#546e7a")

        def worker():
            ok, msg, info = check_connection(port)
            win.after(0, on_checked, ok, msg, info)

        threading.Thread(target=worker, daemon=True).start()

    def on_checked(ok, msg, info):
        state["info"] = info or {}
        if ok:
            set_lamp("#2e9e4f")
            conn_status.config(text="✓ " + msg, fg="#137333")
            conn_next.config(state="normal")
            save_port(state["port"])
            append_log(f"اتصال به {state['port']} سالم — فریمور {info.get('FW', '?')}")
        else:
            set_lamp("#d32f2f")
            conn_status.config(text="✗ " + msg, fg="#b3261e")
            conn_next.config(state="disabled")
            append_log(f"تست اتصال به {state['port']} ناموفق بود")

    conn_check_btn = big_btn(p_conn, "تست اتصال (PING + INFO)", on_check, "#1565c0")
    conn_check_btn.pack(fill="x", pady=(0, 4))
    conn_next = big_btn(p_conn, "ادامه ‹", lambda: show("safety"))
    conn_next.config(state="disabled")
    nav_row(p_conn, back_cmd=lambda: show("intro"), next_btn=conn_next)

    # ══════════ صفحهٔ ایمنی ══════════
    p_safe = new_page("safety")
    tk.Label(p_safe, text="قبل از تست، این چهار مورد را چک کن و تیک بزن:",
             bg="#eef2f5", fg="#263238", justify="right", anchor="w",
             font=("Tahoma", 12, "bold")).pack(fill="x", pady=(2, 8))
    check_vars = []
    for item in SAFETY_ITEMS:
        v = tk.BooleanVar(value=False)
        check_vars.append(v)
        tk.Checkbutton(p_safe, text=item, variable=v, bg="#eef2f5",
                       font=("Tahoma", 11), anchor="w", justify="left",
                       wraplength=500).pack(fill="x", pady=2)
    tk.Label(p_safe, text="⚠️ در طول تست، در مرحله‌ای که رله تق بزند بوم یک پله حرکت می‌کند.",
             bg="#eef2f5", fg="#b3261e", font=("Tahoma", 11, "bold"),
             wraplength=510, justify="right").pack(fill="x", pady=(10, 0))

    def on_safety_toggle(*_a):
        start_btn.config(state="normal" if all(v.get() for v in check_vars) else "disabled")

    for v in check_vars:
        v.trace_add("write", on_safety_toggle)

    def on_start_test():
        state.update({"low": None, "high": None, "cancelled": False})
        show("test")
        append_log("تست شروع شد")
        run_stage("LOW")

    start_btn = big_btn(p_safe, "شروع تست رله", on_start_test)
    start_btn.config(state="disabled")
    nav_row(p_safe, back_cmd=lambda: show("conn"), next_btn=start_btn)
    on_safety_toggle()

    # ══════════ صفحهٔ تست ══════════
    p_test = new_page("test")
    stage_lbl = tk.Label(p_test, text="", bg="#eef2f5", fg="#263238",
                         font=("Tahoma", 14, "bold"))
    stage_lbl.pack(pady=(2, 4))

    # نمای ماژول رله: رنگ LED فقط «فرمان روی پایهٔ ۱۲» را نشان می‌دهد، نه وضعیت واقعی رله
    mod = tk.Canvas(p_test, width=340, height=118, bg="#eef2f5", highlightthickness=0)
    mod.pack(pady=(0, 2))

    def draw_module(level):
        mod.delete("all")
        _round_rect(mod, 60, 10, 300, 92, 10, fill="#37474f", outline="")
        _round_rect(mod, 150, 22, 250, 64, 6, fill="#546e7a", outline="")
        mod.create_text(200, 43, text="RELAY", fill="white", font=("Consolas", 11, "bold"))
        led_color = {"LOW": "#42a5f5", "HIGH": "#ef5350"}.get(level, "#78909c")
        mod.create_oval(78, 30, 94, 46, fill=led_color, outline="#eceff1")
        mod.create_text(86, 60, text="LED\nفرمان", fill="#eceff1", font=("Tahoma", 8))
        for i, pin in enumerate(["VCC", "GND", "IN"]):
            y = 28 + i * 24
            mod.create_rectangle(52, y - 6, 60, y + 6, fill="#ffb300", outline="")
            mod.create_text(38, y, text=pin, fill="#37474f", font=("Consolas", 10, "bold"))
        mod.create_text(62, 6, text="سیم سبز IN ← پایهٔ ۱۲ آردوینو",
                        fill="#546e7a", font=("Tahoma", 9), anchor="w")
        mod.create_text(170, 106, text="LED بالا فقط «فرمان روی پایهٔ ۱۲» است؛ چراغ واقعی را روی ماژول ببین",
                        fill="#90a4ae", font=("Tahoma", 8), anchor="center")

    draw_module(None)

    status = tk.Label(p_test, text="", bg="#eef2f5", fg="#263238", wraplength=510,
                      justify="right", font=("Tahoma", 11))
    status.pack(fill="x", pady=(2, 4))
    progress = ttk.Progressbar(p_test, maximum=TEST_MS, length=500)
    progress.pack(fill="x", pady=(0, 2))
    count_lbl = tk.Label(p_test, text="", bg="#eef2f5", fg="#546e7a",
                         font=("Tahoma", 12, "bold"))
    count_lbl.pack(pady=(0, 4))

    ans_frame = tk.Frame(p_test, bg="#eef2f5")
    ans_frame.pack(pady=(0, 4))
    yes_btn = tk.Button(ans_frame, text="بله، تق زد / چراغ روشن شد", bg="#dcedc8",
                        fg="#137333", font=("Tahoma", 12, "bold"), state="disabled",
                        width=24, pady=7)
    yes_btn.pack(side="left", padx=4)
    no_btn = tk.Button(ans_frame, text="نه، هیچ اتفاقی نیفتاد", bg="#ffcdd2",
                       fg="#b3261e", font=("Tahoma", 12, "bold"), state="disabled",
                       width=24, pady=7)
    no_btn.pack(side="left", padx=4)

    cancel_btn = tk.Button(p_test, text="لغو تست", font=("Tahoma", 11),
                           fg="#b3261e")
    cancel_btn.pack(pady=(2, 0))

    stage_names = {
        "LOW": "۰ ولت (LOW — مثل وصل‌کردن سیم IN به GND یا پایهٔ ۱۳)",
        "HIGH": "۵ ولت (HIGH — مثل دست زدن سیم IN به 5V)",
    }
    stage_order = {"LOW": "مرحلهٔ ۱ از ۲", "HIGH": "مرحلهٔ ۲ از ۲"}

    def set_answers(enabled):
        s = "normal" if enabled else "disabled"
        yes_btn.config(state=s)
        no_btn.config(state=s)

    def fail(msg):
        state["busy"] = False
        state["run_id"] += 1
        set_answers(False)
        progress.config(value=0)
        count_lbl.config(text="")
        draw_module(None)
        status.config(text="✗ " + msg, fg="#b3261e")
        append_log("تست ناموفق ماند: " + msg)
        win.after(600, lambda: show("conn"))

    def countdown(run_id, which, remaining):
        if state.get("run_id") != run_id or state.get("page") != "test":
            return
        progress.config(value=TEST_MS - remaining)
        secs = -(-remaining // 1000)  # گرد به بالا
        count_lbl.config(text=f"⏳ {secs}… به ماژول رله نگاه کن و گوش بده")
        if remaining <= 0:
            draw_module(None)
            count_lbl.config(text="تمام شد! حالا جواب بده 👇")
            status.config(text="در این چند ثانیه چراغ ماژول روشن شد یا صدای تق شنیدی؟",
                          fg="#263238")
            _beep(1175, 160)
            set_answers(True)
            return
        win.after(100, countdown, run_id, which, max(0, remaining - 100))

    def staged(ok, msg, run_id, which):
        if state.get("run_id") != run_id:
            return
        if not ok:
            fail(msg)
            return
        draw_module(which)
        status.config(text=(f"پایهٔ ۱۲ الان {TEST_MS // 1000} ثانیه روی {stage_names[which]} است.\n"
                            "به ماژول نگاه کن: چراغ قرمز روشن شد یا صدای «تق» شنیدی؟"),
                      fg="#263238")
        append_log(f"مرحلهٔ {which} شروع شد ({stage_names[which]})")
        countdown(run_id, which, TEST_MS)

    def run_stage(which):
        state["run_id"] += 1
        run_id = state["run_id"]
        state["stage"] = which
        state["busy"] = True
        set_answers(False)
        progress.config(value=0)
        count_lbl.config(text="")
        stage_lbl.config(text=f"{stage_order[which]} — حالت {stage_names[which]}")
        status.config(text="در حال ارسال به آردوینو…", fg="#546e7a")
        draw_module(None)
        port = state["port"] or selected_device()

        def worker():
            ok, msg = send_test(port, which)
            win.after(0, staged, ok, msg, run_id, which)

        threading.Thread(target=worker, daemon=True).start()

    def on_answer(clicked):
        if state.get("page") != "test" or not state["busy"]:
            return
        set_answers(False)
        count_lbl.config(text="")
        which = state["stage"]
        state[which.lower()] = clicked
        _beep(880, 110)
        append_log(f"جواب مرحلهٔ {which}: {'تق زد' if clicked else 'تق نزد'}")
        run_id = state["run_id"]

        def proceed():
            if state.get("run_id") != run_id or state.get("page") != "test":
                return
            if which == "LOW":
                run_stage("HIGH")
            else:
                finish()

        win.after(900, proceed)

    def on_cancel():
        state["cancelled"] = True
        state["run_id"] += 1
        state["busy"] = False
        set_answers(False)
        draw_module(None)
        progress.config(value=0)
        count_lbl.config(text="")
        port = state["port"] or selected_device()

        def worker():
            send_test(port, "OFF")   # پایهٔ ۱۲ فوراً آزاد شود
            win.after(0, lambda: append_log("تست لغو شد؛ پایهٔ ۱۲ آزاد شد"))

        threading.Thread(target=worker, daemon=True).start()
        append_log("کاربر تست را لغو کرد")
        show("safety")

    def finish():
        state["busy"] = False
        c = conclude(bool(state["low"]), bool(state["high"]))
        state["conclusion"] = c
        entry = {"kind": c["kind"], "title": c["title"],
                 "when": datetime.now().strftime("%Y-%m-%d %H:%M"),
                 "port": state["port"], "fw": state["info"].get("FW", "?"),
                 "low": state["low"], "high": state["high"]}
        save_history(entry)
        state["report"] = build_report(state["port"], state["info"],
                                       bool(state["low"]), bool(state["high"]), c)
        log_event(f"نتیجهٔ تشخیص: {c['kind']} (LOW={state['low']} HIGH={state['high']})")
        show("result")
        fill_result(c)
        append_log("تست تمام شد — نتیجه: " + c["title"])
        _beep(1319, 200)

    yes_btn.config(command=lambda: on_answer(True))
    no_btn.config(command=lambda: on_answer(False))
    cancel_btn.config(command=on_cancel)

    # ══════════ صفحهٔ نتیجه ══════════
    p_res = new_page("result")
    verdict = tk.Label(p_res, text="", bg="#eef2f5", fg="#137333",
                       font=("Tahoma", 15, "bold"), wraplength=510, justify="right")
    verdict.pack(pady=(2, 6), fill="x")
    summary = tk.Label(p_res, text="", bg="#ffffff", fg="#263238", wraplength=500,
                       justify="right", font=("Tahoma", 11))
    summary.pack(fill="x", pady=(0, 8))
    detail_lbl = tk.Label(p_res, text="", bg="#eef2f5", fg="#37474f", wraplength=510,
                          justify="right", font=("Tahoma", 11))
    detail_lbl.pack(fill="x")
    action_lbl = tk.Label(p_res, text="", bg="#fff3e0", fg="#e65100", wraplength=500,
                          justify="right", font=("Tahoma", 11, "bold"))
    action_lbl.pack(fill="x", pady=(8, 0))
    res_msg = tk.Label(p_res, text="", bg="#eef2f5", fg="#546e7a",
                       font=("Tahoma", 10), wraplength=510, justify="right")
    res_msg.pack(fill="x", pady=(4, 0))

    VERDICT_COLORS = {"active_low": "#2e7d32", "active_high": "#1565c0",
                      "none": "#b3261e", "both": "#e65100"}

    def yn(v):
        return "تق زد ✓" if v else "تق نزد ✗"

    def fill_result(c):
        verdict.config(text=c["title"], fg=VERDICT_COLORS.get(c["kind"], "#263238"))
        summary.config(text=f"مرحلهٔ LOW (۰ ولت): {yn(state['low'])}   •   "
                            f"مرحلهٔ HIGH (۵ ولت): {yn(state['high'])}")
        detail_lbl.config(text=c["detail"])
        action_lbl.config(text="کار بعدی: " + c.get("action", ""))
        res_msg.config(text="")

    def on_save_report():
        try:
            path = save_report(state["report"])
            res_msg.config(text=f"✓ گزارش ذخیره شد:\n{path}", fg="#137333")
            append_log("گزارش ذخیره شد: " + path)
        except Exception as exc:
            res_msg.config(text=f"✗ ذخیرهٔ گزارش ناموفق بود: {exc}", fg="#b3261e")

    def on_copy():
        win.clipboard_clear()
        win.clipboard_append(state["report"])
        win.update()
        res_msg.config(text="✓ متن نتیجه کپی شد — می‌توانید جایی بچسبانید و بفرستید", fg="#137333")
        append_log("نتیجه کپی شد")

    btn_row = tk.Frame(p_res, bg="#eef2f5")
    btn_row.pack(fill="x", pady=(12, 0))
    tk.Button(btn_row, text="ذخیرهٔ گزارش", bg="#1565c0", fg="white",
              font=("Tahoma", 11, "bold"), command=on_save_report).pack(side="left", padx=3)
    tk.Button(btn_row, text="کپی نتیجه", font=("Tahoma", 11),
              command=on_copy).pack(side="left", padx=3)
    tk.Button(btn_row, text="تست دوباره", font=("Tahoma", 11),
              command=lambda: show("safety")).pack(side="left", padx=3)
    tk.Button(btn_row, text="بستن", font=("Tahoma", 11),
              command=win.destroy).pack(side="right", padx=3)

    def on_close():
        state["run_id"] += 1
        close_serial()
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)
    show("intro")
    append_log("برنامه آماده است")
    return {"pages": pages, "log": log_text, "state": state}


def main():
    import tkinter as tk

    win = tk.Tk()
    build_gui(win)
    win.mainloop()


if __name__ == "__main__":
    main()
