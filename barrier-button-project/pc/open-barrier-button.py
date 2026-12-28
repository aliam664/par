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


def send_open(port=PORT):
    """یک پالس بازشدن از طریق سریال می‌فرستد. برمی‌گرداند: (موفق؟, پیام)"""
    try:
        ser = get_serial(port)
    except ImportError:
        return False, "کتابخانهٔ pyserial نصب نیست — دستور: pip install pyserial"
    except Exception as exc:
        return False, f"پورت {port} باز نشد ({exc}) — کابل USB و شمارهٔ COM را بررسی کنید"

    try:
        ser.write(f"{COMMAND} {PULSE_MS}\n".encode("ascii"))
        ser.flush()
    except Exception as exc:
        return False, f"ارسال فرمان ناموفق بود: {exc}"

    try:
        reply = ser.readline().decode("ascii", "ignore").strip()
    except Exception:
        reply = ""
    if reply.startswith("OK"):
        return True, "فرمان بازشدن ارسال شد (آردوینو پاسخ OK داد)"
    return False, (f"پاسخ آردوینو: «{reply or 'بدون پاسخ'}» — مطمئن شوید فریمور "
                   "barrier-arduino.ino با STEP_MODE=true روی برد آپلود شده است")


def main():
    import tkinter as tk
    from tkinter import ttk

    win = tk.Tk()
    win.title("باز کردن راهبند")
    win.geometry("340x210")

    tk.Label(win, text="پورت سریال آردوینو (معمولاً خودکار پیدا می‌شود):",
             anchor="w").pack(fill="x", padx=16, pady=(14, 2))
    port_var = tk.StringVar(value=best_port())
    ttk.Combobox(win, textvariable=port_var, values=find_ports() or [PORT],
                 font=("Consolas", 13)).pack(fill="x", padx=16)

    status = tk.Label(win, text="آماده است — دکمه را بزنید", fg="#555555",
                      wraplength=300, justify="center")
    status.pack(pady=(12, 4))

    def on_click():
        ok, msg = send_open(port_var.get().strip() or PORT)
        status.config(text=("✓ " if ok else "✗ ") + msg,
                      fg="#137333" if ok else "#b3261e")

    tk.Button(win, text="باز کردن راهبند", font=("Tahoma", 16, "bold"),
              bg="#137333", fg="white", activebackground="#0d652d",
              height=2, command=on_click).pack(fill="x", padx=16, pady=8)

    win.mainloop()


if __name__ == "__main__":
    main()
