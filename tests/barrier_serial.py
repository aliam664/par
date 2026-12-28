#!/usr/bin/env python3
"""تست اتصال سریال راهبند با ماژول pyserial ساختگی — بدون سخت‌افزار واقعی.

بررسی می‌کند: نبودن pyserial، پورت پیدا نشد، پورت اشغال، دستگاه بی‌پاسخ،
و اتصال سالم (PING/PONG، STATE، OPEN/CLOSE، قطع و وصل مجدد).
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


MODE = {"v": "ok"}


class FakeSerial:
    def __init__(self, port, baud, **kw):
        self.port, self.baud = port, baud
        self.inbuf = b""
        self.closed = False
        mode = MODE["v"]
        if mode == "missing":
            raise OSError(f"could not open port '{port}': FileNotFoundError(2, 'The system cannot find the file specified.')")
        if mode == "busy":
            raise PermissionError(13, "Access is denied.")
        self.green = (mode == "green")
        self.red = not self.green

    def reset_input_buffer(self):
        self.inbuf = b""

    def reset_output_buffer(self):
        pass

    def flush(self):
        pass

    def write(self, data):
        if MODE["v"] == "silent":
            return len(data)
        line = data.decode("ascii", "ignore").strip().upper()
        parts = line.split()
        if not parts:
            return len(data)
        cmd = parts[0]
        if cmd == "PING":
            self.inbuf = b"PONG\r\n"
        elif cmd == "STATE":
            if MODE["v"] == "dead_after_open":
                return len(data)      # no reply
            self.inbuf = f"STATE {int(self.green)} {int(self.red)}\r\n".encode()
        elif cmd in ("OPEN", "CLOSE", "STOP"):
            if cmd == "OPEN":
                self.green, self.red = True, False
            elif cmd == "CLOSE":
                self.green, self.red = False, True
            self.inbuf = b"OK\r\n"
        return len(data)

    def read(self, n):
        time.sleep(0.01)
        if not self.inbuf:
            return b""
        chunk, self.inbuf = self.inbuf[:n], self.inbuf[n:]
        return chunk

    def close(self):
        self.closed = True


class FakeErrLog:
    def __init__(self):
        self.logs = []

    def add(self, title, message, *a, code=None, severity=None, **kw):
        self.logs.append((title, message, code or severity))


def install_serial():
    mod = types.ModuleType("serial")
    mod.Serial = FakeSerial
    mod.SerialException = OSError
    tools = types.ModuleType("serial.tools")
    lp = types.ModuleType("serial.tools.list_ports")
    lp.comports = lambda: []
    tools.list_ports = lp
    mod.tools = tools
    sys.modules["serial"] = mod
    sys.modules["serial.tools"] = tools
    sys.modules["serial.tools.list_ports"] = lp


def make_ctl(port="com5", feedback=True, baud=115200):
    cfg = {"id": "b1", "name": "راهبند تست", "port": port, "baud": baud,
           "cameras": [1], "feedback": feedback, "armed": True}
    common = {"pulse_ms": 120, "close_delay_s": 1, "travel_timeout_s": 5}
    el = FakeErrLog()
    ctl = bmod.BarrierController(cfg, common, el)
    return ctl, el


def wait(pred, timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.05)
    return False


def main():
    bmod._SerialTransport.SETTLE_S = 0.05
    bmod._RECONNECT_S = 0.3
    install_serial()

    # 1) pyserial نصب نیست
    saved = sys.modules.get("serial")
    sys.modules["serial"] = None
    ctl, _ = make_ctl()
    ctl.start()
    ok = wait(lambda: "pyserial" in ctl.status().get("error", ""))
    st = ctl.status()
    check("missing pyserial → clear Persian error", ok and st["connected"] is False, st)
    check("missing pyserial → state unknown", st["state"] == "unknown", st)
    ctl.shutdown()
    sys.modules["serial"] = saved

    # 2) پورت پیدا نشد
    MODE["v"] = "missing"
    ctl, _ = make_ctl("COM5")
    ctl.start()
    ok = wait(lambda: "پیدا نشد" in ctl.status().get("error", ""))
    st = ctl.status()
    check("port missing → clear Persian error", ok and not st["connected"], st)
    check("port normalized to COM5", st.get("port") == "COM5", st)
    ctl.shutdown()

    # 3) پورت اشغال
    MODE["v"] = "busy"
    ctl, _ = make_ctl("COM6")
    ctl.start()
    ok = wait(lambda: "برنامهٔ دیگری" in ctl.status().get("error", ""))
    check("port busy → clear Persian error", ok, ctl.status())
    ctl.shutdown()

    # 4) دستگاه بی‌پاسخ (فریمور نصب نیست)
    MODE["v"] = "silent"
    ctl, _ = make_ctl()
    ctl.start()
    ok = wait(lambda: "پاسخ نمی‌دهد" in ctl.status().get("error", ""))
    st = ctl.status()
    check("silent device → handshake error", ok and not st["connected"], st)
    ctl.shutdown()

    # 5) اتصال سالم: PING/PONG، STATE → closed، OPEN → open → close بعد از تأخیر
    MODE["v"] = "ok"
    ctl, logs = make_ctl()
    ctl.start()
    ok = wait(lambda: ctl.status()["state"] == "closed" and ctl.status()["connected"])
    check("handshake + feedback → connected & closed", ok, ctl.status())
    ctl.request_open("manual")
    ok = wait(lambda: ctl.status()["state"] == "open")
    check("open command → state open", ok, ctl.status())
    ctl.request_close("manual")
    ok = wait(lambda: ctl.status()["state"] == "closed", timeout=9)
    check("close command → state closed", ok, ctl.status())
    ctl.shutdown()

    # 6) بدون بازخورد: اتصال سالم با PING/OPEN
    MODE["v"] = "ok"
    ctl, _ = make_ctl(feedback=False)
    ctl.start()
    ok = wait(lambda: ctl.status()["connected"])
    check("no-feedback mode connects (handshake)", ok, ctl.status())
    ctl.request_open("manual")
    ok = wait(lambda: ctl.status()["state"] == "opening")
    check("no-feedback OPEN works", ok, ctl.status())
    ctl.shutdown()

    # 7) قطع پاسخ‌ها بعد از اتصال → رها کردن اتصال و تلاش مجدد
    MODE["v"] = "dead_after_open"
    ctl, logs = make_ctl()
    ctl.start()
    ok = wait(lambda: ctl.status()["connected"])
    check("connects before link loss", ok, ctl.status())
    ok = wait(lambda: any("قطع شد" in m for _, m, _ in logs.logs), timeout=12)
    check("repeated STATE failures → link lost log", ok, logs.logs)
    ok = wait(lambda: not ctl.status()["connected"], timeout=3)
    check("link loss → connected false", ok, ctl.status())
    check("link loss → error text visible", "پاسخ نمی‌دهد" in ctl.status().get("error", ""), ctl.status())
    ctl.shutdown()

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:", ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
