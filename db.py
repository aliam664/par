"""
db.py — SQLite persistence layer.

Design notes
  * One plate = one row in `vehicles`, unique on the normalised `plate_key`.
  * Authorisation lives in `permits` (a vehicle can have several permits over
    time) and a soft block flag on the vehicle, so "registered but not allowed"
    and "not registered at all" are genuinely different states.
  * `access_events` is append-only: every decision (automated or manual) is
    recorded with the frame path, confidence and reason.
  * `unregistered_readings` stores reads that matched nothing, so a resident
    can later claim a plate and an admin can promote it to a vehicle.
  * Photos are kept as files on disk under data/photos; the DB stores the
    relative path only. Nothing here is exposed to the browser without an
    explicit role check (see server.py).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "data" / "parking.db"

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS residents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT NOT NULL,
    unit        TEXT NOT NULL,
    phone       TEXT,
    role        TEXT NOT NULL DEFAULT 'resident',   -- resident | tenant | staff | guest
    active      INTEGER NOT NULL DEFAULT 1,
    photo       TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS vehicles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    resident_id INTEGER REFERENCES residents(id) ON DELETE SET NULL,
    plate_key   TEXT NOT NULL UNIQUE,        -- 28-ی-689-23
    plate_display TEXT NOT NULL,             -- ۲۸ ی ۶۸۹ - ۲۳
    make        TEXT,
    color       TEXT,
    plate_type  TEXT DEFAULT 'شخصی',
    blocked     INTEGER NOT NULL DEFAULT 0,
    block_reason TEXT,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS permits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id  INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'ساکن',  -- ساکن | مهمان | خدماتی | موقت
    valid_from  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    valid_to    TEXT,                          -- NULL = open ended
    max_entries INTEGER,                       -- NULL = unlimited
    entries_used INTEGER NOT NULL DEFAULT 0,
    allowed     INTEGER NOT NULL DEFAULT 1,    -- admin can suspend a permit
    note        TEXT
);

CREATE TABLE IF NOT EXISTS access_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    plate_key   TEXT,
    plate_display TEXT,
    direction   TEXT,                -- entry | exit
    status      INTEGER,             -- 1 allowed | 0 not allowed | 2 unregistered | NULL manual
    decision_source TEXT DEFAULT 'auto',   -- auto | manual
    reason      TEXT,
    confidence  REAL,
    vehicle_id  INTEGER,
    resident_id INTEGER,
    camera      TEXT,
    camera_id   INTEGER,
    frame       TEXT,                -- snapshot file name
    plate_crop  TEXT,
    duration_minutes REAL,          -- filled on exit (minutes since the paired entry)
    paired_entry_ts TEXT,           -- exact ts of the entry this exit closes (v1.9.0)
    seen_count  INTEGER NOT NULL DEFAULT 1,   -- how many sightings this one presence had
    last_seen_ts TEXT               -- last time the car was still seen in front of the camera
);

CREATE TABLE IF NOT EXISTS unregistered_readings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    plate_key   TEXT NOT NULL,
    plate_display TEXT,
    confidence  REAL,
    frame       TEXT,
    camera      TEXT,
    resolved    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cameras (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    type        TEXT NOT NULL DEFAULT 'rtsp',    -- rtsp | http | mjpeg | file | webcam
    url         TEXT,
    direction   TEXT NOT NULL DEFAULT 'entry',   -- entry | exit | both
    enabled     INTEGER NOT NULL DEFAULT 1,
    interval_s  REAL NOT NULL DEFAULT 1.0,       -- seconds between recognition attempts
    cooldown_s  REAL NOT NULL DEFAULT 6.0,       -- pause after a committed decision
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_residents_name_unit ON residents(full_name, unit);
CREATE INDEX IF NOT EXISTS idx_events_ts ON access_events(ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_plate ON access_events(plate_key);
CREATE INDEX IF NOT EXISTS idx_events_status ON access_events(status);
"""

STATUS_ALLOWED = 1
STATUS_DENIED = 0
STATUS_UNREGISTERED = 2

STATUS_TEXT = {
    STATUS_ALLOWED: "مجاز",
    STATUS_DENIED: "غیرمجاز",
    STATUS_UNREGISTERED: "ثبت‌نشده",
}

_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _norm_plate(s: Any) -> str:
    """Normalise a plate or a search query: Latin digits, no separators."""
    t = str(s or "").translate(_DIGIT_MAP)
    t = t.replace("ي", "ی").replace("ك", "ک").replace("أ", "ا").replace("إ", "ا")
    return "".join(ch for ch in t.lower() if ch.isalnum())

DEFAULT_SETTINGS = {
    "site_name": "پارکینگ مجتمع",
    "capacity": "40",
    "retention_days": "30",
    "sound_enabled": "1",
    "sound_volume": "0.8",
    "guest_auto_allow": "0",
    "min_agree": "2",
    "min_score": "0.62",
    "camera_min_conf": "0.55",
    "dedupe_seconds": "20",
    "min_turnaround_seconds": "8",
    # v1.16.0 — اتصال راهبند (بوم خودکار پس از پلاک مجاز؛ barrier.py)
    "barrier_enabled": "0",
    "barriers_json": "[]",
    "barrier_pulse_ms": "700",
    "barrier_close_delay_s": "10",
    "barrier_travel_timeout_s": "25",
    # recognition speed profile: fast | balanced | accurate  (see lpr_core.SPEED_PROFILES)
    "speed_profile": "fast",
    # recognition engine: yolo11 (our original) | yolo26 (second engine, see lpr_v26.py)
    "engine": "yolo11",
    # v1.9.0 — how long one car standing in front of a camera counts as ONE presence
    # (same plate + same direction inside this window = no new event, only seen_count++)
    "presence_seconds": "300",
    # the camera must lose the car for this long before a direction flip is accepted
    "absence_seconds": "20",
    # ---- v1.9.2 — the verdict "hold": how long the result of one car stays on
    # screen before the next car is looked for (so the guard can read the name,
    # the picture and the confidence). Everything below is editable in settings.
    "hold_seconds": "6",             # 0 = instant (old behaviour)
    "show_owner_photo": "1",         # show the registered owner's photo on the verdict
    "show_car_photo": "1",           # show the snapshot of the car that was just read
    "show_confidence": "1",          # show the recognition confidence on the verdict
    "show_plate_card": "1",          # show the big graphic plate card
    "hold_skip_on_new_plate": "1",   # a clearly different plate cuts the hold short
    # how many identical frames confirm a plate (voter window); 12 = old value
    "vote_window": "12",
    # selected sound per state (1 allowed, 0 denied, 2 unregistered)
    "sound_1": "confirm_chime.wav",
    "sound_0": "denied_low.wav",
    "sound_2": "warn_triple.wav",
    # is the denied/blocked state audible at all? (project rule: silent by default)
    "sound_0_muted": "1",
    # custom user sounds: JSON list [{id,label,file,state}]
    "custom_sounds": "[]",
}


class DB:
    def __init__(self, path: str | Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    @contextmanager
    def conn(self):
        # the whole data/ folder can be removed while the server is running
        # (cleanup scripts, antivirus, the user emptying it) — reopen it instead of 500-ing
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        # timeout=10 alone is not enough: without busy_timeout a concurrent
        # writer can still surface "database is locked" immediately under WAL.
        c.execute("PRAGMA busy_timeout=5000")
        try:
            # self-heal: if the database file was deleted/replaced while the server
            # was running, recreate the schema (and the demo fixtures) instead of
            # failing with "no such table".
            heal = not c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vehicles'").fetchone()
            if heal:
                self._schema(c)
                c.commit()
            yield c
            c.commit()
        finally:
            c.close()
        # NOTE: seeding opens its own connections, so it must run *after* this
        # connection is closed — calling it while a write lock is held deadlocks.
        if heal:
            self._seed_quietly()

    def _schema(self, c: sqlite3.Connection):
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?,?)", (k, v))
        cols = {r["name"] for r in c.execute("PRAGMA table_info(access_events)")}
        if cols and "camera_id" not in cols:
            c.execute("ALTER TABLE access_events ADD COLUMN camera_id INTEGER")
        # v1.9.0: presence tracking columns (safe to add on an existing database)
        for col, ddl in (("paired_entry_ts", "TEXT"),
                         ("seen_count", "INTEGER NOT NULL DEFAULT 1"),
                         ("last_seen_ts", "TEXT")):
            if cols and col not in cols:
                c.execute(f"ALTER TABLE access_events ADD COLUMN {col} {ddl}")
        if cols and "last_seen_ts" not in cols:
            c.execute("UPDATE access_events SET last_seen_ts = ts WHERE last_seen_ts IS NULL")

    def _seed_quietly(self):
        try:
            seed_demo(self)
        except Exception:
            pass

    def _init(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=5000")
        try:
            self._schema(c)
            c.commit()
        finally:
            c.close()
        # only seed a database that has never been populated
        if not self.vehicles():
            self._seed_quietly()

    # ------------------------------ settings ----------------------------- #
    def heal_settings(self) -> dict[str, str]:
        """Settings written before v1.4.0 were stored unvalidated (e.g. capacity=-5).
        Clamp/normalise them once at startup so the UI never loads nonsense."""
        nums = {"capacity": (1, 5000, int), "retention_days": (0, 3650, int), "min_agree": (1, 6, int),
                "dedupe_seconds": (0, 600, int), "min_turnaround_seconds": (0, 600, int),
                "presence_seconds": (0, 3600, int), "absence_seconds": (0, 300, int),
                "hold_seconds": (0, 120, int), "vote_window": (4, 30, int),
                "barrier_pulse_ms": (150, 3000, int), "barrier_close_delay_s": (0, 300, int),
                "barrier_travel_timeout_s": (5, 120, int)}
        floats = {"min_score": (0.2, 0.99), "camera_min_conf": (0.2, 0.99), "sound_volume": (0.0, 1.0)}
        bools = ("sound_enabled", "guest_auto_allow", "show_owner_photo", "show_car_photo",
                 "show_confidence", "show_plate_card", "hold_skip_on_new_plate", "barrier_enabled")
        cur = self.settings()
        fixed: dict[str, str] = {}
        for k, (lo, hi, cast) in nums.items():
            if k not in cur:
                continue
            try:
                v = max(lo, min(hi, cast(float(str(cur[k]).strip()))))
            except Exception:
                v = DEFAULT_SETTINGS.get(k)
            if v is not None and str(v) != str(cur[k]):
                fixed[k] = str(v)
        for k, (lo, hi) in floats.items():
            if k not in cur:
                continue
            try:
                old_num = float(str(cur[k]).strip())
                v = max(lo, min(hi, old_num))
                changed = abs(v - old_num) > 1e-9
            except Exception:
                v = DEFAULT_SETTINGS.get(k)
                changed = v is not None
            if changed and v is not None:
                fixed[k] = str(v)
        for k in bools:
            if k in cur and str(cur[k]).strip() not in ("0", "1"):
                fixed[k] = "1" if str(cur[k]).strip().lower() in ("true", "yes", "on") else "0"
        if "speed_profile" in cur and cur["speed_profile"] not in ("fast", "balanced", "accurate"):
            fixed["speed_profile"] = "fast"
        if "engine" in cur and cur["engine"] not in ("yolo11", "yolo26"):
            fixed["engine"] = "yolo11"
        if "barriers_json" in cur:
            try:
                json.loads(cur["barriers_json"] or "[]")
            except Exception:
                fixed["barriers_json"] = "[]"
        if fixed:
            with self.conn() as c:
                for k, v in fixed.items():
                    c.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        return fixed

    def settings(self) -> dict[str, str]:
        with self.conn() as c:
            return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}

    def set_setting(self, key: str, value: str):
        with self.conn() as c:
            c.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------ residents ---------------------------- #
    def add_resident(self, full_name: str, unit: str, phone: str = "", role: str = "resident",
                     photo: str | None = None, note: str = "") -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO residents(full_name, unit, phone, role, photo, note) VALUES (?,?,?,?,?,?)",
                (full_name.strip(), unit.strip(), phone.strip(), role, photo, note))
            return int(cur.lastrowid)

    def update_resident(self, rid: int, **fields):
        allowed = {"full_name", "unit", "phone", "role", "active", "photo", "note"}
        items = {k: v for k, v in fields.items() if k in allowed}
        if not items:
            return
        set_sql = ", ".join(f"{k}=?" for k in items)
        with self.conn() as c:
            c.execute(f"UPDATE residents SET {set_sql} WHERE id=?", (*items.values(), rid))

    def delete_resident(self, rid: int):
        """Delete a resident and detach (not delete) their vehicles, so the plate history stays."""
        with self.conn() as c:
            c.execute("UPDATE vehicles SET resident_id=NULL WHERE resident_id=?", (rid,))
            c.execute("DELETE FROM residents WHERE id=?", (rid,))

    def residents(self) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("""
                SELECT r.*, (SELECT COUNT(*) FROM vehicles v WHERE v.resident_id = r.id) AS vehicle_count
                FROM residents r ORDER BY r.unit, r.full_name""").fetchall()
            return [dict(r) for r in rows]

    def resident(self, rid: int) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM residents WHERE id=?", (rid,)).fetchone()
            return dict(r) if r else None

    # ------------------------------ vehicles ----------------------------- #
    def add_vehicle(self, resident_id: int | None, plate_key: str, plate_display: str,
                    make: str = "", color: str = "", plate_type: str = "شخصی") -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO vehicles(resident_id, plate_key, plate_display, make, color, plate_type)"
                " VALUES (?,?,?,?,?,?)",
                (resident_id, plate_key, plate_display, make, color, plate_type))
            return int(cur.lastrowid)

    def update_vehicle(self, vid: int, **fields):
        allowed = {"resident_id", "plate_key", "plate_display", "make", "color",
                   "plate_type", "blocked", "block_reason", "active"}
        items = {k: v for k, v in fields.items() if k in allowed}
        if not items:
            return
        set_sql = ", ".join(f"{k}=?" for k in items)
        with self.conn() as c:
            c.execute(f"UPDATE vehicles SET {set_sql} WHERE id=?", (*items.values(), vid))

    def permit(self, pid: int) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM permits WHERE id=?", (pid,)).fetchone()
            return dict(r) if r else None

    def delete_vehicle(self, vid: int):
        with self.conn() as c:
            c.execute("DELETE FROM permits WHERE vehicle_id=?", (vid,))
            c.execute("DELETE FROM vehicles WHERE id=?", (vid,))

    def vehicle_by_key(self, plate_key: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM vehicles WHERE plate_key=?", (plate_key,)).fetchone()
            return dict(r) if r else None

    def vehicles(self) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("""
                SELECT v.*, r.full_name AS resident_name, r.unit AS unit, r.photo AS resident_photo,
                       r.phone AS resident_phone, r.role AS resident_role,
                       (SELECT COUNT(*) FROM permits p WHERE p.vehicle_id=v.id AND p.allowed=1
                          AND (p.valid_to IS NULL OR p.valid_to >= datetime('now','localtime'))) AS active_permits
                FROM vehicles v LEFT JOIN residents r ON r.id = v.resident_id
                ORDER BY r.unit, v.plate_key""").fetchall()
            return [dict(r) for r in rows]

    def vehicle(self, vid: int) -> dict | None:
        """One vehicle with its resident + count of *currently valid* permits.

        (v1.7.0: there used to be two definitions of this method; the second one
        silently shadowed the first, so `active_permits` and the resident photo
        were never both returned.)
        """
        with self.conn() as c:
            r = c.execute("""SELECT v.*, r.full_name AS resident_name, r.unit AS unit,
                                    r.photo AS resident_photo, r.phone AS resident_phone,
                                    (SELECT COUNT(*) FROM permits p WHERE p.vehicle_id=v.id AND p.allowed=1
                                       AND (p.valid_to IS NULL OR p.valid_to >= datetime('now','localtime'))) AS active_permits
                             FROM vehicles v LEFT JOIN residents r ON r.id=v.resident_id
                             WHERE v.id=?""", (vid,)).fetchone()
            return dict(r) if r else None

    # ------------------------------- permits ----------------------------- #
    def add_permit(self, vehicle_id: int, kind: str = "ساکن", valid_to: str | None = None,
                   max_entries: int | None = None, note: str = "", allowed: int = 1) -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO permits(vehicle_id, kind, valid_to, max_entries, note, allowed) VALUES (?,?,?,?,?,?)",
                (vehicle_id, kind, valid_to, max_entries, note, int(allowed)))
            return int(cur.lastrowid)

    def permits(self, vehicle_id: int | None = None) -> list[dict]:
        q = "SELECT * FROM permits"
        args: tuple = ()
        if vehicle_id is not None:
            q += " WHERE vehicle_id=?"
            args = (vehicle_id,)
        q += " ORDER BY id DESC"
        with self.conn() as c:
            return [dict(r) for r in c.execute(q, args)]

    def set_permit(self, pid: int, **fields):
        allowed = {"kind", "valid_from", "valid_to", "max_entries", "allowed", "note"}
        items = {k: v for k, v in fields.items() if k in allowed}
        if not items:
            return
        set_sql = ", ".join(f"{k}=?" for k in items)
        with self.conn() as c:
            c.execute(f"UPDATE permits SET {set_sql} WHERE id=?", (*items.values(), pid))

    def delete_permit(self, pid: int):
        with self.conn() as c:
            c.execute("DELETE FROM permits WHERE id=?", (pid,))

    # ------------------------------- cameras ----------------------------- #
    def add_camera(self, name: str, type_: str = "rtsp", url: str = "", direction: str = "entry",
                   enabled: int = 1, interval_s: float = 1.0, cooldown_s: float = 6.0,
                   note: str = "") -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO cameras(name, type, url, direction, enabled, interval_s, cooldown_s, note)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (name.strip(), type_, url.strip(), direction, int(enabled), float(interval_s),
                 float(cooldown_s), note))
            return int(cur.lastrowid)

    def update_camera(self, cid: int, **fields):
        allowed = {"name", "type", "url", "direction", "enabled", "interval_s", "cooldown_s", "note"}
        items = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not items:
            return
        set_sql = ", ".join(f"{k}=?" for k in items)
        with self.conn() as c:
            c.execute(f"UPDATE cameras SET {set_sql} WHERE id=?", (*items.values(), cid))

    def remove_camera(self, cid: int):
        with self.conn() as c:
            c.execute("DELETE FROM cameras WHERE id=?", (cid,))

    def camera(self, cid: int) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone()
            return dict(r) if r else None

    def cameras(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM cameras ORDER BY id")]

    def reset_session(self, session: str):
        """Drop the per-session vote buffer (kept in memory by the server)."""
        fn = getattr(self, "_session_reset_hook", None)
        if callable(fn):
            fn(session)

    # ------------------------------- events ------------------------------ #
    def log_event(self, **kw) -> int:
        allowed = {"plate_key", "plate_display", "direction", "status", "decision_source",
                   "reason", "confidence", "vehicle_id", "resident_id", "camera", "camera_id",
                   "frame", "plate_crop", "duration_minutes", "paired_entry_ts", "ts"}
        items = {k: v for k, v in kw.items() if k in allowed}
        cols = ", ".join(items)
        qs = ", ".join("?" for _ in items)
        with self.conn() as c:
            cur = c.execute(f"INSERT INTO access_events({cols}) VALUES ({qs})", tuple(items.values()))
            return int(cur.lastrowid)

    def touch_event(self, event_id: int, seen_ts: str) -> None:
        """One more sighting of the *same presence*: bump the counter and remember
        when the car was last seen. No new event row is created (v1.9.0)."""
        with self.conn() as c:
            c.execute("UPDATE access_events SET seen_count = COALESCE(seen_count, 1) + 1, "
                      "last_seen_ts = ? WHERE id = ?", (seen_ts, event_id))

    def events(self, limit: int = 100, status: int | None = None, plate: str | None = None,
               since: str | None = None, direction: str | None = None,
               after_id: int | None = None) -> list[dict]:
        """Event list, newest first.

        v1.24.0: `plate` is a *normalised partial* search (Persian/Latin digits,
        without dashes/spaces) and every row is enriched with the owner, unit and
        current permit status so the history search can show them.
        """
        q = "SELECT * FROM access_events WHERE 1=1"
        args: list[Any] = []
        if after_id:
            q += " AND id > ?"
            args.append(int(after_id))
        if status is not None:
            q += " AND status=?"
            args.append(status)
        if since:
            q += " AND ts >= ?"
            args.append(since)
        if direction:
            q += " AND direction=?"
            args.append(direction)
        q += " ORDER BY id DESC"
        needle = _norm_plate(plate) if plate else ""
        if needle:
            q += " LIMIT 20000"
        else:
            q += " LIMIT ?"
            args.append(limit)
        with self.conn() as c:
            rows = [dict(r) for r in c.execute(q, args)]
            if needle:
                def _hit(v):
                    n = _norm_plate(v)
                    return needle in n or needle in "".join(ch for ch in n if ch.isdigit())
                rows = [r for r in rows
                        if _hit(r.get("plate_key") or "") or _hit(r.get("plate_display") or "")]
                rows = rows[:limit]
            return self._enrich_events(c, rows)

    def _enrich_events(self, c, rows: list[dict]) -> list[dict]:
        """Attach owner name, unit, plate type and current permit state."""
        keys = {r.get("plate_key") for r in rows if r.get("plate_key")}
        if not keys:
            return rows
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        info: dict[str, dict] = {}
        for k in keys:
            v = c.execute(
                "SELECT v.id, v.resident_id, v.plate_type, v.blocked, v.block_reason, "
                "v.make, v.color, "
                "r.full_name, r.unit, r.photo, r.phone FROM vehicles v "
                "LEFT JOIN residents r ON r.id = v.resident_id WHERE v.plate_key=?",
                (k,)).fetchone()
            if not v:
                info[k] = {"owner_name": "", "unit": "", "plate_type": "", "make": "", "color": "",
                           "permit_status": "ثبت‌نشده", "permit_kind": "",
                           "resident_photo": "", "owner_phone": "", "blocked": 0}
                continue
            d = dict(v)
            ps, pk = "", ""
            if d.get("blocked"):
                ps = "مسدود"
            else:
                perms = [dict(x) for x in c.execute(
                    "SELECT kind, valid_from, valid_to, max_entries, entries_used, allowed "
                    "FROM permits WHERE vehicle_id=? ORDER BY id DESC", (d["id"],))]
                active = None
                for p in perms:
                    if not p.get("allowed"):
                        continue
                    vt = p.get("valid_to")
                    if vt and str(vt) < now:
                        continue
                    me = p.get("max_entries")
                    if me is not None and int(p.get("entries_used") or 0) >= int(me):
                        continue
                    active = p
                    break
                if active:
                    ps, pk = "فعال", active.get("kind") or ""
                elif perms:
                    ps = "منقضی" if any(x.get("allowed") for x in perms) else "غیرفعال"
                else:
                    ps = "بدون مجوز"
            info[k] = {"owner_name": d.get("full_name") or "", "unit": d.get("unit") or "",
                       "plate_type": d.get("plate_type") or "",
                       "make": d.get("make") or "", "color": d.get("color") or "",
                       "permit_status": ps,
                       "permit_kind": pk, "resident_photo": d.get("photo") or "",
                       "owner_phone": d.get("phone") or "",
                       "blocked": int(d.get("blocked") or 0)}
        for r in rows:
            for kk, vv in (info.get(r.get("plate_key")) or {}).items():
                r[kk] = vv
        return rows

    def last_event(self, plate_key: str, status: int | None = None) -> dict | None:
        """Most recent logged event for a plate.

        `status=1` restricts the lookup to *allowed* events: those are the only
        ones that tell us whether the car is currently inside the garage.
        """
        q = "SELECT * FROM access_events WHERE plate_key=? AND status IS NOT NULL"
        args: list[Any] = [plate_key]
        if status is not None:
            q += " AND status=?"
            args.append(status)
        q += " ORDER BY id DESC LIMIT 1"
        with self.conn() as c:
            r = c.execute(q, tuple(args)).fetchone()
            return dict(r) if r else None

    def inside_now(self) -> list[dict]:
        """Vehicles whose last *allowed* event is an entry.

        Denied (status 0) and unregistered (status 2) readings never change the
        in/out state: a rejected car was not let in, and a refused exit does not
        mean the car has left. Only `status=1` opens the gate.
        """
        with self.conn() as c:
            rows = c.execute("""
                SELECT e.*
                FROM access_events e
                JOIN (SELECT plate_key, MAX(id) AS mid FROM access_events
                      WHERE plate_key IS NOT NULL AND status=1 GROUP BY plate_key) m
                  ON m.mid = e.id
                WHERE e.direction='entry'
                ORDER BY e.ts DESC""").fetchall()
            return [dict(r) for r in rows]

    def stats(self) -> dict:
        today = datetime.now().strftime("%Y-%m-%d")
        with self.conn() as c:
            one = lambda q, a=(): c.execute(q, a).fetchone()[0]
            return {
                "today_total": one("SELECT COUNT(*) FROM access_events WHERE date(ts)=?", (today,)),
                "today_allowed": one("SELECT COUNT(*) FROM access_events WHERE date(ts)=? AND status=1", (today,)),
                "today_denied": one("SELECT COUNT(*) FROM access_events WHERE date(ts)=? AND status=0", (today,)),
                "today_unregistered": one("SELECT COUNT(*) FROM access_events WHERE date(ts)=? AND status=2", (today,)),
                "inside": len(self.inside_now()),
                "vehicles": one("SELECT COUNT(*) FROM vehicles WHERE active=1"),
                "residents": one("SELECT COUNT(*) FROM residents WHERE active=1"),
                "open_unregistered": one("SELECT COUNT(*) FROM unregistered_readings WHERE resolved=0"),
            }

    # -------------------------- unregistered ---------------------------- #
    def log_unregistered(self, plate_key: str, plate_display: str, confidence: float,
                         frame: str | None, camera: str | None = None):
        with self.conn() as c:
            c.execute("""INSERT INTO unregistered_readings(plate_key, plate_display, confidence, frame, camera)
                         VALUES (?,?,?,?,?)""", (plate_key, plate_display, confidence, frame, camera))

    def frame_refs(self) -> set:
        """نام فایل همهٔ فریم‌های ارجاع‌شده (رویدادها + خوانش‌های ثبت‌نشده).

        فقط ستون‌های frame/plate_crop خوانده می‌شوند — برای purge یتیم‌ها تا
        ده‌ها هزار ردیف کامل (با عکس و متن) بیهوده در حافظه بار نشود (v1.16.0).
        """
        out: set = set()
        with self.conn() as c:
            for tbl, col in (("access_events", "frame"), ("access_events", "plate_crop"),
                             ("unregistered_readings", "frame")):
                try:
                    for (v,) in c.execute(
                            f"SELECT {col} FROM {tbl} WHERE {col} IS NOT NULL AND {col} != ''"):
                        if v:
                            out.add(str(v).replace("\\", "/").split("/")[-1])
                except Exception:
                    continue
        return out

    def unregistered(self, only_open: bool = True) -> list[dict]:
        q = "SELECT * FROM unregistered_readings"
        if only_open:
            q += " WHERE resolved=0"
        q += " ORDER BY id DESC LIMIT 200"
        with self.conn() as c:
            return [dict(r) for r in c.execute(q)]

    def resolve_unregistered(self, uid: int):
        with self.conn() as c:
            c.execute("UPDATE unregistered_readings SET resolved=1 WHERE id=?", (uid,))

    # --------------------------- housekeeping --------------------------- #
    def purge_old_frames(self, retention_days: int, frames_dir: Path) -> int:
        """Drop snapshot files (and their DB references) older than N days."""
        cutoff = (datetime.now() - timedelta(days=retention_days)).strftime("%Y-%m-%d %H:%M:%S")
        removed = 0
        with self.conn() as c:
            for table, col in (("access_events", "frame"), ("access_events", "plate_crop"),
                               ("unregistered_readings", "frame")):
                rows = c.execute(
                    f"SELECT id, {col} AS f FROM {table} WHERE ts < ? AND {col} IS NOT NULL",
                    (cutoff,)).fetchall()
                for r in rows:
                    # stored values are bare file names today, but older rows may
                    # carry a "frames/<name>" prefix (with either separator).
                    # Keep only the final component so the path can never escape
                    # the frames directory.
                    raw = str(r["f"]).replace("\\", "/")
                    fname = raw.rsplit("/", 1)[-1].strip()
                    if fname in ("", ".", ".."):
                        c.execute(f"UPDATE {table} SET {col}=NULL WHERE id=?", (r["id"],))
                        continue
                    p = frames_dir / fname
                    if p.exists():
                        p.unlink(missing_ok=True)
                        removed += 1
                    c.execute(f"UPDATE {table} SET {col}=NULL WHERE id=?", (r["id"],))
        return removed


def seed_demo(db: DB) -> None:
    """Demo data: one registered allowed resident, one blocked, plus history."""
    if db.vehicles():
        return
    r1 = db.add_resident("علی رضایی", "واحد ۳ - طبقه اول", "09120000001", "resident")
    r2 = db.add_resident("مریم احمدی", "واحد ۷ - طبقه دوم", "09120000002", "resident")
    r3 = db.add_resident("حسین کریمی", "واحد ۱۲ - طبقه سوم", "09120000003", "tenant")
    v1 = db.add_vehicle(r1, "28-ی-689-23", "۲۸ ی ۶۸۹ - ۲۳", "پژو 207", "سفید")
    v2 = db.add_vehicle(r2, "66-ل-483-13", "۶۶ ل ۴۸۳ - ۱۳", "سایپا تیبا", "سفید")
    v3 = db.add_vehicle(r3, "12-د-674-13", "۱۲ د ۶۷۴ - ۱۳", "تویوتا", "مشکی")
    db.add_permit(v1, "ساکن")
    db.add_permit(v2, "ساکن")
    db.add_permit(v3, "موقت", valid_to=(datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
                  note="مهلت تمدید گذشته")
    db.update_vehicle(v3, blocked=1, block_reason="جریمه پرداخت‌نشده / بدهی شارژ")
    if not db.cameras():
        db.add_camera("دوربین ورودی", "rtsp", "rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101",
                      "entry", enabled=0, note="نمونه — آدرس واقعی دوربین خود را جایگزین کنید")
        db.add_camera("دوربین خروجی", "rtsp", "rtsp://192.168.1.65:554/stream1",
                      "exit", enabled=0, note="نمونه")
