#!/usr/bin/env python3
"""Offline tests for the read-only vehicle/resident statistics service."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db import DB  # noqa: E402
from vehicle_stats import VehicleStatsService  # noqa: E402


failures = []


def check(condition, message):
    print(("  ✓ " if condition else "  ✗ ") + message)
    if not condition:
        failures.append(message)


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        frames = root / "frames"
        frames.mkdir()
        for name in ("car1.jpg", "car1_exit.jpg", "car1_new.jpg", "car2.jpg", "unknown.jpg", "secret.jpg", "crop1.jpg"):
            (frames / name).write_bytes(b"test-image")
        db = DB(root / "stats.db")
        with db.conn() as c:
            for table in ("access_events", "unregistered_readings", "permits", "vehicles", "residents"):
                c.execute("DELETE FROM " + table)
        r1 = db.add_resident("علی رضایی", "بلاک A - واحد ۳")
        r2 = db.add_resident("مریم احمدی", "بلاک B - واحد ۷")
        v1 = db.add_vehicle(r1, "28-ی-689-23", "۲۸ ی ۶۸۹ - ۲۳", "پژو", "سفید")
        v2 = db.add_vehicle(r2, "66-ل-483-13", "۶۶ ل ۴۸۳ - ۱۳", "تیبا", "سفید")

        def event(**kw):
            return db.log_event(**kw)

        e1 = event(ts="2026-12-01 08:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
                   direction="entry", status=1, vehicle_id=v1, resident_id=r1, frame="car1.jpg")
        e2 = event(ts="2026-12-01 10:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
                   direction="exit", status=1, vehicle_id=v1, resident_id=r1, duration_minutes=120,
                   paired_entry_ts="2026-12-01 08:00:00", frame="frames/car1_exit.jpg", plate_crop="crop1.jpg")
        e3 = event(ts="2026-12-02 09:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
                   direction="entry", status=1, vehicle_id=v1, resident_id=r1, frame="car1_new.jpg")
        e4 = event(ts="2026-12-01 09:00:00", plate_key="66-ل-483-13", plate_display="۶۶ ل ۴۸۳ - ۱۳",
                   direction="entry", status=1, vehicle_id=v2, resident_id=r2, frame="car2.jpg")
        e5 = event(ts="2026-12-01 09:30:00", plate_key="66-ل-483-13", plate_display="۶۶ ل ۴۸۳ - ۱۳",
                   direction="exit", status=1, vehicle_id=v2, resident_id=r2, duration_minutes=30,
                   paired_entry_ts="2026-12-01 09:00:00")
        event(ts="2026-12-01 11:00:00", plate_key="66-ل-483-13", plate_display="۶۶ ل ۴۸۳ - ۱۳",
              direction="entry", status=0, vehicle_id=v2, resident_id=r2)
        event(ts="2026-12-01 12:00:00", plate_key="99-ج-111-11", plate_display="۹۹ ج ۱۱۱ - ۱۱",
              direction="entry", status=2, frame="unknown.jpg")
        event(ts="2026-11-30 08:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
              direction="entry", status=1, vehicle_id=v1, resident_id=r1)
        event(ts="2026-12-03 08:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
              direction="exit", status=1, vehicle_id=v1, resident_id=r1, duration_minutes=1,
              paired_entry_ts="2026-12-02 09:00:00")
        # A legacy path must be reduced to a basename and must not escape frames/.
        # This denied event also leaves the previous allowed entry open, which
        # lets the test cover both photo fallback and open-visit state.
        event(ts="2026-12-02 10:00:00", plate_key="28-ی-689-23", plate_display="۲۸ ی ۶۸۹ - ۲۳",
              direction="exit", status=0, vehicle_id=v1, resident_id=r1, frame="../secret.jpg")

        service = VehicleStatsService(db, frames)
        data = service.overview(start="2026-12-01", end="2026-12-02")
        s = data["summary"]
        check(s["visits"] == 3, "three allowed entries in the selected period")
        check(s["exits"] == 2, "allowed exits are counted separately")
        check(s["denied"] == 2 and s["unregistered"] == 1, "denied/unregistered are separate")
        check(s["unique_plates"] == 2, "distinct allowed vehicles in the period")
        check(s["completed_visits"] == 2 and s["average_duration"] == 75,
              "duration statistics use completed exits only")
        check(s["open_at_end"] == 1 and s["open_in_period"] == 1, "open visit state is derived from history")
        check(data["daily"][0]["unique_plates"] == 2 and data["daily"][1]["unique_plates"] == 1,
              "daily unique plates use allowed entries")
        check(data["daily"][0]["active_plates"] == 2 and data["daily"][1]["active_plates"] == 1,
              "daily active plates count vehicles with an allowed event")
        check(data["top_residents"][0]["resident_id"] == r1 and data["top_residents"][0]["visits"] == 2,
              "resident ranking is by allowed visits")
        check(data["top_vehicles"][0]["vehicle_id"] == v1 and data["top_vehicles"][0]["visits"] == 2,
              "vehicle ranking is by allowed visits")
        v1_row = next(v for v in data["vehicles"] if v["vehicle_id"] == v1)
        check(v1_row["photo"]["available"] and v1_row["photo"]["name"] == "secret.jpg",
              "latest available photo is selected without trusting a path")
        check(v1_row["photo"]["url"] == "/frames/secret.jpg", "photo URL contains only a safe basename")
        photo_acc = {"latest_photo": None}
        service._consider_photo(photo_acc, {"id": 100, "frame": "car1.jpg"})
        service._consider_photo(photo_acc, {"id": 101, "frame": "gone.jpg", "plate_crop": "crop1.jpg"})
        check(photo_acc["latest_photo"]["name"] == "car1.jpg",
              "an available full-car snapshot is preferred over a newer crop")

        by_name = service.overview(start="2026-12-01", end="2026-12-02", q="علی")
        check(by_name["summary"]["visits"] == 2 and by_name["matches"]["residents"][0]["id"] == r1,
              "name search filters resident statistics")
        by_unit = service.overview(start="2026-12-01", end="2026-12-02", q="بلاک A")
        check(by_unit["summary"]["visits"] == 2, "block/unit text search works")
        by_plate = service.overview(start="2026-12-01", end="2026-12-02", q="۲۸ ی ۶۸۹ - ۲۳")
        check(by_plate["summary"]["visits"] == 2 and by_plate["matches"]["vehicles"][0]["id"] == v1,
              "Persian plate search normalizes digits and spacing")
        no_result = service.overview(start="2026-12-01", end="2026-12-02", q="نام وجود ندارد")
        check(no_result["summary"]["visits"] == 0 and no_result["matches"]["residents"] == [],
              "unknown search returns an empty state")

        detail = service.events(start="2026-12-01", end="2026-12-02", vehicle_id=v1, limit=1)
        check(detail["matched"] == 4 and detail["returned"] == 1 and detail["has_more"],
              "event details paginate without losing the total match count")
        check(detail["events"][0]["id"] == 9 or detail["events"][0]["ts"] == "2026-12-02 10:00:00",
              "event details are returned newest first")
        check(detail["vehicle"]["id"] == v1, "detail response includes the selected vehicle")
        missing = service.events(start="2026-12-01", end="2026-12-02", vehicle_id=v2)
        check(all(e["photo"] is None or not e["photo"]["available"] for e in missing["events"] if e["id"] == e5),
              "missing photos are marked unavailable instead of broken")

        zero = service.overview(start="2026-12-01", end="2026-12-02", vehicle_id=99999)
        check(zero["summary"]["visits"] == 0 and zero["vehicles"] == [], "unknown vehicle returns zero state")
        try:
            service.overview(start="2026-12-03", end="2026-12-01")
            check(False, "invalid date range is rejected")
        except ValueError:
            check(True, "invalid date range is rejected")

    print()
    if failures:
        print(f"✗ {len(failures)} بررسی ناموفق")
        return 1
    print("✓ همهٔ بررسی‌های آمار خودرو درست است")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
