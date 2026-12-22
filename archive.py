"""
archive.py — «بایگانی تردد» (a permanent, browsable archive of every pass).

Why a separate archive?  `data/frames/` is a working folder: snapshots older than
`retention_days` are deleted there to keep the disk clean.  The archive copies
the pictures out of it, so the *history stays complete* even after the working
folder is purged.

Layout (created under data/archive):

    data/archive/
      by_plate/  1403-ی-689-23/           <- one folder per plate (Persian digits)
                   1405-10-01_14-32-10_ورود.jpg
                   1405-10-01_16-05-44_خروج.jpg
      by_date/   1405-10-01/              <- one folder per day (Jalali date)
                   143210_ورود_28-ی-689-23.jpg
                   160544_خروج_28-ی-689-23.jpg
      index.xlsx                          <- Excel table of every event
      index.csv                           <- the same table as CSV (backup)
      latest.json                         <- pointer to the last export

The file names carry the date, the time and the direction, so the folders are
sorted in a meaningful order in any file browser, and a picture found anywhere
still explains itself.

Everything here is best-effort: an archive failure must never break a gate
decision.  The functions return counters and never raise.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# ---------------------------------------------------------------- Jalali date
def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian -> Jalali (same algorithm as the front-end's toJalali)."""
    g_days_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    jy = 0 if gy <= 1600 else 979
    gy2 = gy - (621 if gy <= 1600 else 1600)
    gy3 = gy2 + 1 if gm > 2 else gy2
    days = (365 * gy2 + (gy3 + 3) // 4 - (gy3 + 99) // 100 + (gy3 + 399) // 400
            - 80 + gd + g_days_m[gm - 1])
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    jm = 1 + days // 31 if days < 186 else 7 + (days - 186) // 30
    jd = 1 + (days % 31 if days < 186 else (days - 186) % 30)
    return jy, jm, jd


def jalali(ts: str) -> tuple[str, str]:
    """'2026-12-21 14:32:10' -> ('1405-10-01', '14:32:10')  (both with ASCII digits)."""
    try:
        dt = datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return "0000-00-00", "00:00:00"
    jy, jm, jd = _gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}-{jm:02d}-{jd:02d}", dt.strftime("%H:%M:%S")


def fdate(iso_date: str) -> str:
    """ASCII jalali date -> Persian digits (used in folder names)."""
    return iso_date.translate(PERSIAN_DIGITS)


# ---------------------------------------------------------------- file naming
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _safe(name: str, fallback: str = "x") -> str:
    n = _BAD.sub("-", str(name or "").strip())
    return n[:80] or fallback


DIR_TEXT = {"entry": "ورود", "exit": "خروج"}


def _event_file_names(ev: dict) -> tuple[str, Path, Path, str]:
    """Return (plate_stem, plate_folder, date_folder, date_stem) for one event.

    Both stems end with the database event id (``_<id>``) when the row has one:
    date+time+direction alone collide for two passes inside the same second,
    and the second copy used to silently overwrite the first in ``by_date``.
    """
    jdate, jtime = jalali(ev.get("ts", ""))
    key = ev.get("plate_key") or "unknown"
    dtext = DIR_TEXT.get(ev.get("direction") or "", "تردد")
    hhmmss = jtime.replace(":", "-")
    eid = ev.get("id")
    try:
        suffix = f"_{int(eid)}" if eid else ""
    except (TypeError, ValueError):
        suffix = f"_{_safe(str(eid))}"
    plate_dir = Path("by_plate") / _safe(key)
    date_dir = Path("by_date") / fdate(jdate)
    stem = f"{fdate(jdate)}_{hhmmss}_{dtext}{suffix}"
    date_stem = f"{jtime.replace(':', '')}_{dtext}_{_safe(key)}{suffix}"
    return stem, plate_dir, date_dir, date_stem


# ---------------------------------------------------------------- core builder
def rebuild(db, frames_dir: Path, archive_root: Path, copy_images: bool = True,
            max_events: int = 20000) -> dict[str, Any]:
    """(Re)build the archive from the database.

    Idempotent: a picture that already exists is not copied again, so running
    this every night (or after an update) is cheap.  Returns counters.
    """
    out = {"ok": True, "events": 0, "images": 0, "copied": 0, "missing": 0,
           "index_xlsx": "", "index_csv": "", "plates": 0, "days": 0}
    try:
        root = Path(archive_root)
        (root / "by_plate").mkdir(parents=True, exist_ok=True)
        (root / "by_date").mkdir(parents=True, exist_ok=True)

        events: list[dict] = list(db.events(limit=max_events))
        # oldest first, so the CSV/XLSX read chronologically
        events.reverse()
        vehicles = {v["plate_key"]: v for v in db.vehicles()}

        rows: list[dict] = []
        seen_plates: set[str] = set()
        seen_days: set[str] = set()

        for ev in events:
            key = ev.get("plate_key") or ""
            jdate, jtime = jalali(ev.get("ts", ""))
            dtext = DIR_TEXT.get(ev.get("direction") or "", "تردد")
            # single source of truth for naming (event id included, so two passes
            # in the same second never overwrite each other)
            p_stem, plate_rel, date_rel, d_stem = _event_file_names(ev)
            plate_dir = root / plate_rel
            date_dir = root / date_rel
            plate_dir.mkdir(parents=True, exist_ok=True)
            date_dir.mkdir(parents=True, exist_ok=True)
            seen_plates.add(key)
            seen_days.add(jdate)

            p_name = f"{p_stem}.jpg"
            d_name = f"{d_stem}.jpg"
            p_dst, d_dst = plate_dir / p_name, date_dir / d_name

            src_name = ev.get("frame") or ev.get("plate_crop") or ""
            src = Path(frames_dir) / Path(str(src_name)).name if src_name else None
            copied_here = False
            if copy_images and src is not None and src.exists():
                for dst in (p_dst, d_dst):
                    if not dst.exists():
                        try:
                            shutil.copy2(src, dst)
                            copied_here = True
                        except Exception:
                            pass
                if copied_here:
                    out["copied"] += 1
            elif src_name and not p_dst.exists():
                out["missing"] += 1

            v = vehicles.get(key) or {}
            rows.append({
                "تاریخ": jdate,
                "ساعت": jtime,
                "پلاک": key,
                "پلاک (نمایش)": ev.get("plate_display") or "",
                "جهت": dtext,
                "وضعیت": {1: "مجاز", 0: "غیرمجاز", 2: "ثبت‌نشده"}.get(ev.get("status"), "—"),
                "نام ساکن": v.get("resident_name") or "",
                "واحد": v.get("unit") or "",
                "مدل خودرو": v.get("make") or "",
                "مدت توقف (دقیقه)": "" if ev.get("duration_minutes") is None else round(float(ev["duration_minutes"]), 1),
                "زمان ورودِ جفت": ev.get("paired_entry_ts") or "",
                "دوربین": ev.get("camera") or "",
                "منبع": {"manual": "دستی", "easy": "ثبت سریع"}.get(ev.get("decision_source"), "خودکار"),
                "اطمینان": "" if ev.get("confidence") is None else round(float(ev["confidence"]), 3),
                "تعداد مشاهده": ev.get("seen_count") or 1,
                "آخرین مشاهده": ev.get("last_seen_ts") or "",
                "دلیل": ev.get("reason") or "",
                "عکس (پوشه پلاک)": str(Path("by_plate") / _safe(key or "unknown") / p_name) if p_dst.exists() else "",
                "عکس (پوشه تاریخ)": str(Path("by_date") / fdate(jdate) / d_name) if d_dst.exists() else "",
                "عکس اصلی": Path(str(src_name)).name if src_name else "",
                "شناسه": ev.get("id"),
            })
            out["events"] += 1
            out["images"] += int(p_dst.exists()) + int(d_dst.exists())

        out["plates"] = len(seen_plates)
        out["days"] = len(seen_days)

        # ---- CSV ----
        csv_path = root / "index.csv"
        if rows:
            with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
        else:
            csv_path.write_text("", encoding="utf-8")
        out["index_csv"] = str(csv_path)

        # ---- XLSX (optional: needs openpyxl) ----
        xlsx_path = root / "index.xlsx"
        if rows:
            try:
                out["index_xlsx"] = _write_xlsx(rows, xlsx_path)
            except Exception as exc:                       # openpyxl missing -> CSV is enough
                out["xlsx_error"] = str(exc)[:200]
        out["latest"] = json.dumps({
            "built_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "events": out["events"], "plates": out["plates"], "days": out["days"],
        }, ensure_ascii=False)
        (root / "latest.json").write_text(out["latest"], encoding="utf-8")
    except Exception as exc:                               # never break the server
        out["ok"] = False
        out["error"] = str(exc)[:300]
    return out


def _write_xlsx(rows: list[dict], path: Path) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "ترددها"
    ws.sheet_view.rightToLeft = True
    headers = list(rows[0].keys())
    ws.append(headers)
    head_fill = PatternFill("solid", fgColor="1F3A5F")
    for i, _h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True, color="FFFFFF", size=11)
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for r in rows:
        ws.append([r[h] for h in headers])
    widths = {"تاریخ": 12, "ساعت": 9, "پلاک": 16, "پلاک (نمایش)": 18, "جهت": 7, "وضعیت": 9,
              "نام ساکن": 18, "واحد": 22, "مدل خودرو": 14, "مدت توقف (دقیقه)": 10,
              "زمان ورودِ جفت": 19, "دوربین": 20, "منبع": 8, "اطمینان": 8,
              "تعداد مشاهده": 9, "آخرین مشاهده": 19, "دلیل": 30, "شناسه": 6}
    for i, h in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(h, 22)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"

    # second sheet: one row per plate with totals
    ws2 = wb.create_sheet("خلاصه پلاک‌ها")
    ws2.sheet_view.rightToLeft = True
    ws2.append(["پلاک", "تعداد رویداد", "ورود", "خروج", "ثبت‌نشده", "غیرمجاز", "آخرین تردد"])
    agg: dict[str, dict] = {}
    for r in rows:
        a = agg.setdefault(r["پلاک"], {"n": 0, "in": 0, "out": 0, "unreg": 0, "denied": 0, "last": ""})
        a["n"] += 1
        if r["جهت"] == "ورود":
            a["in"] += 1
        elif r["جهت"] == "خروج":
            a["out"] += 1
        if r["وضعیت"] == "ثبت‌نشده":
            a["unreg"] += 1
        if r["وضعیت"] == "غیرمجاز":
            a["denied"] += 1
        last = f'{r["تاریخ"]} {r["ساعت"]}'
        if last > a["last"]:
            a["last"] = last
    for key, a in sorted(agg.items(), key=lambda kv: -kv[1]["n"]):
        ws2.append([key, a["n"], a["in"], a["out"], a["unreg"], a["denied"], a["last"]])
    for i in range(1, 8):
        ws2.cell(row=1, column=i).font = Font(bold=True, color="FFFFFF")
        ws2.cell(row=1, column=i).fill = head_fill
    ws2.column_dimensions["A"].width = 18
    for c in "BCDEFG":
        ws2.column_dimensions[c].width = 14

    wb.save(path)
    return str(path)


# ---------------------------------------------------------------- quick lookup
def summary(archive_root: Path) -> dict[str, Any]:
    """Small JSON for the UI: how big is the archive, when was it built."""
    root = Path(archive_root)
    out: dict[str, Any] = {"exists": root.exists(), "plates": [], "days": [],
                           "built_at": "", "events": 0, "images": 0,
                           "index_xlsx": str(root / "index.xlsx"), "index_csv": str(root / "index.csv")}
    try:
        if (root / "latest.json").exists():
            meta = json.loads((root / "latest.json").read_text("utf-8"))
            out["built_at"] = meta.get("built_at", "")
            out["events"] = meta.get("events", 0)
        bp, bd = root / "by_plate", root / "by_date"
        if bp.exists():
            for d in sorted(bp.iterdir()):
                if d.is_dir():
                    n = sum(1 for f in d.glob("*.jpg"))
                    out["plates"].append({"plate": d.name, "images": n})
                    out["images"] += n
        if bd.exists():
            for d in sorted(bd.iterdir()):
                if d.is_dir():
                    out["days"].append({"date": d.name, "images": sum(1 for f in d.glob("*.jpg"))})
    except Exception:
        pass
    return out
