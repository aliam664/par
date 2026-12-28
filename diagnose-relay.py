"""
diagnose-relay.py — تشخیص نوع ماژول رلهٔ راهبند (اکتیو-لو یا اکتیو-های) + توضیح کارکرد
------------------------------------------------------------------------------------
این برنامه دقیقاً مشخص می‌کند رلهٔ شما با ۰ ولت (GND) روشن می‌شود یا با ۵ ولت، و
هم‌زمان توضیح می‌دهد کل سیستم چطور کار می‌کند.

چرا «تشخیص» لازم است؟
  ماژول‌های رله دو جورند:
    * اکتیو-لو: با ۰ ولت روی ورودی IN روشن می‌شوند (تق می‌زنند).
    * اکتیو-های: با ۵ ولت روی IN روشن می‌شوند.
  آردوینو خودش نمی‌تواند بفهمد رله تق زده یا نه (سیمی از رله به آردوینو برنمی‌گردد)،
  پس این برنامه هر حالت را جدا جدا و طولانی (۳ ثانیه) روشن می‌کند و شما با
  چشم/گوش جواب می‌دهید (چراغ روشن شد؟ صدای تق آمد؟)؛ برنامه از روی دو جواب،
  نوع رله را قطعی مشخص و توضیحش را نشان می‌دهد.

روند تست:
  1) اتصال با PING چک می‌شود.
  2) مرحلهٔ LOW: فرمان TESTLOW 3000 — پایهٔ ۱۲ آردوینو ۳ ثانیه ۰ ولت می‌شود
     (دقیقاً مثل وصل‌کردن دستی سیم IN به GND). شما نگاه می‌کنید.
  3) رها + مکث، بعد مرحلهٔ HIGH: فرمان TESTHIGH 3000 — پایهٔ ۱۲ سه ثانیه ۵ ولت
     (دقیقاً مثل دست زدن سیم IN به 5V). شما نگاه می‌کنید.
  4) نتیجه: هرکدام تق زد، همان نوع رلهٔ شماست.

⚠️ در مرحله‌ای که رله تق بزند، راهبند یک پله حرکت می‌کند — طبیعی است.

پیش‌نیازها:
  * فریمور barrier-arduino.ino (با STEP_MODE=true) روی آردوینو آپلود شده باشد
    (در زیپ پروژه آماده است). فرمان‌های TESTLOW/TESTHIGH فقط در STEP_MODE کار می‌کنند.
  * کتابخانهٔ pyserial:  pip install pyserial

اجرا:  python diagnose-relay.py
"""

import json
import threading
import time
from datetime import datetime
from pathlib import Path

# ── تنظیمات ───────────────────────────────────────────────────────────────────
PORT = "COM5"          # پورت سریال آردوینو در ویندوز
BAUD = 115200          # باید با فریمور یکی باشد
TEST_MS = 3000         # هر مرحله چقدر طول بکشد (۳ ثانیه فرصت نگاه‌کردن)

_ser = None            # اتصال سریال (بین مراحل بسته می‌ماند)

_HERE = Path(__file__).resolve().parent
CONFIG_PATH = _HERE / "diagnose-relay-config.json"   # آخرین پورت انتخاب‌شده
LOG_PATH = _HERE / "diagnose-relay.log"              # ثبت اتفاق‌ها برای عیب‌یابی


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


def find_ports():
    """فهرست پورت‌های سریال کامپیوتر؛ آردوینو/USB اول فهرست می‌آید."""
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

    return [p.device for p in sorted(ports, key=score) if getattr(p, "device", "")]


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


TEST_COMMANDS = {
    "LOW": f"TESTLOW {TEST_MS}",    # پایهٔ ۱۲ فقط ۰ ولت، ۳ ثانیه
    "HIGH": f"TESTHIGH {TEST_MS}",  # پایهٔ ۱۲ فقط ۵ ولت، ۳ ثانیه
    "OFF": "TESTOFF",               # رها کردن فوری پایه
}


def send_test(port, which):
    """تست اتصال (PING) + ارسال فرمان مرحلهٔ تست؛ پورت در پایان آزاد می‌شود.

    برمی‌گرداند: (موفق؟, پیام)
    """
    line = TEST_COMMANDS[which]
    try:
        ser = get_serial(port)
    except ImportError:
        log_event(f"[{port}] pyserial نصب نیست")
        return False, "کتابخانهٔ pyserial نصب نیست — دستور: pip install pyserial"
    except Exception as exc:
        log_event(f"[{port}] باز نشدن پورت: {exc}")
        return False, f"پورت {port} باز نشد ({exc}) — کابل USB و شمارهٔ COM را بررسی کنید"

    try:
        pong = _cmd(ser, "PING")
        if not pong.upper().startswith("PONG"):
            log_event(f"[{port}] پاسخ PING: «{pong or 'بدون پاسخ'}»")
            return False, (f"آردوینو به تست اتصال جواب نداد («{pong or 'بدون پاسخ'}») — "
                           "مطمئن شوید روی این پورت همان آردوینو با فریمور barrier-arduino "
                           "و سرعت 115200 است (در Arduino IDE برنامهٔ دیگری Serial Monitor را باز نکرده باشد)")
        reply = _cmd(ser, line)
    finally:
        close_serial()

    if reply.startswith("OK"):
        log_event(f"[{port}] فرمان {line} ارسال شد (OK)")
        return True, f"فرمان {line} ارسال شد"
    if "ERR" in reply.upper():
        log_event(f"[{port}] پاسخ ERR به {line} — STEP_MODE روی برد روشن نیست")
        return False, ("آردوینو جواب داد ولی فرمان تست را قبول نکرد (ERR) — روی برد باید فریمور "
                       "barrier-arduino.ino با STEP_MODE=true آپلود شده باشد؛ "
                       "در زیپ پروژه همین‌طور آماده است، فقط Upload کنید")
    log_event(f"[{port}] پاسخ نامشخص به {line}: «{reply or 'بدون پاسخ'}»")
    return False, f"پاسخ نامشخص از آردوینو: «{reply or 'بدون پاسخ'}» — دوباره تلاش کنید"


def conclude(low_clicked, high_clicked):
    """از روی دو جواب کاربر، نوع رله و توضیح کاملش را برمی‌گرداند (منطق خالص، قابل تست).

    برمی‌گرداند: dict با کلیدهای kind / title / detail
    """
    if low_clicked and not high_clicked:
        return {
            "kind": "active_low",
            "title": "نتیجه: رلهٔ شما اکتیو-لو است (با ۰ ولت کار می‌کند)",
            "detail": (
                "رله وقتی تق زد که پایهٔ ۱۲ آردوینو ۰ ولت شد — یعنی مثل وصل‌کردن سیم IN "
                "به GND یا پایهٔ ۱۳. اسم فنی‌اش Active-Low است.\n"
                "در برنامهٔ دکمه، فریمور همین حالت را اول امتحان می‌کند، پس تق باید فوری "
                "بیاید و مکث یک‌ثانیه‌ای نداشته باشید.\n"
                "کار لازم: هیچ‌کار دیگری لازم نیست؛ همین کد فعلی درست است."
            ),
        }
    if high_clicked and not low_clicked:
        return {
            "kind": "active_high",
            "title": "نتیجه: رلهٔ شما اکتیو-های است (با ۵ ولت کار می‌کند)",
            "detail": (
                "رله وقتی تق زد که پایهٔ ۱۲ آردوینو ۵ ولت شد — یعنی مثل دست زدن سیم IN "
                "به 5V. اسم فنی‌اش Active-High است.\n"
                "در برنامهٔ دکمه، فریمور هر بار اول ۰ ولت (بی‌اثر روی رلهٔ شما) و بعد "
                "۵ ولت می‌فرستد؛ برای همین تق با حدود یک ثانیه مکث می‌آید — طبیعی است.\n"
                "اگر خواستید این مکث حذف شود، بگویید تا فریمور را طوری کنم که فقط ۵ ولت "
                "بفرستد و تق فوری بیاید."
            ),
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
                "• جامپر دستی بین پایهٔ ۱۲ و ۱۳ برداشته شده باشد.\n"
                "بعد تست را دوباره بگیرید. اگر باز هم نزد، از سمت چپ ماژول یک عکس نزدیک بفرستید."
            ),
        }
    return {
        "kind": "both",
        "title": "نتیجه: در هر دو حالت تق زد — یک جای سیم‌کشی را چک کنید",
        "detail": (
            "یک ماژول سالم فقط با یکی از ۰ ولت یا ۵ ولت روشن می‌شود. تق زدن در هر دو یعنی "
            "احتمالاً سیم IN درست وصل نیست (آزاد است یا روی پایهٔ اشتباه)، یا ماژول خراب است.\n"
            "چک کنید:\n"
            "• سیم سبز (IN) حتماً محکم روی پایهٔ ۱۲ (D12) باشد — نه ۱۳ و نه جای دیگر.\n"
            "• جامپر دستی بین ۱۲ و ۱۳ برداشته شده باشد.\n"
            "بعد از اصلاح، تست را دوباره بگیرید."
        ),
    }


HOW_IT_WORKS = (
    "این برنامه نوع رله را پیدا می‌کند و کنارش توضیح می‌دهد سیستم چطور کار می‌کند:\n"
    "دکمهٔ برنامه ← (کابل USB) ← آردوینو ← پایهٔ ۱۲ ← ورودی IN ماژول رله ← تق رله ← "
    "کنتاکت رله مثل یک شستی دستی وصل می‌شود ← راهبند یک پله حرکت می‌کند.\n"
    "رله‌ها دو جورند: بعضی با ۰ ولت (GND) روشن می‌شوند، بعضی با ۵ ولت. "
    "برنامه هرکدام را ۳ ثانیه جدا امتحان می‌کند؛ شما نگاه می‌کنید و جواب می‌دهید. "
    "در مرحله‌ای که رله تق بزند، راهبند یک پله حرکت می‌کند — طبیعی است."
)


def build_gui(win):
    """پنجرهٔ تشخیص: انتخاب پورت + اجرای دو مرحلهٔ تست + پرسش بله/نه + نمایش نتیجه."""
    import tkinter as tk
    from tkinter import ttk

    win.title("تشخیص نوع رلهٔ راهبند")
    win.geometry("460x600")
    win.configure(bg="#eef2f5")

    tk.Label(win, text="تشخیص نوع رلهٔ راهبند", bg="#eef2f5", fg="#263238",
             font=("Tahoma", 15, "bold")).pack(pady=(12, 4))

    tk.Label(win, text=HOW_IT_WORKS, bg="#eef2f5", fg="#546e7a", wraplength=410,
             justify="right", font=("Tahoma", 10)).pack(padx=18, pady=(0, 8), fill="x")

    # ── انتخاب پورت (معمولاً خودکار پیدا می‌شود) ──
    tk.Label(win, text="پورت سریال آردوینو:", bg="#eef2f5", anchor="w",
             font=("Tahoma", 10)).pack(fill="x", padx=18, pady=(2, 0))
    port_var = tk.StringVar(value=best_port())
    combo = ttk.Combobox(win, textvariable=port_var, values=find_ports() or [PORT],
                         font=("Consolas", 12))
    combo.pack(fill="x", padx=18, pady=(2, 2))

    def refresh_ports():
        vals = find_ports() or [PORT]
        combo.configure(values=vals)
        if port_var.get() not in vals:
            port_var.set(best_port())

    tk.Button(win, text="به‌روزرسانی فهرست پورت‌ها", font=("Tahoma", 9),
              command=refresh_ports).pack(pady=(0, 6))

    # ── دکمهٔ شروع تست ──
    start_btn = tk.Button(win, text="شروع تست", bg="#2e9e4f", fg="white",
                          font=("Tahoma", 15, "bold"), activebackground="#1f7a3a",
                          pady=8)
    start_btn.pack(fill="x", padx=18, pady=(0, 6))

    # ── متن راهنمای مرحله و شمارش معکوس ──
    status = tk.Label(win, text="آماده است — روی «شروع تست» کلیک کنید", bg="#eef2f5",
                      fg="#263238", wraplength=410, justify="right", font=("Tahoma", 11))
    status.pack(padx=18, pady=(2, 0), fill="x")
    count_lbl = tk.Label(win, text="", bg="#eef2f5", fg="#546e7a",
                         font=("Tahoma", 11, "bold"))
    count_lbl.pack(pady=(0, 2))

    # ── دکمه‌های جواب بله/نه ──
    ans_frame = tk.Frame(win, bg="#eef2f5")
    ans_frame.pack(pady=(2, 6))
    yes_btn = tk.Button(ans_frame, text="بله، تق زد / چراغ روشن شد", bg="#dcedc8",
                        fg="#137333", font=("Tahoma", 11, "bold"), state="disabled",
                        width=22, pady=6)
    yes_btn.pack(side="left", padx=4)
    no_btn = tk.Button(ans_frame, text="نه، هیچ اتفاقی نیفتاد", bg="#ffcdd2",
                       fg="#b3261e", font=("Tahoma", 11, "bold"), state="disabled",
                       width=22, pady=6)
    no_btn.pack(side="left", padx=4)

    # ── نتیجهٔ نهایی ──
    result = tk.Label(win, text="", bg="#eef2f5", fg="#263238", wraplength=410,
                      justify="right", font=("Tahoma", 11))
    result.pack(padx=18, pady=(4, 10), fill="x")

    state = {"stage": None, "low": None, "high": None, "busy": False}
    stage_names = {
        "LOW": "۰ ولت (LOW — مثل وصل‌کردن سیم IN به GND یا پایهٔ ۱۳)",
        "HIGH": "۵ ولت (HIGH — مثل دست زدن سیم IN به 5V)",
    }

    def set_answers(enabled):
        s = "normal" if enabled else "disabled"
        yes_btn.config(state=s)
        no_btn.config(state=s)

    def fail(msg):
        state["busy"] = False
        set_answers(False)
        count_lbl.config(text="")
        status.config(text="✗ " + msg, fg="#b3261e")
        start_btn.config(state="normal", text="شروع تست دوباره")

    def tick(left):
        if left <= 0:
            count_lbl.config(text="تمام شد! حالا جواب بده 👇")
            set_answers(True)
            return
        count_lbl.config(text=f"⏳ {left}… به ماژول رله نگاه کن و گوش بده")
        win.after(1000, tick, left - 1)

    def staged(ok, msg, which):
        if not ok:
            fail(msg)
            return
        status.config(
            text=(f"مرحلهٔ {which}: پایهٔ ۱۲ الان {TEST_MS // 1000} ثانیه روی "
                  f"{stage_names[which]} است.\n"
                  "به ماژول رله نگاه کن: چراغ قرمز روشن شد یا صدای «تق» شنیدی؟"),
            fg="#263238")
        tick(TEST_MS // 1000)

    def run_stage(which):
        state["stage"] = which
        state["busy"] = True
        set_answers(False)
        count_lbl.config(text="")
        start_btn.config(state="disabled", text="در حال تست…")
        status.config(text=f"مرحلهٔ {which}: در حال ارسال به آردوینو…", fg="#546e7a")
        port = port_var.get().strip() or PORT

        def worker():
            ok, msg = send_test(port, which)
            win.after(0, staged, ok, msg, which)

        threading.Thread(target=worker, daemon=True).start()

    def finish():
        state["busy"] = False
        c = conclude(bool(state["low"]), bool(state["high"]))
        log_event(f"نتیجهٔ تشخیص: {c['kind']} (LOW={state['low']} HIGH={state['high']})")
        result.config(text=f"{c['title']}\n\n{c['detail']}")
        status.config(text="✓ تست تمام شد — نتیجه پایین نوشته شده است", fg="#137333")
        start_btn.config(state="normal", text="تست دوباره")

    def on_answer(clicked):
        if state["busy"] is False or state["stage"] is None:
            return
        set_answers(False)
        count_lbl.config(text="")
        which = state["stage"]
        state[which.lower()] = clicked
        status.config(text="ثبت شد ✓ — یک لحظه صبر کنید…", fg="#137333")

        def proceed():
            if which == "LOW":
                run_stage("HIGH")
            else:
                finish()

        # فریمور بعد از ۳ ثانیه خودش پایه را رها کرده؛ فقط کمی مکث تا مرحلهٔ بعد تمیز شروع شود
        win.after(900, proceed)

    def on_start():
        if state["busy"]:
            return
        state["low"] = None
        state["high"] = None
        result.config(text="")
        save_port(port_var.get().strip() or PORT)
        run_stage("LOW")

    yes_btn.config(command=lambda: on_answer(True))
    no_btn.config(command=lambda: on_answer(False))
    start_btn.config(command=on_start)

    def on_close():
        close_serial()
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)
    return {"status": status, "result": result, "start": start_btn,
            "yes": yes_btn, "no": no_btn, "combo": combo}


def main():
    import tkinter as tk

    win = tk.Tk()
    build_gui(win)
    win.mainloop()


if __name__ == "__main__":
    main()
