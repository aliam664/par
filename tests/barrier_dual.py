#!/usr/bin/env python3
"""تست حالت دوکاناله (v1.26.0) — دو راهبند روی یک آردوینو، یا دو آردوینوی جدا.

  python3 tests/barrier_dual.py

سه چیز قفل می‌شود:
  ۱) اعتبارسنجی تنظیمات: یک پورت COM فقط با کانال‌های A و B دو راهبند را می‌پذیرد؛
     ترکیب «بدون کانال + کانال» یا دو کانال یکسان رد می‌شود، ولی دو پورت جدا
     بدون کانال (حالت دو آردوینو) مثل قبل مجاز است.
  ۲) هاب پورت مشترک: پورت فیزیکی فقط یک‌بار باز می‌شود، فرمان هر راهبند با پیشوند
     خودش (A:/B:) می‌رود و بازخورد هر کانال جدا خوانده می‌شود.
  ۳) ایمنی نسخه: اگر فریمور روی آردوینو تک‌کاناله باشد (CH=1)، راهبند کانال B وصل
     نمی‌شود و پیام فارسی می‌دهد — نه اینکه فرمان به کانال اشتباه برود.
"""
import os
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import barrier as bmod

PASS, FAIL = [], []


def check(label, cond, extra=""):
    (PASS if cond else FAIL).append(label)
    print(("✓" if cond else "✗"), label, extra if not cond else "")


# ─────────────────────────── دستگاه ساختگی ──────────────────────────────────
class DualSerial:
    """ماژول pyserial ساختگی: فریمور ۲٫۰ با دو کانال A/B و وضعیت مستقل هر بوم."""

    instances = []
    support_channels = 2          # برای تست فریمور قدیمی، ۱ بگذارید

    def __init__(self, port, baud, **kw):
        DualSerial.instances.append(self)
        self.port, self.baud = port, baud
        self.closed = False
        self.inbuf = b""
        self.sent = []
        self.state = {"A": [0, 1], "B": [0, 1]}     # [green, red]

    # -- API مورد نیاز transport --
    def reset_input_buffer(self):
        self.inbuf = b""

    def reset_output_buffer(self):
        pass

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def read(self, n):
        time.sleep(0.005)
        if not self.inbuf:
            return b""
        chunk, self.inbuf = self.inbuf[:n], self.inbuf[n:]
        return chunk

    def write(self, data):
        line = data.decode("ascii", "ignore").strip().upper()
        self.sent.append(line)
        prefix, body = "", line
        if len(line) > 1 and line[1] == ":":
            prefix, body = line[0], line[2:]
        parts = body.split()
        cmd = parts[0] if parts else ""
        key = prefix or "A"
        if cmd == "PING":
            rep = "PONG"
        elif cmd == "INFO":
            rep = f"INFO FW=2.0.0 CH={DualSerial.support_channels} STEP_MODE=1 TEST=1"
        elif cmd == "STATE":
            g, r = self.state[key]
            rep = f"STATE {g} {r}"
        elif cmd in ("OPEN", "CLOSE", "STOP", "STEP", "LINK"):
            if cmd == "OPEN":
                self.state[key] = [1, 0]
            elif cmd == "CLOSE":
                self.state[key] = [0, 1]
            rep = "OK"
        else:
            rep = "ERR"
        out = f"{prefix}:{rep}" if prefix else rep
        self.inbuf = (out + "\r\n").encode()
        return len(data)


class FakeErrLog:
    def __init__(self):
        self.logs = []

    def add(self, title, message, *a, code=None, severity=None, **kw):
        self.logs.append((title, message, code or severity))


def install_serial():
    mod = types.ModuleType("serial")
    mod.Serial = DualSerial
    mod.SerialException = OSError
    tools = types.ModuleType("serial.tools")
    lp = types.ModuleType("serial.tools.list_ports")
    lp.comports = lambda: []
    tools.list_ports = lp
    mod.tools = tools
    sys.modules["serial"] = mod
    sys.modules["serial.tools"] = tools
    sys.modules["serial.tools.list_ports"] = lp


def reset_bus():
    with bmod._BUSES_LOCK:
        for bus in bmod._BUSES.values():
            try:
                bus.close()
            except Exception:
                pass
        bmod._BUSES.clear()
    DualSerial.instances = []


def cfg(bid, name, port="COM5", channel="", step=False, feedback=True):
    row = {"id": bid, "name": name, "port": port, "baud": 115200,
           "cameras": [int(bid[-1])], "feedback": feedback, "armed": True, "step": step}
    if channel:
        row["channel"] = channel
    return row


COMMON = {"pulse_ms": 120, "close_delay_s": 0, "travel_timeout_s": 5}


def wait(pred, timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.05)
    return False


# ─────────────────────── ۱) اعتبارسنجی تنظیمات ─────────────────────────────
def test_validation():
    same_port_no_channel = [cfg("b1", "ورودی"), cfg("b2", "خروجی")]
    try:
        bmod.sanitize_barriers(same_port_no_channel)
        check("دو راهبند روی یک پورت بدون کانال رد می‌شود", False)
    except ValueError as exc:
        check("دو راهبند روی یک پورت بدون کانال رد می‌شود", "کانال" in str(exc), str(exc))

    ok = bmod.sanitize_barriers([cfg("b1", "ورودی", channel="A"),
                                 cfg("b2", "خروجی", channel="B")])
    check("همان پورت با کانال A و B پذیرفته می‌شود",
          [r["channel"] for r in ok] == ["A", "B"])

    try:
        bmod.sanitize_barriers([cfg("b1", "ورودی", channel="A"),
                                cfg("b2", "خروجی", channel="A")])
        check("دو کانال یکسان رد می‌شود", False)
    except ValueError as exc:
        check("دو کانال یکسان رد می‌شود", "کانال" in str(exc), str(exc))

    try:
        bmod.sanitize_barriers([cfg("b1", "ورودی"), cfg("b2", "خروجی", channel="A")])
        check("ترکیب بدون‌کانال + کانال رد می‌شود", False)
    except ValueError as exc:
        check("ترکیب بدون‌کانال + کانال رد می‌شود", "کانال" in str(exc), str(exc))

    try:
        bmod.sanitize_barriers([cfg("b1", "ورودی", channel="C")])
        check("کانال نامعتبر (C) رد می‌شود", False)
    except ValueError as exc:
        check("کانال نامعتبر (C) رد می‌شود", "A یا B" in str(exc), str(exc))

    two_boards = bmod.sanitize_barriers([cfg("b1", "ورودی", port="COM5"),
                                        cfg("b2", "خروجی", port="COM6")])
    check("دو آردوینو جدا بدون کانال همچنان مجاز است",
          [r["channel"] for r in two_boards] == ["", ""])

    lower = bmod.sanitize_barriers([cfg("b1", "ورودی", channel="a"),
                                   cfg("b2", "خروجی", channel="b")])
    check("کانال کوچک‌نویس هم پذیرفته می‌شود (a/b)",
          [r["channel"] for r in lower] == ["A", "B"])


# ─────────────────── ۲) هاب پورت مشترک و پیشوند کانال ──────────────────────
def test_shared_port():
    reset_bus()
    el = FakeErrLog()
    ca = bmod.BarrierController(cfg("b1", "ورودی", channel="A"), COMMON, el)
    cb = bmod.BarrierController(cfg("b2", "خروجی", channel="B"), COMMON, el)
    ca.start()
    cb.start()
    try:
        r1 = ca.request_connect(wait=True, timeout=8)
        r2 = cb.request_connect(wait=True, timeout=8)
        check("اتصال کانال A برقرار شد", bool(r1 and r1.get("connected")), str(r1))
        check("اتصال کانال B روی همان پورت برقرار شد", bool(r2 and r2.get("connected")), str(r2))
        check("پورت فیزیکی فقط یک‌بار باز شد",
              len(DualSerial.instances) == 1, f"opened={len(DualSerial.instances)}")

        dev = DualSerial.instances[0]
        dev.sent.clear()
        ca.request_open("manual")
        ok_a = wait(lambda: any(s.startswith("A:OPEN") for s in dev.sent))
        check("فرمان باز شدن با پیشوند A: ارسال می‌شود", ok_a, str(dev.sent[-4:]))

        cb.request_open("manual")
        ok_b = wait(lambda: any(s.startswith("B:OPEN") for s in dev.sent))
        check("فرمان باز شدن با پیشوند B: ارسال می‌شود", ok_b, str(dev.sent[-4:]))
        check("فرمان بدون پیشوند به پورت مشترک ارسال نشد",
              not any(s.startswith("OPEN") for s in dev.sent), str(dev.sent[:6]))

        check("وضعیت کانال A از پاسخ پیشوندی خوانده می‌شود",
              wait(lambda: ca.status().get("state") in ("open", "opening"), 4.0),
              ca.status().get("state"))
        check("وضعیت کانال B از پاسخ پیشوندی خوانده می‌شود",
              wait(lambda: cb.status().get("state") in ("open", "opening"), 4.0),
              cb.status().get("state"))
        check("هر کانال کانال خودش را در وضعیت نشان می‌دهد",
              ca.status().get("channel") == "A" and cb.status().get("channel") == "B")

        # قطع اتصال یکی نباید پورت دیگری را ببندد
        ca.request_disconnect(wait=True)
        check("قطع کانال A پورت را برای B باز نگه می‌دارد",
              (not dev.closed) and cb.status().get("connected") is True,
              f"closed={dev.closed}")
    finally:
        ca.shutdown()
        cb.shutdown()
    check("با قطع آخرین کانال، پورت بسته می‌شود",
          not DualSerial.instances or DualSerial.instances[0].closed)


# ───────────── ۳) فریمور تک‌کاناله نباید کانال B را بپذیرد ────────────────
def test_legacy_firmware_rejects_channel():
    reset_bus()
    DualSerial.support_channels = 1
    try:
        el = FakeErrLog()
        cb = bmod.BarrierController(cfg("b2", "خروجی", channel="B"), COMMON, el)
        cb.start()
        try:
            st = cb.request_connect(wait=True, timeout=8)
            check("فریمور تک‌کاناله اتصال کانال B را رد می‌کند",
                  not bool(st and st.get("connected")), str(st))
            err = str((st or {}).get("error") or "")
            check("پیام خطا به فریمور دوکاناله راهنمایی می‌کند",
                  "دوکاناله" in err or "کانال" in err, err)
        finally:
            cb.shutdown()
    finally:
        DualSerial.support_channels = 2


# ───────────────── ۴) راهبند بدون کانال مثل قبل کار می‌کند ─────────────────
def test_single_channel_unchanged():
    reset_bus()
    el = FakeErrLog()
    c = bmod.BarrierController(cfg("b1", "تک‌کاناله", port="COM7"), COMMON, el)
    c.start()
    try:
        st = c.request_connect(wait=True, timeout=8)
        check("راهبند بدون کانال (حالت دو آردوینو) وصل می‌شود",
              bool(st and st.get("connected")), str(st))
        dev = DualSerial.instances[0]
        dev.sent.clear()
        c.request_open("manual")
        check("در حالت تک‌کاناله فرمان بدون پیشوند می‌رود (سازگاری عقب)",
              wait(lambda: any(s.startswith("OPEN") for s in dev.sent)))
        check("وضعیت بدون کانال خالی است", c.status().get("channel") == "")
    finally:
        c.shutdown()


if __name__ == "__main__":
    install_serial()
    bmod._SerialTransport.SETTLE_S = 0
    bmod._RECONNECT_S = 0.2
    test_validation()
    test_shared_port()
    test_legacy_firmware_rejects_channel()
    test_single_channel_unchanged()
    print()
    print(f"نتیجه: {len(PASS)} موفق، {len(FAIL)} ناموفق")
    if FAIL:
        print("ناموفق‌ها:")
        for label in FAIL:
            print("  -", label)
    sys.exit(1 if FAIL else 0)
