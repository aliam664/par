#!/usr/bin/env python3
"""تست شبیه‌سازی راهبند v1.16.0 — بدون سخت‌افزار (حمل‌ونقل SIM).

اجرای مستقیم روی ریسپو کافی است:  python3 tests/barrier_sim.py
بررسی‌ها: بازشدن خودکار با پلاک مجاز، بستن خودکار بعد از تأخیر،
عدم بازشدن با پلاک ممنوع، برگشت فتوسل، خطای حرکت، فرمان دستی،
خطای پیکربندی و sanitize.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as dbmod
from barrier import BarrierManager, sanitize_barriers

PASS = []
FAIL = []


def check(label, cond, extra=""):
    (PASS if cond else FAIL).append(label)
    print(("✓" if cond else "✗"), label, extra if not cond else "")


def wait_state(mgr, bid, want, timeout=8):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = mgr.status_all()[0] if mgr.status_all() else {}
        if st.get("state") == want:
            return st
        time.sleep(0.1)
    return mgr.status_all()[0] if mgr.status_all() else {}


def make_mgr(tmp, barriers, enabled="1", **kw):
    d = dbmod.DB(os.path.join(tmp, "sim.db"))
    d.set_setting("barrier_enabled", enabled)
    d.set_setting("barriers_json", json.dumps(barriers, ensure_ascii=False))
    d.set_setting("barrier_pulse_ms", str(kw.get("pulse", 120)))
    d.set_setting("barrier_close_delay_s", str(kw.get("close_delay", 1)))
    d.set_setting("barrier_travel_timeout_s", str(kw.get("travel", 10)))
    logs = []

    class FakeErrLog:  # هم‌امضا با ErrorLog محصول
        def add(self, title, message, *a, code=None, severity=None, **kw):
            logs.append((code or severity or "info", message))

    mgr = BarrierManager(d, FakeErrLog())
    mgr.apply_settings()
    return mgr, logs


B = [{"id": "b1", "name": "ورودی", "port": "SIM", "baud": 9600, "cameras": [2], "feedback": True}]


def main():
    tmp = tempfile.mkdtemp(prefix="barrier_sim_")

    # ── 1) چرخهٔ کامل: پلاک مجاز → باز → بستن خودکار ──
    mgr, logs = make_mgr(tmp, B)
    time.sleep(0.4)
    st = mgr.status_all()[0]
    check("initial state=closed (SIM feedback)", st["state"] == "closed", st)
    check("connected in SIM", st["connected"] is True)
    mgr.on_decision(2, "entry", True, "28-ی-689-23")
    st = wait_state(mgr, "b1", "open")
    check("allowed plate opens barrier", st["state"] == "open", st)
    mgr.on_decision(2, "entry", True, "28-ی-689-23")   # خودش: دوباره باز شود (آخرین خودرو)
    st = wait_state(mgr, "b1", "closed", timeout=9)
    check("auto-close after delay", st["state"] == "closed", st)

    # ── 2) پلاک ممنوع / دوربین دیگر باز نمی‌کند ──
    mgr.on_decision(2, "entry", False, "77-ب-125-44")
    time.sleep(1.2)
    check("denied plate does not open", mgr.status_all()[0]["state"] == "closed")
    mgr.on_decision(99, "entry", True, "28-ی-689-23")
    time.sleep(0.8)
    check("unmapped camera does not open", mgr.status_all()[0]["state"] == "closed")

    # ── 3) فرمان دستی ──
    mgr.manual("b1", "open")
    st = wait_state(mgr, "b1", "open")
    check("manual open", st["state"] == "open", st)
    mgr.manual("b1", "close")
    st = wait_state(mgr, "b1", "closed")
    check("manual close", st["state"] == "closed", st)
    mgr.manual("b1", "open")
    time.sleep(0.6)
    mgr.manual("b1", "stop")
    st = mgr.status_all()[0]
    check("manual stop halts motion", st["state"] in ("unknown", "closed"), st)
    try:
        mgr.manual("nope", "open")
        check("manual unknown id raises", False)
    except KeyError:
        check("manual unknown id raises", True)
    mgr.shutdown()

    # ── 4) حالت بدون بازخورد (زمان‌سنجی محض) ──
    mgr2, _ = make_mgr(tmp, [{"id": "b2", "name": "خروجی", "port": "SIM", "baud": 9600,
                              "cameras": [3], "feedback": False}])
    time.sleep(0.4)
    check("no-feedback starts unknown", mgr2.status_all()[0]["state"] == "unknown",
          mgr2.status_all()[0])
    mgr2.on_decision(3, "entry", True, "28-ی-689-23")
    time.sleep(0.3)
    check("no-feedback opening", mgr2.status_all()[0]["state"] == "opening", mgr2.status_all()[0])
    st = wait_state(mgr2, "b2", "open", timeout=6)   # travel SIM = 3s
    check("no-feedback reaches open by timer", st["state"] == "open", st)
    st = wait_state(mgr2, "b2", "closed", timeout=9)
    check("no-feedback auto-close", st["state"] == "closed", st)
    mgr2.shutdown()

    # ── 5) برگشت فتوسل هنگام بسته‌شدن ──
    mgr3, _ = make_mgr(tmp, B, close_delay=8)        # بستن دستی سریع‌تر از شمارش معکوس
    time.sleep(0.4)
    mgr3.manual("b1", "open")
    wait_state(mgr3, "b1", "open")
    mgr3.manual("b1", "close")                        # در حال بسته‌شدن…
    time.sleep(0.4)                                   # وسط حرکت هنوز
    mgr3.manual("b1", "open")                         # «بازگشت فتوسل» را تقلید می‌کند
    st = wait_state(mgr3, "b1", "open", timeout=6)
    check("reopen during closing works", st["state"] == "open", st)
    mgr3.shutdown()

    # ── 6) مهلت حرکت خیلی کوتاه → fault ──
    import barrier as _bmod
    _bmod._SimTransport.TRAVEL_S = 8.0                # بوم کندتر از مهلت حرکت (حداقل clamp = ۵s)
    mgr4, logs4 = make_mgr(tmp, B, travel=5)
    time.sleep(0.4)
    mgr4.manual("b1", "open")
    st = wait_state(mgr4, "b1", "fault", timeout=9)
    _bmod._SimTransport.TRAVEL_S = 3.0
    check("travel timeout → fault", st["state"] == "fault", st)
    check("fault logged", any(k == "barrier_motion" for k, _ in logs4), logs4)
    mgr4.manual("b1", "open")                         # خطا با فرمان جدید دوباره تلاش می‌کند
    st = wait_state(mgr4, "b1", "opening", timeout=2)
    check("manual retries after fault (opening again)", st["state"] == "opening", st)
    mgr4.shutdown()

    # ── 7) sanitize ──
    good = sanitize_barriers(json.dumps(B, ensure_ascii=False))
    check("sanitize ok", good and good[0]["port"] == "SIM" and good[0]["cameras"] == [2], good)
    try:
        sanitize_barriers("not json")
        check("sanitize bad json raises", False)
    except ValueError:
        check("sanitize bad json raises", True)
    try:
        sanitize_barriers(json.dumps([
            {"id": "x", "port": "COM3", "cameras": [1]},
            {"id": "x", "port": "COM4", "cameras": [1]}]))
        check("sanitize duplicate id raises", False)
    except ValueError:
        check("sanitize duplicate id raises", True)
    try:
        sanitize_barriers(json.dumps([{"id": "y", "port": "  ", "cameras": []}]))
        check("sanitize empty port raises", False)
    except ValueError:
        check("sanitize empty port raises", True)
    try:
        sanitize_barriers(json.dumps(B + [{"id": f"z{i}", "port": "SIM"} for i in range(12)]))
        check("sanitize >8 raises", False)
    except ValueError:
        check("sanitize >8 raises", True)

    # ── 8) خاموش بودن تنظیمات ⇒ هیچ راهبندی ──
    mgr5, _ = make_mgr(tmp, B, enabled="0")
    time.sleep(0.3)
    check("disabled → no barriers", mgr5.status_all() == [])
    check("health summary sane", mgr5.health_summary()["enabled"] is False)
    mgr5.shutdown()

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:", ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
