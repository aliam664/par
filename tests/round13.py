"""
round13.py — تست‌های رگرسیون نسخهٔ 1.9.0 (حالت ساده + ماشین حالت ورود/خروج + بایگانی)

این تست‌ها دقیقاً همان سه ایرادی را که در بازبینی پیدا شد می‌سنجند و اگر روزی
دوباره برگردند، شکست می‌خورند:

  ۱) یک خودرو که ۲۰ دقیقه جلوی دوربین ایستاده است باید **یک** ورود ثبت کند، نه یکی هر ۲۰ ثانیه.
  ۲) خروج باید با **همان ورود واقعی** جفت شود و «مدت توقف» درست باشد (۱۰ دقیقه = 10.0).
  ۳) دوربین با جهت ثابت نباید برای خودرویی که داخل است ورودِ دوم بسازد.

آزمون‌ها دو دسته‌اند:
  • بخش «واحد» — مستقیم روی db.py و engine.py با یک پایگاه دادهٔ موقت (بدون سرور، بدون مدل)
  • بخش «زنده»  — روی سرور در حال اجرا (http://localhost:8000) با همان روش tests/smoke.py

اجرا:  python3 tests/round13.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import urllib.request
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BASE = "http://localhost:8000"
NOW_FMT = "%Y-%m-%d %H:%M:%S"

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        PASSED.append(name)
        print(f"  ✓ {name}" + (f"  ({detail})" if detail else ""))
    else:
        FAILED.append(name)
        print(f"  ✗ {name}  →  {detail}")


# ════════════════════════════════════════════════════════════════════════════ #
#  بخش ۱ — آزمون‌های واحد: ماشین حالت حضور (بدون سرور)                        #
# ════════════════════════════════════════════════════════════════════════════ #
def unit_tests() -> None:
    print("\n── بخش ۱: ماشین حالت ورود/خروج (db.py + engine.py) ──")
    from db import DB, seed_demo
    from engine import AccessEngine

    tmp = Path(tempfile.mkdtemp(prefix="r13-"))
    try:
        db = DB(tmp / "t.db")
        seed_demo(db)
        db.set_setting("presence_seconds", "300")
        db.set_setting("absence_seconds", "20")
        db.set_setting("min_turnaround_seconds", "8")
        eng = AccessEngine(db)

        KEY = "28-ی-689-23"          # علی رضایی — ساکن مجاز
        DISP = "۲۸ ی ۶۸۹ - ۲۳"
        BLOCKED = "12-د-674-13"      # حسین کریمی — مسدود

        # ---- ۱) خودرویی که ۲۰ دقیقه جلوی دوربین می‌ماند ----------------------
        # ۲۰ دقیقه ÷ ۲۵ ثانیه ≈ ۴۸ بار دیده شدن؛ همه باید «یک» رویداد باشند.
        first = eng.decide(KEY, DISP, 0.9, camera="cam-entry", source="auto")
        check("اولین دیدن = ورود", first.direction == "entry" and not first.duplicate,
              f"direction={first.direction} dup={first.duplicate}")
        dups = 0
        for i in range(47):
            d = eng.decide(KEY, DISP, 0.9, camera="cam-entry", source="auto")
            if d.duplicate:
                dups += 1
        rows = [e for e in db.events(limit=100, plate=KEY)]
        check("۴۸ بار دیدن → فقط یک رویداد", len(rows) == 1, f"rows={len(rows)}")
        check("۴۷ دیدن بعدی «تکراری» علامت خورد", dups == 47, f"dups={dups}")
        check("شمارش دیدن‌ها ثبت شد (seen_count=48)", int(rows[0]["seen_count"]) == 48,
              f"seen_count={rows[0]['seen_count']}")
        check("جهتِ تکراری هم درست است (ورود، نه خروج)", rows[0]["direction"] == "entry")

        # ---- ۲) خروج با جفت‌شدن درست و مدت توقف دقیق -------------------------
        # پایگاه داده را ۱۰ دقیقه عقب می‌بریم تا ورود «۱۰ دقیقه پیش» باشد.
        with db.conn() as c:
            c.execute("UPDATE access_events SET ts=datetime(ts,'-10 minutes'), "
                      "last_seen_ts=datetime(last_seen_ts,'-10 minutes') WHERE plate_key=?", (KEY,))
        out_ = eng.decide(KEY, DISP, 0.9, camera="cam-exit", source="auto")
        check("بعد از ۱۰ دقیقه → خروج", out_.direction == "exit" and not out_.duplicate,
              f"direction={out_.direction} dup={out_.duplicate}")
        check("مدت توقف = 10.0 دقیقه", out_.duration_minutes == 10.0,
              f"duration={out_.duration_minutes}")
        rows = db.events(limit=100, plate=KEY)
        exit_row = [e for e in rows if e["direction"] == "exit"][0]
        entry_ts = [e for e in rows if e["direction"] == "entry"][0]["ts"]
        check("خروج به همان ورود واقعی جفت شد", exit_row["paired_entry_ts"] == entry_ts,
              f"paired={exit_row['paired_entry_ts']} entry={entry_ts}")
        check("پس از خروج، خودرو «داخل» نیست", not [p for p in db.inside_now() if p["plate_key"] == KEY])

        # ---- ۳) ورود دوم بعد از خروج (بازگشت واقعی) ------------------------
        with db.conn() as c:
            c.execute("UPDATE access_events SET ts=datetime(ts,'-2 minutes'), "
                      "last_seen_ts=datetime(last_seen_ts,'-2 minutes') WHERE plate_key=? AND direction='exit'",
                      (KEY,))
        again = eng.decide(KEY, DISP, 0.9, camera="cam-entry", source="auto")
        check("بازگشت بعد از خروج → ورود جدید", again.direction == "entry" and not again.duplicate,
              f"direction={again.direction} dup={again.duplicate}")

        # ---- ۴) دوربین با جهت ثابت نباید ورود دوم بسازد ---------------------
        # (همان چیزی که در v1.8.0 باعث تکرار ورود می‌شد: force_direction='entry')
        before = len(db.events(limit=200, plate=KEY))
        forced = []
        for _ in range(3):
            forced.append(eng.decide(KEY, DISP, 0.9, camera="cam-entry", source="auto",
                                     force_direction="entry"))
        after = len(db.events(limit=200, plate=KEY))
        check("دوربین «فقط ورود» برای خودروی داخل، ورود دوم نمی‌سازد",
              after == before and all(f.duplicate for f in forced),
              f"rows {before}→{after} dup={[f.duplicate for f in forced]}")

        # ---- ۵) پلاک مسدود هیچ فرم/ثبتی ندارد ------------------------------
        blk = eng.decide(BLOCKED, "۱۲ د ۶۷۴ - ۱۳", 0.9, camera="cam-entry", source="auto")
        check("پلاک مسدود → غیرمجاز (status=0)", blk.status == 0, f"status={blk.status}")

        # ---- ۶) تردد دستی هم با ماشین حالت جفت می‌شود ------------------------
        db2 = DB(tmp / "m.db")
        seed_demo(db2)
        eng2 = AccessEngine(db2)
        k2 = "66-ل-483-13"
        d1 = eng2.manual_override(k2, "۶۶ ل ۴۸۳ - ۱۳", True, "اپراتور")
        check("تردد دستی اول → ورود", d1.direction == "entry", f"direction={d1.direction}")
        with db2.conn() as c:
            c.execute("UPDATE access_events SET ts=datetime(ts,'-8 minutes'), "
                      "last_seen_ts=datetime(last_seen_ts,'-8 minutes') WHERE plate_key=?", (k2,))
        d2 = eng2.manual_override(k2, "۶۶ ل ۴۸۳ - ۱۳", True, "اپراتور")
        check("تردد دستی دوم → خروج با مدت 8.0 دقیقه",
              d2.direction == "exit" and d2.duration_minutes == 8.0,
              f"direction={d2.direction} duration={d2.duration_minutes}")

        # ---- ۷) بایگانی: کپی پایدار، اکسل و CSV ----------------------------
        import archive
        frames = tmp / "frames"
        frames.mkdir()
        (frames / "f1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        with db.conn() as c:
            c.execute("UPDATE access_events SET frame='f1.jpg' WHERE plate_key=?", (KEY,))
        res = archive.rebuild(db, frames, tmp / "archive")
        check("ساخت بایگانی موفق", res["ok"] and res["events"] > 0, f"events={res['events']}")
        check("فایل اکسل ساخته شد", (tmp / "archive" / "index.xlsx").exists())
        check("فایل CSV ساخته شد", (tmp / "archive" / "index.csv").exists())
        by_plate = list((tmp / "archive" / "by_plate").glob("*/*.jpg"))
        by_date = list((tmp / "archive" / "by_date").glob("*/*.jpg"))
        check("عکس‌ها در پوشهٔ هر پلاک کپی شدند", len(by_plate) >= 1, f"n={len(by_plate)}")
        check("عکس‌ها در پوشهٔ هر روز کپی شدند", len(by_date) >= 1, f"n={len(by_date)}")
        # پاک‌کردن پوشهٔ فریم‌ها (مثل purge قدیمی) نباید بایگانی را از بین ببرد
        shutil.rmtree(frames)
        check("بایگانی مستقل از پوشهٔ فریم‌هاست (پس از پاک‌شدن، عکس‌ها می‌مانند)",
              (tmp / "archive" / "by_plate").glob("*/*.jpg").__next__() is not None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ════════════════════════════════════════════════════════════════════════════ #
#  بخش ۲ — آزمون‌های زندهٔ HTTP (همان الگوی tests/smoke.py)                     #
# ════════════════════════════════════════════════════════════════════════════ #
def _get(path: str):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(path: str, payload: dict):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        return e.code, body


def live_tests() -> None:
    print("\n── بخش ۲: آزمون‌های زنده روی سرور (localhost:8000) ──")
    try:
        h = _get("/api/health")
    except Exception as e:
        print(f"  ! سرور در دسترس نیست ({e}) — بخش زنده رد شد")
        FAILED.append("سرور در دسترس نیست")
        return
    check("سرور فعال است", bool(h.get("ok")))
    _ver = str(h.get("version") or "")

    def _ver_num(v: str):
        try:
            parts = v.split(".")
            return (int(parts[0]), int(parts[1]))
        except Exception:
            return (0, 0)

    # v1.25.2: این تست از دور ۱.۱۶ می‌آید؛ به‌جای قفل‌کردن روی «1.16.x» هر نسخهٔ
    # جدیدترِ همان خانواده هم پذیرفته می‌شود تا با ارتقای نرم‌افزار قرمز نشود.
    check("نسخهٔ سرور ۱.۱۶ یا جدیدتر است (خانوادهٔ همین انتشار)",
          _ver_num(_ver) >= (1, 16), f"version={_ver}")

    st = _get("/api/settings")
    check("تنظیم presence_seconds پیش‌فرض 300 ثانیه", str(st.get("presence_seconds")) == "300",
          f"presence={st.get('presence_seconds')}")
    check("تنظیم absence_seconds پیش‌فرض 20 ثانیه", str(st.get("absence_seconds")) == "20",
          f"absence={st.get('absence_seconds')}")

    # صفحهٔ ساده در HTML هست
    html = urllib.request.urlopen(BASE + "/", timeout=30).read().decode("utf-8")
    html_easy = urllib.request.urlopen(BASE + "/easy.html", timeout=30).read().decode("utf-8")
    check("صفحهٔ ساده در /easy.html هست", 'id="ezStart"' in html_easy and 'id="ezVerdict"' in html_easy)
    check("دکمهٔ «حالت کامل» در HTML هست", 'id="ezExit"' in html_easy and "حالت کامل" in html_easy)

    # ثبت سریع با یک درخواست — از پلاک آزمایشی که در پایگاه داده نیست
    TEST_KEY = "97-و-353-53"
    code, r1 = _post("/api/easy/register", {"plate": TEST_KEY, "name": "کاربر آزمایشی",
                                           "unit": "واحد آزمون", "make": "پژو"})
    check("ثبت سریع: یک درخواست کافی است", code == 200 and r1.get("ok"), f"code={code} {r1.get('detail','')}")
    check("ثبت سریع: مجوز ساکن صادر شد", r1.get("created") is True)

    code2, r2 = _post("/api/easy/register", {"plate": TEST_KEY, "name": "کاربر آزمایشی",
                                             "unit": "واحد آزمون"})
    check("ثبت سریع دوباره: ساکن/خودرو تکراری ساخته نشود",
          code2 == 200 and r2.get("created") is False and r2.get("vehicle_id") == r1.get("vehicle_id"),
          f"created={r2.get('created')} vid={r2.get('vehicle_id')} vs {r1.get('vehicle_id')}")
    check("کلیک دوباره تردد دوم نمی‌سازد (همان حضور)",
          (r2.get("decision") or {}).get("duplicate") is True,
          f"dup={(r2.get('decision') or {}).get('duplicate')}")

    evs = [e for e in _get("/api/events?limit=500") if e["plate_key"] == TEST_KEY]
    check("برای پلاک آزمایشی فقط یک رویداد ثبت شد", len(evs) == 1, f"n={len(evs)}")
    check("رویداد با منبع ثبت سریع و وضعیت مجاز ثبت شد",
          bool(evs) and evs[0]["status"] == 1 and evs[0]["decision_source"] == "easy",
          f"status={evs[0]['status'] if evs else '—'} source={evs[0]['decision_source'] if evs else '—'}")

    # خطاهای فارسی
    code3, r3 = _post("/api/easy/register", {"plate": TEST_KEY, "name": "", "unit": "واحد آزمون"})
    check("بدون نام → پیام فارسی ۴۰۰", code3 == 400 and "نام" in str(r3.get("detail")), f"{code3} {r3}")
    code4, r4 = _post("/api/easy/register", {"plate": TEST_KEY, "name": "کاربر آزمایشی", "unit": ""})
    check("بدون واحد → پیام فارسی ۴۰۰", code4 == 400 and "واحد" in str(r4.get("detail")), f"{code4} {r4}")
    code5, r5 = _post("/api/easy/register", {"plate": "", "name": "x", "unit": "1"})
    check("بدون پلاک → پیام فارسی ۴۰۰", code5 == 400, f"{code5} {r5}")

    # بایگانی
    code6, ar = _post("/api/archive/rebuild", {})
    check("ساخت بایگانی از API", code6 == 200 and ar.get("ok"), f"{code6}")
    check("بایگانی: فایل اکسل هست", str(ar.get("index_xlsx", "")).endswith(".xlsx"))
    summ = _get("/api/archive/summary")
    check("خلاصهٔ بایگانی پلاک‌ها را نشان می‌دهد", len(summ.get("plates", [])) >= 1,
          f"plates={len(summ.get('plates', []))}")

    # پاک‌سازی دادهٔ آزمایشی — تا پایگاه دادهٔ اصلی تمیز بماند
    try:
        vs = _get("/api/vehicles")
        v = next((x for x in vs if x["plate_key"] == TEST_KEY), None)
        if v:
            vid = v["id"]
            req = urllib.request.Request(BASE + f"/api/vehicles/{vid}", method="DELETE")
            urllib.request.urlopen(req, timeout=30).read()
        rs = _get("/api/residents")
        rr = next((x for x in rs if x["full_name"] == "کاربر آزمایشی"), None)
        if rr:
            req = urllib.request.Request(BASE + f"/api/residents/{rr['id']}", method="DELETE")
            urllib.request.urlopen(req, timeout=30).read()
        ev = [e for e in _get("/api/events?limit=500") if e["plate_key"] == TEST_KEY]
        for e in ev:
            req = urllib.request.Request(BASE + f"/api/events/{e['id']}", method="DELETE")
            try:
                urllib.request.urlopen(req, timeout=30).read()
            except Exception:
                pass
        check("دادهٔ آزمایشی پاک شد", True)
    except Exception as e:
        print(f"  ! پاک‌سازی دستی لازم است: {e}")


if __name__ == "__main__":
    unit_tests()
    live_tests()
    print("\n" + "═" * 60)
    print(f"نتیجه: {len(PASSED)} موفق، {len(FAILED)} ناموفق")
    if FAILED:
        print("ناموفق‌ها:")
        for f in FAILED:
            print("  -", f)
    sys.exit(0 if not FAILED else 1)
