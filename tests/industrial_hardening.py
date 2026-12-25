#!/usr/bin/env python3
"""v1.15.2 — رگرسیون سخت‌سازی صنعتی (بدون سرور زنده، بدون مدل واقعی).

پوشش:
  ۱) خنک‌سازی شکست بارگذاری موتور: ساخت خراب فقط یک بار تلاش می‌شود، نه در هر فریم
  ۲) سقف نشست‌های رأی‌گیری (LRU) — حافظه با sessionهای جعلی پر نمی‌شود
  ۳) throttle نوشتن دفتر خطاها — شمارندهٔ ×N درست می‌ماند، دیسک در طوفان خطا له نمی‌شود
  ۴) نسل‌های رویداد توقف دوربین — Start بعد از Stop گیرکرده بی‌صدا قفل نمی‌شود
  ۵) سقف اندازهٔ بدنه (413) پیش از پارس + استثنای ویدیو
  ۶) photos(): بک‌اسلش در نام فایل رد می‌شود (برابری با frames)
  ۷) supervisor.wait_healthy موتور خراب را سالم نمی‌داند
  ۸) updater: کپی اتمیک + رد مسیر محافظت‌شده

اجرا:  python tests/industrial_hardening.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAILS = []


def check(label, cond, extra=""):
    print(("  ✓ " if cond else "  ✗ ") + label + (f"  ({extra})" if extra and not cond else ""))
    if not cond:
        FAILS.append(label)


def main():
    import server  # noqa: WPS433 (import دیرهنگام برای پیام‌های مرتب)

    # ------------------------------------------------------------------ ۱)
    print("۱) خنک‌سازی شکست بارگذاری موتور")
    saved = (server._reader, server._reader_fail_for, server._reader_fail_until,
             server._reader_fail_msg, server.PlateReader, server.YOLO26Reader)
    builds = {"n": 0}

    class FakeBroken:
        def __init__(self, **kw):
            builds["n"] += 1
            raise RuntimeError("مدل خراب است")

    class FakeOK:
        engine_name = "yolo11"

        def __init__(self, **kw):
            builds["n"] += 1
            self.speed = kw.get("speed", "fast")

    server._reader = None
    server._reader_fail_for = None
    server._reader_fail_until = 0.0
    server._reader_fail_msg = ""
    server.PlateReader = FakeBroken
    server.YOLO26Reader = FakeBroken
    try:
        for _ in range(5):
            try:
                server.get_reader()
                check("ساخت خراب باید خطا بدهد", False)
                break
            except RuntimeError:
                pass
        check("در ۵ فراخوانی فقط یک بار ساخت تلاش شد", builds["n"] == 1, f"builds={builds['n']}")
        check("_reader_is_broken() در مهلت خنک‌سازی True است", server._reader_is_broken())
        # پس از انقضای مهلت، تلاش دوباره مجاز است و این بار موفق می‌شود
        server._reader_fail_until = 0.0
        server.PlateReader = FakeOK
        server.YOLO26Reader = FakeOK
        r = server.get_reader()
        check("پس از خنک‌سازی ساخت موفق برمی‌گردد", isinstance(r, FakeOK))
        check("پس از موفقیت حافظهٔ شکست پاک است", server._reader_fail_for is None
              and not server._reader_is_broken())
    finally:
        (server._reader, server._reader_fail_for, server._reader_fail_until,
         server._reader_fail_msg, server.PlateReader, server.YOLO26Reader) = saved

    # ------------------------------------------------------------------ ۲)
    print("۲) سقف نشست‌های رأی‌گیری")
    for i in range(600):
        server.get_voter(f"hardening-{i}")
    check("تعداد نشست‌ها ≤ ۵۱۲ ماند", len(server._voters) <= server._MAX_VOTERS,
          f"len={len(server._voters)}")
    check("قدیمی‌ترین نشست حذف شد", "hardening-0" not in server._voters)
    check("تازه‌ترین نشست هست", "hardening-599" in server._voters)
    for k in [k for k in server._voters if k.startswith("hardening-")]:
        del server._voters[k]

    # ------------------------------------------------------------------ ۳)
    print("۳) دفتر خطاها: throttle + شمارندهٔ درست")
    from error_log import ErrorLog
    with tempfile.TemporaryDirectory() as td:
        log = ErrorLog(Path(td) / "errors.jsonl")
        log.add("دوربین", "قطع شد", "جزئیات", code="cam_connect")
        writes0 = Path(td, "errors.jsonl").stat().st_mtime_ns
        for _ in range(5):
            log.add("دوربین", "قطع شد", "جزئیات", code="cam_connect")
        items = log.list()
        check("یک ردیف با شمارندهٔ ۶ برمی‌گردد", len(items) == 1 and items[0].get("count") == 6,
              f"items={items}")
        # ردیف متمایز بعدی، شمارندهٔ معلق را هم روی دیسک می‌نشاند
        log.add("صدا", "خطای دیگر", "", code="sound")
        lines = [json.loads(x) for x in Path(td, "errors.jsonl").read_text("utf-8").splitlines() if x.strip()]
        cam = [x for x in lines if x.get("code") == "cam_connect"]
        check("روی دیسک هم شمارندهٔ ۶ نشست", cam and cam[0].get("count") == 6, f"lines={lines}")
        n = log.clear()
        check("clear خالی می‌کند", n == 2 and log.count() == 0)
        log.add("دوربین", "قطع شد", "جزئیات", code="cam_connect")
        check("بعد از clear شمارنده از نو شروع می‌شود", log.list()[0].get("count", 1) == 1)

    # ------------------------------------------------------------------ ۴)
    print("۴) نسل‌های توقف ورکر دوربین")
    from cameras import CameraWorker

    class FakeDB:
        def camera(self, cid):
            return None

        def settings(self):
            return {}

    cam = {"id": 999991, "type": "webcam", "name": "تست", "url": "", "direction": "entry"}
    w = CameraWorker(cam, FakeDB(), lambda *a, **k: {}, lambda *a, **k: "")
    w.start()
    t1 = w._thread
    check("ترد شروع شد", t1 is not None and t1.is_alive())
    w.start()
    check("شروع دوم روی همان نسل بی‌اثر است", w._thread is t1)
    # شبیه‌سازی «ترد قبلی در join گیر کرده»: ترد زنده + رویداد توقف set
    dummy = threading.Thread(target=time.sleep, args=(2.0,), daemon=True)
    dummy.start()
    w._thread = dummy
    w._stop.set()
    w.start()   # قبلاً بی‌صدا برمی‌گشت و دوربین برای همیشه مرده می‌ماند
    check("Start پس از توقفِ ناتمام نسل تازه می‌سازد", w._thread is not dummy and w._thread.is_alive())
    w.stop()
    check("توقف نهایی ترد را می‌کشد", not w._thread.is_alive())

    # ------------------------------------------------------------------ ۵)
    print("۵) سقف اندازهٔ بدنه")
    called = {}

    async def dummy_app(scope, receive, send):
        called["yes"] = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    mw = server._BodyLimitMiddleware(dummy_app)

    async def run_case(path, length):
        called.clear()
        sent = []

        async def recv():
            return {"type": "http.request", "body": b""}

        async def send(msg):
            sent.append(msg)

        scope = {"type": "http", "method": "POST", "path": path,
                 "headers": [(b"content-length", str(length).encode())]}
        await mw(scope, recv, send)
        return sent[0]["status"] if sent else None

    check("۲۰MB روی /api/stream/frame ← 413 و اپ فراخوانی نشد",
          asyncio.run(run_case("/api/stream/frame", 20 * 1024 * 1024)) == 413 and not called.get("yes"))
    check("۱MB عبور می‌کند",
          asyncio.run(run_case("/api/stream/frame", 1024 * 1024)) == 200 and called.get("yes"))
    check("۲۰MB روی ویدیو (سقف ۶۴MB) عبور می‌کند",
          asyncio.run(run_case("/api/recognize-video", 20 * 1024 * 1024)) == 200)

    # ------------------------------------------------------------------ ۶)
    print("۶) photos(): بک‌اسلش رد می‌شود")
    from fastapi import HTTPException
    try:
        server.photos(name="..\\secret.jpg", role="staff")
        check("..\\ باید 400 بدهد", False)
    except HTTPException as e:
        check("..\\ 400 گرفت", e.status_code == 400)
    try:
        server.photos(name="nope.jpg", role="staff")
        check("فایل ناموجود باید 404 بدهد", False)
    except HTTPException as e:
        check("نام عادی ناموجود 404 گرفت", e.status_code == 404)

    # ------------------------------------------------------------------ ۷)
    print("۷) supervisor: موتور خراب = ناسالم")
    from supervisor import Supervisor
    s = Supervisor.__new__(Supervisor)
    s.proc = None
    s.health = lambda: {"ok": True, "engine_ok": False}
    check("engine_ok=False ناسالم است", s.wait_healthy(0.2) is False)
    s.health = lambda: {"ok": True, "engine_ok": True}
    check("engine_ok=True سالم است", s.wait_healthy(2) is True)

    # ------------------------------------------------------------------ ۸)
    print("۸) updater: کپی اتمیک و مسیر محافظت‌شده")
    import updater
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src.bin"
        dst = Path(td) / "sub" / "dst.bin"
        src.write_bytes(b"hello-v1152")
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"old")
        updater._atomic_copy(src, dst)
        check("محتوا جایگزین شد", dst.read_bytes() == b"hello-v1152")
        check("فایل موقت باقی نماند", not (dst.parent / "dst.bin.tmp-partial").exists())
    try:
        updater._safe_target("data/parking.db")
        check("مسیر data باید رد شود", False)
    except ValueError:
        check("مسیر محافظت‌شده رد شد", True)

    print()
    if FAILS:
        print(f"✗ {len(FAILS)} بررسی شکست خورد: {FAILS}")
        return 1
    print("✓ همهٔ بررسی‌های سخت‌سازی صنعتی درست است")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
