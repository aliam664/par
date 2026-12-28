#!/usr/bin/env python3
"""تست حالت پله‌ای (تک‌شستی) راهبند — بدون سخت‌افزار (حمل‌ونقل SIM با رفتار STEP).

سناریو: برد راهبند یک کنتاکت START دارد و هر پالس یک مرحله جلو می‌رود
(باز ← توقف ← بسته). کنترلر در حالت step باید:
  بسته + OPEN        → یک پالس STEP (بازشدن)
  باز + CLOSE         → یک پالس STEP (بستن)
  در حال بسته‌شدن + OPEN → دو پالس (توقف، بعد بازشدن)
  در حال حرکت + STOP  → یک پالس (توقف) و وضعیت «نامشخص»
  ساکن + STOP         → هیچ پالس (پالس اضافه حرکت را شروع می‌کند!)
  نامشخص + OPEN/CLOSE → هیچ پالس (فرمان نسبی کورکورانه خطرناک است)
  همگام‌سازی با سبز پس از توقف → وضعیت «باز» و ادامهٔ کار

اجرا:  python3 tests/barrier_step.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import barrier as bmod
from barrier import BarrierController, sanitize_barriers

PASS, FAIL = [], []


def check(label, cond, extra=""):
    (PASS if cond else FAIL).append(label)
    print(("✓" if cond else "✗"), label, extra if not cond else "")


class FakeErrLog:
    def __init__(self):
        self.logs = []

    def add(self, title, message, *a, code=None, severity=None, **kw):
        self.logs.append((title, message, code or severity))


def make_ctl(step=True, feedback=True, close_delay=30):
    cfg = {"id": "bs", "name": "راهبند پله‌ای", "port": "SIM", "baud": 9600,
           "cameras": [1], "feedback": feedback, "step": step}
    common = {"pulse_ms": 120, "close_delay_s": close_delay, "travel_timeout_s": 10}
    el = FakeErrLog()
    ctl = BarrierController(cfg, common, el)
    ctl.start()
    return ctl, el


def wait_state(ctl, want, timeout=9):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if ctl.status()["state"] == want:
            return True
        time.sleep(0.1)
    return False


def sim_pos(ctl):
    ctl._transport.feedback()   # advance موقعیت مجازی تا لحظهٔ حال
    return ctl._transport._pos


def main():
    bmod._SimTransport.TRAVEL_S = 3.0

    # ── sanitize: پرچم step ──
    rows = sanitize_barriers(json.dumps([
        {"id": "s1", "port": "SIM", "step": True},
        {"id": "s2", "port": "SIM"},
        {"id": "s3", "port": "SIM", "step_mode": "yes"},
    ]))
    check("sanitize step=True", rows[0]["step"] is True, rows)
    check("sanitize step default False", rows[1]["step"] is False, rows)
    check("sanitize step_mode alias", rows[2]["step"] is True, rows)

    # ── sanitize: جهت بازشدن خودکار (entry/exit/both) ──
    rows_d = sanitize_barriers(json.dumps([
        {"id": "d1", "port": "SIM", "open_direction": "entry"},
        {"id": "d2", "port": "SIM", "open_direction": "exit"},
        {"id": "d3", "port": "SIM", "open_direction": "weird"},
        {"id": "d4", "port": "SIM"},
    ]))
    check("sanitize open_direction=entry", rows_d[0]["open_direction"] == "entry", rows_d)
    check("sanitize open_direction=exit", rows_d[1]["open_direction"] == "exit", rows_d)
    check("sanitize open_direction نامعتبر → both", rows_d[2]["open_direction"] == "both", rows_d)
    check("sanitize open_direction پیش‌فرض both", rows_d[3]["open_direction"] == "both", rows_d)

    # ── چرخهٔ اصلی: بسته → باز → بسته با یک پالس در هر مرحله ──
    ctl, _ = make_ctl()
    ok = wait_state(ctl, "closed", timeout=4)
    check("step: شروع از بسته (همگام‌سازی اولیه با قرمز)", ok, ctl.status())
    check("step: وضعیت در status", ctl.status().get("step") is True, ctl.status())

    ctl.request_open("manual")
    ok = wait_state(ctl, "open", timeout=8)
    check("step: OPEN از بسته → باز (۱ پالس)", ok and sim_pos(ctl) >= 0.999, ctl.status())

    ctl.request_stop("manual")        # ساکنِ باز است؛ پالس نباید ارسال شود
    time.sleep(1.0)
    check("step: STOP در حالت ساکنِ باز پالس نمی‌فرستد", sim_pos(ctl) >= 0.999
          and ctl.status()["state"] == "open", ctl.status())

    ctl.request_close("manual")
    ok = wait_state(ctl, "closed", timeout=8)
    check("step: CLOSE از باز → بسته (۱ پالس)", ok and sim_pos(ctl) <= 0.001, ctl.status())

    # ── بازشدن دوباره وسط بسته‌شدن: دو پالس (توقف ← باز) ──
    ctl.request_open("manual")
    wait_state(ctl, "open", timeout=8)
    ctl.request_close("manual")
    time.sleep(0.7)                   # وسطِ بسته‌شدن
    check("step: در حال بسته‌شدن", ctl.status()["state"] == "closing", ctl.status())
    ctl.request_open("manual")
    ok = wait_state(ctl, "open", timeout=9)
    check("step: OPEN وسط بسته‌شدن → توقف+باز (۲ پالس)", ok and sim_pos(ctl) >= 0.999, ctl.status())
    ctl.shutdown()

    # ── توقف وسط حرکت → نامشخص؛ فرمان کورکورانه ممنوع؛ همگام‌سازی با سبز ──
    ctl, _ = make_ctl()
    wait_state(ctl, "closed", timeout=4)
    ctl.request_open("manual")
    time.sleep(0.8)                   # در حال بازشدن و میانهٔ مسیر
    ctl.request_stop("manual")
    ok = wait_state(ctl, "unknown", timeout=4)
    pos_at_stop = sim_pos(ctl)
    check("step: STOP وسط حرکت → توقف و وضعیت نامشخص",
          ok and 0.05 < pos_at_stop < 0.95, (ctl.status(), pos_at_stop))

    ctl.request_open("manual")        # نامشخص: نباید پالس بفرستد
    time.sleep(1.2)
    check("step: OPEN در وضعیت نامشخص پالس نمی‌فرستد (بوم آرام می‌ماند)",
          ctl.status()["state"] == "unknown" and abs(sim_pos(ctl) - pos_at_stop) < 0.02,
          ctl.status())

    # شبیه‌سازی فشردن ریموت و بازشدن کامل دستی (همگام‌سازی با فیدبک سبز)
    ctl._transport.pulse("OPEN", 120)
    ok = wait_state(ctl, "open", timeout=8)
    check("step: رسیدن دستی به باز کامل → همگام‌سازی وضعیت «باز»", ok, ctl.status())

    ctl.request_close("manual")
    ok = wait_state(ctl, "closed", timeout=8)
    check("step: بعد از همگام‌سازی CLOSE کار می‌کند", ok, ctl.status())
    ctl.shutdown()

    # ── بستن وسط بازشدن: دو پالس (توقف ← بسته) ──
    ctl, _ = make_ctl()
    wait_state(ctl, "closed", timeout=4)
    ctl.request_open("manual")
    time.sleep(0.7)
    ctl.request_close("manual")
    ok = wait_state(ctl, "closed", timeout=9)
    check("step: CLOSE وسط بازشدن → توقف+بسته (۲ پالس)", ok and sim_pos(ctl) <= 0.001, ctl.status())
    ctl.shutdown()

    # ── بدون فیدبک: شروع از فرض «بسته» ──
    ctl, _ = make_ctl(feedback=False)
    time.sleep(0.4)
    check("step no-feedback: شروع نامشخص", ctl.status()["state"] == "unknown", ctl.status())
    ctl.request_open("manual")
    ok = wait_state(ctl, "open", timeout=9)
    check("step no-feedback: اولین OPEN از فرض بسته حرکت می‌کند", ok, ctl.status())
    ctl.shutdown()

    # ── فیلتر جهت در on_decision: راهبندِ فقط‌ورود، خوانش خروج را باز نمی‌کند ──
    class _FakeCtl:
        def __init__(self, od):
            self.open_direction = od
            self.calls = []

        def request_open(self, source=""):
            self.calls.append(source)

    mgr = bmod.BarrierManager(None, FakeErrLog())
    entry_ctl, both_ctl = _FakeCtl("entry"), _FakeCtl("both")
    mgr._by_camera = {1: entry_ctl, 2: both_ctl}
    mgr.on_decision(1, "exit", True, "PLATE-X")     # جهت مخالف: نباید باز کند
    mgr.on_decision(1, "entry", True, "PLATE-1")    # جهت درست: باز کند
    mgr.on_decision(2, "exit", True, "PLATE-2")     # هر دو جهت: باز کند
    mgr.on_decision(2, "entry", False, "PLATE-3")   # غیرمجاز: هرگز باز نکند
    check("direction: فقط‌ورود، خروج را رد می‌کند", entry_ctl.calls == ["plate:PLATE-1"], entry_ctl.calls)
    check("direction: هر دو جهت، خروج را می‌پذیرد", both_ctl.calls == ["plate:PLATE-2"], both_ctl.calls)

    # ── فاصلهٔ بین دو پالس باید کل توالی خودکار فریمور را پوشش دهد (BUSY نشود) ──
    ctl_w, _ = make_ctl()             # pulse_ms=120 در make_ctl
    _sleeps = []
    _orig_sleep = bmod.time.sleep
    bmod.time.sleep = _sleeps.append
    try:
        ctl_w._last_pulse_ts = time.time()
        ctl_w._step_wait_release()
    finally:
        bmod.time.sleep = _orig_sleep
    ctl_w.shutdown()
    # انتظار: ۲×۰٫۱۲ + ۰٫۳ + ۰٫۴ ≈ ۰٫۹۴ ثانیه (نه فقط pulse+۰٫۴=۰٫۵۲)
    check("step: فاصلهٔ بین دو پالس >= توالی کامل فریمور",
          bool(_sleeps) and 0.85 < _sleeps[0] < 1.05, _sleeps)

    # ── تغییر جهت بازشدن بدون قطع اتصال (همان کنترلر می‌ماند، جهت زنده عوض می‌شود) ──
    class _FakeDB:
        def __init__(self, st):
            self._st = st

        def settings(self):
            return dict(self._st)

    def _dir_settings(direction):
        return {"barrier_enabled": "1",
                "barriers_json": json.dumps([{
                    "id": "ld", "name": "جهت زنده", "port": "SIM", "baud": 115200,
                    "cameras": [5], "feedback": False, "armed": True, "step": True,
                    "open_direction": direction}], ensure_ascii=False)}

    st_dir = _dir_settings("entry")
    mgr2 = bmod.BarrierManager(_FakeDB(st_dir), FakeErrLog())
    mgr2.apply_settings()
    ctl_d = mgr2._controllers.get("ld")
    check("direction live: بار اول entry ساخته شد", ctl_d is not None and ctl_d.open_direction == "entry",
          None if ctl_d is None else ctl_d.status())
    st_dir.update(_dir_settings("exit"))
    mgr2.apply_settings()
    ctl_d2 = mgr2._controllers.get("ld")
    check("direction live: تغییر جهت بدون ری‌استارت کنترلر",
          ctl_d2 is ctl_d and ctl_d2.open_direction == "exit",
          None if ctl_d2 is None else ctl_d2.status())
    for _c in list(mgr2._controllers.values()):
        _c.shutdown()

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:", ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
