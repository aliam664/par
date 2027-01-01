# -*- coding: utf-8 -*-
"""
تستر رله — دکمه‌ای، بدون آپلود فریمور جدید
==========================================
این ابزار با فریمور عادی barrier-arduino.ino (نسخهٔ ۲٫۰٫۰ یا ۲٫۱٫۰) کار می‌کند؛
نیازی به تغییر کد آردوینو نیست. فقط برنامهٔ اصلی سامانه باید بسته باشد تا پورت COM آزاد شود.

دکمه‌ها:
  پالس ۴۰۰/۷۰۰/۲۰۰۰ms  → یک تیک کوتاه روی رلهٔ کانال انتخابی (A=D12 ، B=D13)
  روشن نگه‌دار (HIGH)   → پایهٔ کانال ۱۰ دقیقه HIGH می‌ماند (تست اکتیو-های)
  خاموش نگه‌دار (LOW)   → پایهٔ کانال ۱۰ دقیقه LOW می‌ماند  (تست اکتیو-لو)
  رها کن / توقف همه     → پایه‌ها آزاد می‌شوند
  چشمک هر ~۲ ثانیه      → پالس‌های پشت‌سرهم تا دکمهٔ توقف
  PING / INFO / STATE   → جواب آردوینو در پنجرهٔ گزارش

راه‌اندازی: دوبار کلیک روی relay-test-gui.bat (همان پایتون پروژه را استفاده می‌کند)
"""

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

HOLD_MS = 600000          # ۱۰ دقیقه نگه‌داشتن برای دکمه‌های HIGH/LOW
BLINK_PULSE_MS = 400      # پالس هر چشمک
BLINK_PERIOD_S = 2.0      # فاصلهٔ چشمک‌ها (طول واقعی هر پالس ۲×۴۰۰+۳۰۰=۱۱۰۰ms است)


class RelayTester:
    """لایهٔ سریال — ارسال/خواندن با قفل و صف."""

    def __init__(self, log_fn):
        self._ser = None
        self._lock = threading.Lock()
        self._rx_q = queue.Queue()
        self._reader = None
        self._log = log_fn

    @staticmethod
    def ports():
        if not list_ports:
            return []
        return [p.device for p in list_ports.comports()]

    @property
    def connected(self):
        return self._ser is not None

    def connect(self, port, baud):
        if self._ser is not None:
            return True
        if serial is None:
            self._log("خطا: pyserial نصب نیست — run.bat پروژه را یک‌بار اجرا کنید")
            return False
        try:
            self._ser = serial.Serial(port, baud, timeout=0.15, write_timeout=1.0)
        except Exception as exc:
            low = str(exc).lower()
            if any(w in low for w in ("access", "denied", "busy", "in use", "permission")):
                self._log("❌ پورت در اختیار برنامهٔ دیگری است — برنامهٔ اصلی سامانه یا Serial Monitor را ببندید")
            else:
                self._log(f"❌ باز شدن پورت نشد: {exc}")
            self._ser = None
            return False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._log(f"✅ وصل شد به {port} @ {baud}")
        return True

    def disconnect(self):
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
            self._log("🔌 قطع شد")

    def _read_loop(self):
        ser = self._ser
        while ser is not None and self._ser is not None:
            try:
                line = ser.readline()
            except Exception:
                if self._ser is not None:
                    self._rx_q.put(("⚠ ارتباط با پورت قطع شد", False))
                break
            if line:
                try:
                    text = line.decode("utf-8", "replace").strip()
                except Exception:
                    text = repr(line)
                if text:
                    self._rx_q.put((text, False))

    def send(self, line, echo=True):
        if not self.connected:
            self._log("اول «اتصال» را بزنید")
            return False
        with self._lock:
            try:
                self._ser.write((line + "\n").encode("ascii"))
            except Exception as exc:
                self._log(f"❌ ارسال نشد: {exc}")
                self.disconnect()
                return False
        if echo:
            self._rx_q.put((f"→ {line}", True))
        return True


def build_gui(root, tester):
    blink_flag = {"on": False, "thread": None}

    # ── ردیف اتصال ────────────────────────────────────────────────────────────
    top = ttk.LabelFrame(root, text="۱) اتصال به آردوینو (برنامهٔ اصلی سامانه باید بسته باشد)")
    top.pack(fill="x", padx=8, pady=(8, 4))

    ttk.Label(top, text="پورت:").grid(row=0, column=0, padx=4, pady=6, sticky="e")
    port_var = tk.StringVar()
    port_cb = ttk.Combobox(top, textvariable=port_var, width=14, values=tester.ports())
    port_cb.grid(row=0, column=1, padx=2, pady=6)

    ttk.Label(top, text="سرعت:").grid(row=0, column=2, padx=4, sticky="e")
    baud_var = tk.StringVar(value="115200")
    baud_cb = ttk.Combobox(top, textvariable=baud_var, width=9,
                           values=["9600", "19200", "38400", "57600", "115200"])
    baud_cb.grid(row=0, column=3, padx=2, pady=6)

    def refresh_ports():
        port_cb["values"] = tester.ports()
        if tester.ports():
            port_var.set(tester.ports()[0])

    ttk.Button(top, text="به‌روزرسانی فهرست", command=refresh_ports).grid(row=0, column=4, padx=6, pady=6)

    def do_connect():
        if tester.connected:
            tester.disconnect()
            btn_connect.config(text="اتصال")
        else:
            p = port_var.get().strip()
            if not p:
                tester.ports() and refresh_ports()
                tester._log("اول یک پورت انتخاب کنید (اگر خالی است، «به‌روزرسانی فهرست» را بزنید)")
                return
            if tester.connect(p, int(baud_var.get())):
                btn_connect.config(text="قطع")

    btn_connect = ttk.Button(top, text="اتصال", command=do_connect)
    btn_connect.grid(row=0, column=5, padx=6, pady=6)
    refresh_ports()

    # ── انتخاب کانال ──────────────────────────────────────────────────────────
    ch = ttk.LabelFrame(root, text="۲) کانال/پایهٔ مورد تست")
    ch.pack(fill="x", padx=8, pady=4)
    chan_var = tk.StringVar(value="B")
    for val, label in (("A", "A — پایهٔ ۱۲ (رلهٔ ورودی)"),
                       ("B", "B — پایهٔ ۱۳ (رلهٔ خروجی)"),
                       ("AB", "هر دو (مقایسه)")):
        ttk.Radiobutton(ch, text=label, value=val, variable=chan_var).pack(side="right", padx=8, pady=6)

    def targets():
        v = chan_var.get()
        return ["A", "B"] if v == "AB" else [v]

    # ── دکمه‌های تست ──────────────────────────────────────────────────────────
    acts = ttk.LabelFrame(root, text="۳) دکمه‌های تست")
    acts.pack(fill="x", padx=8, pady=4)

    def for_targets(fn):
        for ch_name in targets():
            fn(ch_name)

    def pulse(ms):
        for_targets(lambda c: tester.send(f"{c}:STEP {ms}"))

    def hold(level):
        cmd = "TESTHIGH" if level == "HIGH" else "TESTLOW"
        for_targets(lambda c: tester.send(f"{c}:{cmd} {HOLD_MS}"))

    def release():
        for_targets(lambda c: tester.send(f"{c}:TESTOFF"))

    def blink_worker():
        while blink_flag["on"]:
            for_targets(lambda c: tester.send(f"{c}:STEP {BLINK_PULSE_MS}", echo=False))
            end = time.time() + BLINK_PERIOD_S
            while time.time() < end and blink_flag["on"]:
                time.sleep(0.1)

    def blink_toggle():
        if blink_flag["on"]:
            blink_flag["on"] = False
            btn_blink.config(text="چشمک: شروع")
            tester._log("چشمک متوقف شد")
            release()
        else:
            if not tester.connected:
                tester._log("اول اتصال")
                return
            blink_flag["on"] = True
            btn_blink.config(text="چشمک: توقف")
            blink_flag["thread"] = threading.Thread(target=blink_worker, daemon=True)
            blink_flag["thread"].start()

    grid = {"row0": 0}
    row = 0
    col = 0
    def place(btn):
        nonlocal row, col
        btn.grid(row=row, column=col, padx=4, pady=4, sticky="nsew")
        col += 1
        if col == 3:
            col = 0
            row += 1

    place(ttk.Button(acts, text="پالس کوتاه (۴۰۰ms)", command=lambda: pulse(BLINK_PULSE_MS)))
    place(ttk.Button(acts, text="پالس عادی (۷۰۰ms)", command=lambda: pulse(700)))
    place(ttk.Button(acts, text="پالس بلند (۲۰۰۰ms)", command=lambda: pulse(2000)))
    place(ttk.Button(acts, text="روشن نگه‌دار (HIGH)", command=lambda: hold("HIGH")))
    place(ttk.Button(acts, text="خاموش نگه‌دار (LOW)", command=lambda: hold("LOW")))
    btn_blink = ttk.Button(acts, text="چشمک: شروع", command=blink_toggle)
    place(btn_blink)
    place(ttk.Button(acts, text="رها کردن همین کانال", command=release))
    place(ttk.Button(acts, text="⛔ توقف همهٔ پایه‌ها",
                     command=lambda: [tester.send("A:TESTOFF"), tester.send("B:TESTOFF")]))
    for c in range(3):
        acts.columnconfigure(c, weight=1)

    # ── پرس‌وجو ───────────────────────────────────────────────────────────────
    q = ttk.LabelFrame(root, text="۴) پرس‌وجو از آردوینو (جواب در پنجرهٔ پایین)")
    q.pack(fill="x", padx=8, pady=4)
    ttk.Button(q, text="PING", command=lambda: tester.send("PING")).pack(side="right", padx=4, pady=4)
    ttk.Button(q, text="INFO", command=lambda: tester.send("INFO")).pack(side="right", padx=4, pady=4)
    ttk.Button(q, text="STATE کانال A", command=lambda: tester.send("A:STATE")).pack(side="right", padx=4, pady=4)
    ttk.Button(q, text="STATE کانال B", command=lambda: tester.send("B:STATE")).pack(side="right", padx=4, pady=4)
    ttk.Button(q, text="پالس A فقط", command=lambda: tester.send("A:STEP 700")).pack(side="right", padx=4, pady=4)
    ttk.Button(q, text="پالس B فقط", command=lambda: tester.send("B:STEP 700")).pack(side="right", padx=4, pady=4)

    # ── پنجرهٔ گزارش ───────────────────────────────────────────────────────────
    logf = ttk.LabelFrame(root, text="گزارش (فرستاده‌شده → و دریافتی از آردوینو)")
    logf.pack(fill="both", expand=True, padx=8, pady=(4, 8))
    txt = tk.Text(logf, height=12, width=72, state="disabled", font=("Consolas", 10))
    txt.pack(fill="both", expand=True, padx=4, pady=4)

    def log(text):
        txt.config(state="normal")
        txt.insert("end", time.strftime("%H:%M:%S  ") + text + "\n")
        txt.see("end")
        txt.config(state="disabled")

    tester._log = log

    def poll_rx():
        try:
            while True:
                text, _ = tester._rx_q.get_nowait()
                log(text)
        except queue.Empty:
            pass
        root.after(120, poll_rx)

    poll_rx()
    log("راهنما: پورت را انتخاب و «اتصال» بزنید → INFO را بزنید (باید FW=2.1.0 … بیاید) →")
    log("برای رلهٔ خروجی کانال B را انتخاب کنید و «پالس کوتاه» بزنید؛ رله باید دو تیک بزند.")
    log("«روشن نگه‌دار (HIGH)» و «خاموش نگه‌دار (LOW)» برای تست مستقیم پایه هستند — بعدشان «رها کردن» بزنید.")


def main():
    root = tk.Tk()
    root.title("تستر رله — D12 / D13 (ایران‌پلاک)")
    root.geometry("760x560")
    tester = RelayTester(lambda text: None)
    build_gui(root, tester)
    root.protocol("WM_DELETE_WINDOW", lambda: (tester.disconnect(), root.destroy()))
    root.mainloop()


if __name__ == "__main__":
    main()
