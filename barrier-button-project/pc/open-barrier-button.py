"""
open-barrier-button.py — ساده‌ترین برنامهٔ بازکردن راهبند با یک دکمه
--------------------------------------------------------------------
یک پنجره با یک دکمهٔ بزرگ نشان می‌دهد. با زدن دکمه، از طریق کابل سریال
(USB) به آردوینو فرمان می‌فرستد و راهبند (در حالت پله‌ای) یک مرحله باز می‌شود:
هر بار زدن دکمه = یک پالس = یک مرحله (باز ← توقف ← بسته …).

پیش‌نیازها:
  1) روی آردوینو باید فریمور پروژه آپلود شده باشد:
     barrier-arduino/barrier-arduino.ino با STEP_MODE=true (رله روی D12)
     — برای راه اندازی این برنامه از روی کامپیوتر «بله» لازم است چیزی روی
       آردوینو بریزی. (اگر فقط شستی فیزیکی می‌خواهی، فایل
       barrier-simple/barrier-simple.ino کافی است و این برنامه لازم نیست.)
  2) کتابخانهٔ pyserial روی کامپیوتر نصب باشد:  pip install pyserial

اجرا:  python open-barrier-button.py
پورت آردوینو معمولاً خودش پیدا می‌شود؛ اگر نشد، از فهرست بالای پنجره انتخابش کن.
"""

import time

# ── تنظیمات (همین‌جا عوض کن) ────────────────────────────────────────────────
PORT = "COM5"        # پورت سریال آردوینو در ویندوز (Device Manager)
BAUD = 115200        # سرعت سریال فریمور
PULSE_MS = 700       # مدت پالس رله (میلی‌ثانیه)؛ اگر برد فرمان را نگرفت 1000 کنید
COMMAND = "STEP"     # در حالت پله‌ای: STEP — اگر فریمور معمولی (OPEN/CLOSE جدا) است: OPEN

_ser = None          # اتصال سریال نگه‌داشته‌شده بین کلیک‌ها


def find_ports():
    """فهرست پورت‌های سریال کامپیوتر را می‌دهد؛ آردوینو/USB اول فهرست می‌آید."""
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
    """احتمالاً پورت آردوینو: اولین پورت USB پیدا شده، وگرنه مقدار ثابت بالای فایل."""
    ports = find_ports()
    return ports[0] if ports else PORT


def get_serial(port):
    """اتصال به آردوینو را باز (یا از اتصال قبلی استفاده) می‌کند."""
    global _ser
    if _ser is not None and getattr(_ser, "is_open", True):
        return _ser
    import serial  # پیاده‌سازی داخلی تا نبودن pyserial جلوی بازشدن برنامه را نگیرد

    _ser = serial.Serial(port, BAUD, timeout=1.0)
    time.sleep(2.0)  # آردوینو با بازشدن پورت ری‌ست می‌شود؛ باید بوت شود
    try:
        _ser.reset_input_buffer()
    except Exception:
        pass
    return _ser


def close_serial():
    """اتصال سریال را می‌بندد تا پورت آزاد شود (مثلاً برای Upload با Arduino IDE)."""
    global _ser
    if _ser is not None:
        try:
            _ser.close()
        except Exception:
            pass
        _ser = None


def send_open(port=PORT):
    """یک پالس بازشدن از طریق سریال می‌فرستد و پورت را آزاد می‌کند.

    برمی‌گرداند: (موفق؟, پیام) — بستن پورت بعد از هر کلیک یعنی برنامه‌های دیگر
    (مثل Arduino IDE هنگام آپلود) هیچ‌وقت با «Access is denied» گیر نمی‌کنند.
    """
    try:
        ser = get_serial(port)
    except ImportError:
        return False, "کتابخانهٔ pyserial نصب نیست — دستور: pip install pyserial"
    except Exception as exc:
        return False, f"پورت {port} باز نشد ({exc}) — کابل USB و شمارهٔ COM را بررسی کنید"

    try:
        try:
            ser.write(f"{COMMAND} {PULSE_MS}\n".encode("ascii"))
            ser.flush()
        except Exception as exc:
            return False, f"ارسال فرمان ناموفق بود: {exc}"
        try:
            reply = ser.readline().decode("ascii", "ignore").strip()
        except Exception:
            reply = ""
    finally:
        close_serial()

    if reply.startswith("OK"):
        return True, "فرمان بازشدن ارسال شد (آردوینو پاسخ OK داد)"
    return False, (f"پاسخ آردوینو: «{reply or 'بدون پاسخ'}» — مطمئن شوید فریمور "
                   "barrier-arduino.ino با STEP_MODE=true روی برد آپلود شده است")


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """مستطیل گوشه‌گرد روی Canvas (با چندضلعی نرم‌شده)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def build_gui(win):
    """ساخت پنجره: تصویر راهبند + دکمهٔ گرافیکی بزرگ + انتخاب پورت + پیام وضعیت."""
    import tkinter as tk
    from tkinter import ttk
    import math

    win.title("باز کردن راهبند")
    win.geometry("380x330")
    win.configure(bg="#eef2f5")

    # ── تصویر راهبند (بوم با حرکت نمایشی باز/بسته می‌شود) ──
    art = tk.Canvas(win, width=348, height=112, bg="#eef2f5", highlightthickness=0)
    art.pack(pady=(10, 2))
    state = {"angle": 0.0, "open": False}   # 0 = بسته (افقی)، 90 ≈ باز (عمودی)

    def draw_barrier():
        art.delete("all")
        art.create_line(8, 98, 340, 98, fill="#90a4ae", width=3)          # زمین
        art.create_rectangle(38, 56, 96, 98, fill="#546e7a", outline="")  # بدنهٔ راهبند
        art.create_rectangle(258, 62, 266, 98, fill="#78909c", outline="")  # پایهٔ نگه‌دارنده
        px, py, length = 86, 60, 196
        rad = math.radians(state["angle"])
        x2, y2 = px + length * math.cos(rad), py - length * math.sin(rad)
        for i in range(7):   # بوم راه‌راه قرمز/سفید
            t0, t1 = i / 7, (i + 1) / 7
            art.create_line(px + (x2 - px) * t0, py + (y2 - py) * t0,
                            px + (x2 - px) * t1, py + (y2 - py) * t1,
                            fill="#d32f2f" if i % 2 == 0 else "#f5f5f5", width=9)
        art.create_oval(px - 9, py - 9, px + 9, py + 9, fill="#263238", outline="")

    def animate_barrier(to_open):
        target = 84.0 if to_open else 0.0

        def step():
            cur = state["angle"]
            if abs(cur - target) < 3:
                state["angle"] = target
                draw_barrier()
                return
            state["angle"] = cur + (3.0 if target > cur else -3.0)
            draw_barrier()
            win.after(28, step)

        step()

    draw_barrier()

    # ── انتخاب پورت (معمولاً خودکار پیدا می‌شود) ──
    tk.Label(win, text="پورت سریال آردوینو:", bg="#eef2f5", anchor="w",
             font=("Tahoma", 10)).pack(fill="x", padx=18, pady=(2, 0))
    port_var = tk.StringVar(value=best_port())
    ttk.Combobox(win, textvariable=port_var, values=find_ports() or [PORT],
                 font=("Consolas", 12)).pack(fill="x", padx=18, pady=(2, 6))

    # ── دکمهٔ گرافیکی بزرگ (Canvas: گوشه‌گرد، با اثر موس و کلیک) ──
    btn = tk.Canvas(win, width=348, height=66, bg="#eef2f5", highlightthickness=0)
    btn.pack(padx=16, pady=4)
    ui = {"mode": "normal", "busy": False}
    COLORS = {"normal": "#2e9e4f", "hover": "#37b45e",
              "pressed": "#1f7a3a", "busy": "#9db8a6"}

    def draw_button():
        btn.delete("all")
        _round_rect(btn, 4, 4, 344, 62, 18, fill=COLORS[ui["mode"]], outline="")
        text = "در حال ارسال…" if ui["busy"] else "باز کردن راهبند"
        btn.create_text(174, 33, text=text, fill="white",
                        font=("Tahoma", 17, "bold"))

    def set_mode(mode):
        if not ui["busy"]:
            ui["mode"] = mode
            draw_button()

    btn.bind("<Enter>", lambda _e: set_mode("hover"))
    btn.bind("<Leave>", lambda _e: set_mode("normal"))
    btn.bind("<ButtonPress-1>", lambda _e: set_mode("pressed"))
    draw_button()

    # ── پیام وضعیت زیر دکمه ──
    status = tk.Label(win, text="آماده است — روی دکمهٔ سبز کلیک کنید", bg="#eef2f5",
                      fg="#546e7a", wraplength=330, justify="center", font=("Tahoma", 10))
    status.pack(pady=(4, 8))

    def on_click(_event=None):
        if ui["busy"]:
            return
        ui["busy"] = True
        ui["mode"] = "busy"
        draw_button()
        win.update_idletasks()
        ok, msg = send_open(port_var.get().strip() or PORT)
        ui["busy"] = False
        ui["mode"] = "normal"
        draw_button()
        if ok:
            state["open"] = not state["open"]
            animate_barrier(state["open"])
            status.config(text="✓ " + msg, fg="#137333")
        else:
            status.config(text="✗ " + msg, fg="#b3261e")

    btn.bind("<ButtonRelease-1>", on_click)
    return {"canvas_button": btn, "status": status, "port_var": port_var}


def main():
    import tkinter as tk

    win = tk.Tk()
    build_gui(win)
    win.mainloop()


if __name__ == "__main__":
    main()
