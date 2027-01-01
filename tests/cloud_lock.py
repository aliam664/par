# -*- coding: utf-8 -*-
"""تست‌های آفلاین مرکز کنترل (cloud_link) — بدون شبکه و بدون Supabase واقعی.

اجرای مستقل:  python3 tests/cloud_lock.py
"""

import importlib.util
import json
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("cloud_link", ROOT / "cloud_link.py")
cloud_link = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cloud_link)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("✓" if cond else "✗"), name, detail or "")


class FakeHTTP:
    """جایگزین شبکه — جدول‌های خیلی کوچک در حافظه."""

    def __init__(self):
        self.device_policy = {}   # device_id → row
        self.global_policy = None
        self.events = []
        self.commands = []        # rows pending for device
        self.fail = False
        self.fail_until = 0.0
        self.fail_from = 0.0

    def __call__(self, url, headers, method="GET", body=None, timeout=15.0):
        t = time.time()
        if self.fail or (self.fail_from and t < self.fail_from):
            raise IOError("network down")
        if method == "GET" and "device_policy" in url:
            did = url.split("device_id=eq.")[1].split("&")[0]
            row = self.device_policy.get(did)
            return [row] if row else []
        if method == "GET" and "global_policy" in url:
            return [self.global_policy] if self.global_policy else []
        if method == "POST" and "events" in url and "commands" not in url:
            self.events.extend(json.loads(body.decode("utf-8")))
            return None
        if method == "GET" and "device_commands" in url:
            return [r for r in self.commands if r.get("status") == "pending"]
        if method == "PATCH" and "device_commands" in url:
            cid = int(url.split("id=eq.")[1])
            payload = json.loads(body.decode("utf-8"))
            for r in self.commands:
                if r.get("id") == cid:
                    r.update(payload)
            return None
        raise ValueError("unexpected url " + url)


def make_link(tmpdir, fake, **cfg_over):
    cfg = {"enabled": True, "supabase_url": "https://sb.example",
           "supabase_anon_key": "anon-key", "table_prefix": "lpr_"}
    cfg.update(cfg_over)
    cfg_path = Path(tmpdir) / "cloud.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    (Path(tmpdir) / "data").mkdir(exist_ok=True)
    did_file = Path(tmpdir) / "data" / "device_id.txt"
    did_file.write_text("dev123", encoding="utf-8")
    # redirect module paths into tmpdir
    cloud_link.DEVICE_FILE = did_file
    cloud_link.STATE_FILE = Path(tmpdir) / "data" / "cloud_state.json"
    cloud_link.UPDATE_NOW_FLAG = Path(tmpdir) / "data" / "update_now.flag"
    link = cloud_link.CloudLink(cfg_path=cfg_path)
    cloud_link._http_json = fake
    return link


def main() -> int:
    import os
    tmp = tempfile.mkdtemp()

    def tdir(name):
        p = os.path.join(tmp, name)
        os.makedirs(p, exist_ok=True)
        return p

    # 1) دستگاه فعال، بدون سیاست جهانی → آزاد
    fake = FakeHTTP()
    link = make_link(tmp, fake)
    st = link.refresh_policy()
    check("unregistered+allow → unlocked", not st.locked and st.reason == "")

    # 2) قفل دستگاه
    fake.device_policy["dev123"] = {"status": "locked", "note": "عدم پرداخت", "expires_at": None}
    st = link.refresh_policy()
    check("device locked", st.locked and st.reason == "device" and "پرداخت" in st.note)
    check("locked property", link.locked is True)

    # 3) باز شدن دوباره
    fake.device_policy["dev123"] = {"status": "active", "note": "", "expires_at": None}
    st = link.refresh_policy()
    check("device unlock", not st.locked)

    # 4) قفل سراسری حتی با سیاست فعال
    fake.global_policy = {"status": "locked", "note": "سرویس"}
    st = link.refresh_policy()
    check("global locked", st.locked and st.reason == "global")
    fake.global_policy = None

    # 5) انقضای اشتراک
    fake.device_policy["dev123"] = {"status": "active", "note": "",
                                    "expires_at": "2000-01-01T00:00:00Z"}
    st = link.refresh_policy()
    check("subscription expired", st.locked and st.reason == "expired")

    # 6) دستگاه ثبت‌نشده در حالت سخت‌گیرانه
    link2 = make_link(tdir("t2"), FakeHTTP(), unregistered="lock")
    st = link2.refresh_policy()
    check("unregistered mode=lock", st.locked and st.reason == "unregistered")

    # 7) قطعی شبکه داخل مهلت → آزاد
    fake3 = FakeHTTP()
    fake3.fail = True
    link3 = make_link(tdir("t3"), fake3)
    link3._last_ok = time.time() - 3600          # آخرین اجازه ۱ ساعت پیش
    st = link3.refresh_policy()
    check("offline inside grace → unlocked", not st.locked)

    # 8) قطعی شبکه پس از پایان مهلت → قفل
    link3._last_ok = time.time() - 80 * 3600     # ۸۰ ساعت پیش؛ مهلت ۷۲ ساعت
    st = link3.refresh_policy()
    check("offline grace expired → locked", st.locked and st.reason == "grace")

    # 9) حالت آفلاین کامل (cloud.json غیرفعال) → همیشه آزاد
    link4 = make_link(tdir("t4"), FakeHTTP(), enabled=False)
    st = link4.refresh_policy()
    check("cloud disabled → unlocked & events off", not st.locked and not link4.events_enabled)

    # 10) صف رخدادها: ثبت، ارسال دسته‌ای و برگشت در خطا
    fake5 = FakeHTTP()
    link5 = make_link(tdir("t5"), fake5)
    link5.submit_event("12ب345ایران", "12ب345ایران", 1, direction="entry", camera="ورودی")
    link5.submit_event("22س111", "22س111", 0, direction="exit", camera="خروجی")
    n = link5.flush_events()
    check("events flushed", n == 2 and len(fake5.events) == 2)
    ev = fake5.events[0]
    check("event fields", ev["device_id"] == "dev123" and ev["status"] == 1 and ev["plate_key"])
    fake5.fail = True
    link5.submit_event("33ت222", "33ت222", 2)
    n = link5.flush_events()
    check("failed flush keeps queue", n == 0 and link5.pending_events() == 1)
    fake5.fail = False
    n = link5.flush_events()
    check("retry flush", n == 1 and len(fake5.events) == 3)

    # 11) دستور راه دور UPDATE_NOW و UPDATE_ALL
    fake6 = FakeHTTP()
    fake6.commands = [{"id": 7, "command": "UPDATE_NOW", "status": "pending"}]
    link6 = make_link(tdir("t6"), fake6)
    done = link6.poll_commands()
    flag = cloud_link.UPDATE_NOW_FLAG
    check("UPDATE_NOW executed + flag", done and done[0]["result"] == "ok" and flag.exists())
    check("command marked done", fake6.commands[0]["status"] == "done")
    if flag.exists():
        flag.unlink()
    fake6.commands = [{"id": 8, "command": "UPDATE_ALL", "status": "pending"}]
    done = link6.poll_commands()
    check("UPDATE_ALL executed + flag", done and done[0]["result"] == "ok" and flag.exists())
    check("UPDATE_ALL marked done", fake6.commands[0]["status"] == "done")

    # 12) ارزیابی سیاست: اولویت قفل دستگاه بر انقضا
    st = cloud_link.CloudLink.__new__(cloud_link.CloudLink)
    st.device_id = "x"
    st.unregistered = "allow"
    s = link._eval({"status": "locked", "note": "n", "expires_at": None}, None)
    check("eval priority device", s.locked and s.reason == "device")

    # 13) فایل‌های پنل سر جایشان هستند و پیکربندی/ورود دارند
    panel = ROOT / "panel"
    idx = (panel / "index.html")
    js = (panel / "panel.js")
    cfgjs = (panel / "config.js")
    ok_files = idx.exists() and js.exists() and cfgjs.exists()
    ok_content = ok_files and "signInWithPassword" in js.read_text(encoding="utf-8") \
        and "PANEL_CONFIG" in cfgjs.read_text(encoding="utf-8") \
        and "lpr_events" in js.read_text(encoding="utf-8")
    check("panel files present + wired", ok_content)

    fails = [r for r in RESULTS if not r[1]]
    print()
    print(f"نتیجه: {len(RESULTS) - len(fails)} موفق، {len(fails)} ناموفق")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
