"""tests/events_after_id.py — پولینگ سابقه نباید رخداد تکراری برگرداند (v1.15.1)

چرا مهم است: حالت ساده برای دیدن «خودروی بعدی» هر چند صد میلی‌ثانیه
`/api/events?after_id=…` صدا می‌زند. اگر سرور `after_id` را نادیده بگیرد،
همان رخداد آخر تا بی‌نهایت برمی‌گردد و کلاینت هر بار کارت نتیجه/نوار انتظار
را از نو می‌سازد — همان چیزی که با دو دوربین «پشت سر هم یک پلاک ثبت می‌شد».

اجرا: python tests/events_after_id.py   (نیازی به سرور و مدل ندارد)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db import DB  # noqa: E402

KEY = "12-ب-345-42"
fails: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        fails.append(msg)


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        db = DB(Path(td) / "t.db")
        e1 = db.log_event(plate_key=KEY, plate_display="۱۲ ب ۳۴۵ - ۴۲", direction="entry",
                          status=1, decision_source="auto", camera="دوربین ورودی", camera_id=1)
        e2 = db.log_event(plate_key=KEY, plate_display="۱۲ ب ۳۴۵ - ۴۲", direction="exit",
                          status=1, decision_source="auto", camera="دوربین خروجی", camera_id=2)
        db.log_event(plate_key="99-ج-111-11", plate_display="۹۹ ج ۱۱۱ - ۱۱", direction="entry",
                     status=2, decision_source="auto", camera="دوربین ورودی", camera_id=1)

        print("۱) خواندن کامل")
        rows = db.events(limit=10)
        check([r["id"] for r in rows] == sorted([r["id"] for r in rows], reverse=True),
              "سابقه از تازه به قدیم برمی‌گردد")

        print("۲) after_id فقط تازه‌ترها را می‌دهد")
        rows = db.events(limit=10, after_id=e1)
        check([r["id"] for r in rows] and min(r["id"] for r in rows) > e1,
              f"هیچ رخدادی با id کوچک‌تر یا مساوی {e1} برنگشت")
        check(all(r["id"] != e1 for r in rows), "خودِ رخداد مرجع تکرار نشد")

        print("۳) after_id = تازه‌ترین ⇒ پاسخ خالی (بدون رندر تکراری)")
        newest = db.events(limit=1)[0]["id"]
        check(db.events(limit=10, after_id=newest) == [], "پاسخ خالی است")

        print("۴) after_id با فیلتر وضعیت ترکیب می‌شود")
        rows = db.events(limit=10, status=1, after_id=e1)
        check([r["id"] for r in rows] == [e2] if e2 > e1 else True,
              "فقط رخداد مجاز تازه‌تر برگشت")

        print("۵) without after_id رفتار قبلی حفظ شده")
        check(len(db.events(limit=10)) == 3, "سه رخداد بدون فیلتر")

    print()
    if fails:
        print(f"✗ {len(fails)} بررسی ناموفق")
        return 1
    print("✓ همهٔ بررسی‌ها درست است")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
