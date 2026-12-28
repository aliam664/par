"""Read-only vehicle/resident traffic statistics for the full dashboard.

The access log remains the only source of truth.  This module deliberately does
not migrate or rewrite any existing table: it reads events in small keyset
batches, builds statistics in memory, and returns safe photo references for the
new vehicle statistics view.

Definitions used by the API:
  * visit       -> one allowed ``entry`` event (the access engine de-duplicates
                   repeated sightings before writing the event).
  * pass        -> any allowed entry/exit event.
  * unique/day  -> distinct vehicles with an allowed entry on that day.
  * denied and unregistered events are reported separately and never contribute
    to the resident/vehicle traffic ranking.
"""
from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote


_STATUS_TEXT = {1: "مجاز", 0: "غیرمجاز", 2: "ثبت‌نشده"}
_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_CHUNK_SIZE = 2000
_MAX_RANGE_DAYS = 3660


def _text(value: Any) -> str:
    """Normalize user/search text without losing Persian letters."""
    raw = str(value or "").translate(_DIGITS)
    raw = raw.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
    return " ".join(raw.casefold().split())


def _compact(value: Any) -> str:
    """Compact representation used for plates and unit/block searches."""
    return "".join(ch for ch in _text(value) if ch.isalnum())


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _identity(event: Dict[str, Any]) -> str:
    """Stable identity for grouping an event, including legacy rows."""
    if event.get("vehicle_id") is not None:
        return "v:" + str(event["vehicle_id"])
    key = _compact(event.get("plate_key") or event.get("plate_display"))
    if key:
        return "p:" + key
    return "e:" + str(event.get("id") or "unknown")


def _percentile(values: List[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lo = int(math.floor(position))
    hi = int(math.ceil(position))
    if lo == hi:
        return ordered[lo]
    weight = position - lo
    return ordered[lo] * (1 - weight) + ordered[hi] * weight


def _duration_stats(values: List[float]) -> Dict[str, Any]:
    clean = [float(v) for v in values if v is not None and float(v) >= 0]
    return {
        "completed_visits": len(clean),
        "average_duration": round(sum(clean) / len(clean), 2) if clean else None,
        "median_duration": round(_percentile(clean, 0.50), 2) if clean else None,
        "p90_duration": round(_percentile(clean, 0.90), 2) if clean else None,
    }


def _day(value: Any) -> Optional[str]:
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return None


def _parse_day(value: Optional[str], default, end: bool = False):
    if value is None or not str(value).strip():
        return default
    raw = str(value).strip().replace("T", " ")
    try:
        if len(raw) == 10:
            return datetime.strptime(raw, "%Y-%m-%d").date()
        return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S").date()
    except (TypeError, ValueError):
        raise ValueError("تاریخ باید به شكل YYYY-MM-DD باشد")


def _range(start: Optional[str], end: Optional[str]) -> Tuple[Any, Any, str, str]:
    today = datetime.now().date()
    end_day = _parse_day(end, today, end=True)
    start_day = _parse_day(start, end_day - timedelta(days=29))
    if start_day > end_day:
        raise ValueError("تاریخ شروع باید پیش از تاریخ پایان باشد")
    if (end_day - start_day).days > _MAX_RANGE_DAYS:
        raise ValueError("بازهٔ انتخابی بیش از حد بزرگ است")
    start_ts = start_day.strftime("%Y-%m-%d 00:00:00")
    end_ts = end_day.strftime("%Y-%m-%d 23:59:59")
    return start_day, end_day, start_ts, end_ts


def _matches(
    event: Dict[str, Any],
    q: str = "",
    resident_id: Optional[int] = None,
    vehicle_id: Optional[int] = None,
    plate_key: Optional[str] = None,
    unit: str = "",
) -> bool:
    if resident_id is not None and event.get("resident_id") != resident_id:
        return False
    if vehicle_id is not None and event.get("vehicle_id") != vehicle_id:
        return False
    if plate_key:
        wanted = _compact(plate_key)
        candidates = (_compact(event.get("plate_key")), _compact(event.get("plate_display")))
        if wanted not in candidates:
            return False
    if unit and _text(unit) not in _text(event.get("unit")):
        return False
    if q:
        wanted = _text(q)
        compact = _compact(q)
        fields = (
            event.get("resident_name"), event.get("unit"), event.get("plate_key"),
            event.get("plate_display"), event.get("make"), event.get("color"),
        )
        found = False
        for field in fields:
            if not field:
                continue
            normal = _text(field)
            if wanted in normal or (compact and compact in _compact(field)):
                found = True
                break
        if not found:
            return False
    return True


class VehicleStatsService:
    """Read-only statistics service shared by the two new API endpoints."""

    def __init__(self, db, frames_dir: Optional[Path] = None):
        self.db = db
        self.frames_dir = Path(frames_dir) if frames_dir is not None else None

    @staticmethod
    def _maps(connection) -> Tuple[Dict[int, Dict[str, Any]], Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        residents = {}
        vehicles_by_id = {}
        vehicles_by_plate = {}
        for row in connection.execute("SELECT * FROM residents"):
            item = dict(row)
            residents[int(item["id"])] = item
        for row in connection.execute("SELECT * FROM vehicles"):
            item = dict(row)
            vehicles_by_id[int(item["id"])] = item
            if item.get("plate_key"):
                vehicles_by_plate[str(item["plate_key"])] = item
        return residents, vehicles_by_id, vehicles_by_plate

    @staticmethod
    def _enrich(
        row,
        residents: Dict[int, Dict[str, Any]],
        vehicles_by_id: Dict[int, Dict[str, Any]],
        vehicles_by_plate: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        event = dict(row)
        vehicle = vehicles_by_id.get(_as_int(event.get("vehicle_id")))
        if vehicle is None:
            vehicle = vehicles_by_plate.get(str(event.get("plate_key") or ""))
        resident_id = _as_int(event.get("resident_id"))
        resident = residents.get(resident_id)
        if resident is None and vehicle is not None:
            resident_id = _as_int(vehicle.get("resident_id"))
            resident = residents.get(resident_id)
        vehicle_id = int(vehicle["id"]) if vehicle is not None else _as_int(event.get("vehicle_id"))
        plate_key = event.get("plate_key") or (vehicle or {}).get("plate_key")
        event.update({
            "vehicle_id": vehicle_id,
            "resident_id": resident_id if resident is not None else None,
            "resident_name": (resident or {}).get("full_name"),
            "unit": (resident or {}).get("unit"),
            "resident_role": (resident or {}).get("role"),
            "plate_key": plate_key,
            "plate_display": event.get("plate_display") or (vehicle or {}).get("plate_display") or plate_key,
            "make": (vehicle or {}).get("make"),
            "color": (vehicle or {}).get("color"),
        })
        event["identity"] = _identity(event)
        return event

    @staticmethod
    def _iter_events(connection, start_ts: Optional[str], end_ts: str) -> Iterable[Any]:
        """Keyset pagination avoids loading a large access log in one query."""
        last_id = 0
        while True:
            sql = "SELECT * FROM access_events WHERE id > ? AND ts <= ?"
            params: List[Any] = [last_id, end_ts]
            if start_ts is not None:
                sql += " AND ts >= ?"
                params.append(start_ts)
            sql += " ORDER BY id ASC LIMIT ?"
            params.append(_CHUNK_SIZE)
            rows = connection.execute(sql, params).fetchall()
            if not rows:
                return
            for row in rows:
                yield row
            last_id = int(rows[-1]["id"])
            if len(rows) < _CHUNK_SIZE:
                return

    def _photo(self, event: Dict[str, Any], kind: str) -> Optional[Dict[str, Any]]:
        raw_name = event.get("frame") if kind == "frame" else event.get("plate_crop")
        if not raw_name:
            return None
        # DB values have historically contained both bare names and frames/<name>.
        # Never pass a path supplied by a browser to the file server.
        name = str(raw_name).replace("\\", "/").rsplit("/", 1)[-1].strip()
        if name in ("", ".", ".."):
            return None
        path = self.frames_dir / name if self.frames_dir is not None else None
        try:
            available = bool(path is not None and path.is_file())
        except OSError:
            available = False
        return {
            "name": name,
            "kind": kind,
            "url": "/frames/" + quote(name, safe=""),
            "available": available,
            "event_id": event.get("id"),
            "ts": event.get("ts"),
        }

    @staticmethod
    def _new_vehicle(event: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "vehicle_id": event.get("vehicle_id"),
            "plate_key": event.get("plate_key"),
            "plate_display": event.get("plate_display"),
            "resident_id": event.get("resident_id"),
            "resident_name": event.get("resident_name"),
            "unit": event.get("unit"),
            "make": event.get("make"),
            "color": event.get("color"),
            "visits": 0,
            "entries": 0,
            "exits": 0,
            "passes": 0,
            "denied": 0,
            "unregistered": 0,
            "manual": 0,
            "first_ts": None,
            "last_ts": None,
            "durations": [],
            "latest_photo": None,
        }

    @staticmethod
    def _new_resident(event: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "resident_id": event.get("resident_id"),
            "resident_name": event.get("resident_name"),
            "unit": event.get("unit"),
            "visits": 0,
            "entries": 0,
            "exits": 0,
            "passes": 0,
            "denied": 0,
            "unregistered": 0,
            "manual": 0,
            "last_ts": None,
            "durations": [],
            "vehicle_keys": set(),
        }

    @staticmethod
    def _photo_rank(photo: Dict[str, Any]) -> Tuple[bool, bool, int]:
        """Available car image > available crop > unavailable image, then newest."""
        return (
            bool(photo.get("available")),
            photo.get("kind") == "frame",
            int(photo.get("event_id") or 0),
        )

    def _consider_photo(self, accumulator: Dict[str, Any], event: Dict[str, Any]) -> None:
        candidates = [p for p in (
            self._photo(event, "frame"), self._photo(event, "plate_crop")
        ) if p]
        if not candidates:
            return
        candidate = max(candidates, key=self._photo_rank)
        old = accumulator.get("latest_photo")
        if old is None or self._photo_rank(candidate) >= self._photo_rank(old):
            accumulator["latest_photo"] = candidate

    def _update_vehicle(self, accumulator: Dict[str, Any], event: Dict[str, Any]) -> None:
        for key in ("plate_key", "plate_display", "resident_id", "resident_name", "unit", "make", "color"):
            if event.get(key) is not None:
                accumulator[key] = event[key]
        status = event.get("status")
        direction = event.get("direction")
        ts = event.get("ts")
        if accumulator["first_ts"] is None or (ts and ts < accumulator["first_ts"]):
            accumulator["first_ts"] = ts
        if ts and (accumulator["last_ts"] is None or ts > accumulator["last_ts"]):
            accumulator["last_ts"] = ts
        if status == 1:
            accumulator["passes"] += 1
            if direction == "entry":
                accumulator["visits"] += 1
                accumulator["entries"] += 1
            elif direction == "exit":
                accumulator["exits"] += 1
            duration = event.get("duration_minutes")
            if direction == "exit" and duration is not None:
                try:
                    if float(duration) >= 0:
                        accumulator["durations"].append(float(duration))
                except (TypeError, ValueError):
                    pass
        elif status == 0:
            accumulator["denied"] += 1
        elif status == 2:
            accumulator["unregistered"] += 1
        if event.get("decision_source") == "manual":
            accumulator["manual"] += 1
        self._consider_photo(accumulator, event)

    def _update_resident(self, accumulator: Dict[str, Any], event: Dict[str, Any]) -> None:
        for key in ("resident_name", "unit"):
            if event.get(key) is not None:
                accumulator[key] = event[key]
        status = event.get("status")
        direction = event.get("direction")
        ts = event.get("ts")
        if ts and (accumulator["last_ts"] is None or ts > accumulator["last_ts"]):
            accumulator["last_ts"] = ts
        if status == 1:
            accumulator["passes"] += 1
            accumulator["vehicle_keys"].add(event["identity"])
            if direction == "entry":
                accumulator["visits"] += 1
                accumulator["entries"] += 1
            elif direction == "exit":
                accumulator["exits"] += 1
            duration = event.get("duration_minutes")
            if direction == "exit" and duration is not None:
                try:
                    if float(duration) >= 0:
                        accumulator["durations"].append(float(duration))
                except (TypeError, ValueError):
                    pass
        elif status == 0:
            accumulator["denied"] += 1
        elif status == 2:
            accumulator["unregistered"] += 1
        if event.get("decision_source") == "manual":
            accumulator["manual"] += 1

    @staticmethod
    def _public_vehicle(accumulator: Dict[str, Any]) -> Dict[str, Any]:
        result = {k: v for k, v in accumulator.items() if k not in ("durations", "latest_photo")}
        result.update(_duration_stats(accumulator.get("durations", [])))
        result["photo"] = accumulator.get("latest_photo")
        return result

    @staticmethod
    def _public_resident(accumulator: Dict[str, Any]) -> Dict[str, Any]:
        result = {k: v for k, v in accumulator.items() if k not in ("durations", "vehicle_keys")}
        result.update(_duration_stats(accumulator.get("durations", [])))
        result["vehicle_count"] = len(accumulator.get("vehicle_keys", set()))
        return result

    @staticmethod
    def _public_event(event: Dict[str, Any], service: "VehicleStatsService") -> Dict[str, Any]:
        return {
            "id": event.get("id"),
            "ts": event.get("ts"),
            "direction": event.get("direction"),
            "status": event.get("status"),
            "status_text": _STATUS_TEXT.get(event.get("status"), "—"),
            "decision_source": event.get("decision_source"),
            "reason": event.get("reason"),
            "confidence": event.get("confidence"),
            "camera": event.get("camera"),
            "camera_id": event.get("camera_id"),
            "plate_key": event.get("plate_key"),
            "plate_display": event.get("plate_display"),
            "vehicle_id": event.get("vehicle_id"),
            "resident_id": event.get("resident_id"),
            "resident_name": event.get("resident_name"),
            "unit": event.get("unit"),
            "duration_minutes": event.get("duration_minutes"),
            "paired_entry_ts": event.get("paired_entry_ts"),
            "photo": service._photo(event, "frame"),
            "plate_photo": service._photo(event, "plate_crop"),
        }

    @staticmethod
    def _basic_resident(resident: Dict[str, Any], vehicle_count: int = 0) -> Dict[str, Any]:
        return {
            "id": resident.get("id"),
            "full_name": resident.get("full_name"),
            "unit": resident.get("unit"),
            "role": resident.get("role"),
            "active": resident.get("active"),
            "vehicle_count": vehicle_count,
        }

    @staticmethod
    def _basic_vehicle(vehicle: Dict[str, Any], resident: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "id": vehicle.get("id"),
            "plate_key": vehicle.get("plate_key"),
            "plate_display": vehicle.get("plate_display"),
            "make": vehicle.get("make"),
            "color": vehicle.get("color"),
            "resident_id": vehicle.get("resident_id"),
            "resident_name": (resident or {}).get("full_name"),
            "unit": (resident or {}).get("unit"),
        }

    def _matches_search(self, value: Any, q: str, extra: Iterable[Any] = ()) -> bool:
        if not q:
            return False
        wanted = _text(q)
        compact = _compact(q)
        for field in (value, *extra):
            if not field:
                continue
            if wanted in _text(field) or (compact and compact in _compact(field)):
                return True
        return False

    def overview(
        self,
        start: Optional[str] = None,
        end: Optional[str] = None,
        q: str = "",
        resident_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        plate_key: Optional[str] = None,
        unit: str = "",
        limit: int = 100,
    ) -> Dict[str, Any]:
        start_day, end_day, start_ts, end_ts = _range(start, end)
        limit = max(1, min(int(limit or 100), 500))
        q = str(q or "").strip()
        resident_id = _as_int(resident_id)
        vehicle_id = _as_int(vehicle_id)
        with self.db.conn() as connection:
            residents, vehicles_by_id, vehicles_by_plate = self._maps(connection)
            daily = {}
            cursor = start_day
            while cursor <= end_day:
                daily[cursor.isoformat()] = {
                    "date": cursor.isoformat(), "entry_plates": set(), "active_plates": set(),
                    "entries": 0, "exits": 0, "denied": 0, "unregistered": 0,
                }
                cursor += timedelta(days=1)

            vehicles: Dict[str, Dict[str, Any]] = {}
            resident_stats: Dict[int, Dict[str, Any]] = {}
            allowed_identities = set()
            durations: List[float] = []
            state: Dict[str, Dict[str, Any]] = {}
            summary = {
                "visits": 0, "entries": 0, "exits": 0, "passes": 0,
                "denied": 0, "unregistered": 0, "manual": 0,
                "unmatched_exits": 0, "invalid_timestamps": 0,
            }

            # A selected vehicle with no events still gets a useful zero-state
            # profile, which makes plate search useful before the first visit.
            selected_vehicle = vehicles_by_id.get(vehicle_id) if vehicle_id is not None else None
            if selected_vehicle is None and plate_key:
                wanted = _compact(plate_key)
                selected_vehicle = next(
                    (v for v in vehicles_by_id.values() if wanted in (_compact(v.get("plate_key")), _compact(v.get("plate_display")))),
                    None,
                )
            if selected_vehicle is not None:
                selected_event = self._enrich({
                    "id": 0, "vehicle_id": selected_vehicle["id"],
                    "plate_key": selected_vehicle.get("plate_key"),
                    "plate_display": selected_vehicle.get("plate_display"),
                    "resident_id": selected_vehicle.get("resident_id"),
                    "status": None, "direction": None, "ts": None,
                }, residents, vehicles_by_id, vehicles_by_plate)
                vehicles[selected_event["identity"]] = self._new_vehicle(selected_event)

            # Scan history up to the end date once.  State is updated before the
            # period/filter check so open visits are calculated correctly even
            # when their entry happened before the selected period.
            for row in self._iter_events(connection, None, end_ts):
                event = self._enrich(row, residents, vehicles_by_id, vehicles_by_plate)
                identity = event["identity"]
                if event.get("status") == 1:
                    previous = state.get(identity, {})
                    # Usually id and timestamp order are identical.  If an old
                    # record is imported later, do not let it rewind the state.
                    if not previous or str(event.get("ts") or "") >= str(previous.get("ts") or ""):
                        state[identity] = dict(event)
                        state[identity]["direction"] = event.get("direction")
                        state[identity]["last_entry_ts"] = (
                            event.get("ts") if event.get("direction") == "entry"
                            else previous.get("last_entry_ts")
                        )
                if not (start_ts <= str(event.get("ts") or "") <= end_ts):
                    continue
                if not _matches(event, q, resident_id, vehicle_id, plate_key, unit):
                    continue

                day = _day(event.get("ts"))
                if day is None:
                    summary["invalid_timestamps"] += 1
                    continue
                bucket = daily.get(day)
                if bucket is None:
                    continue
                status = event.get("status")
                direction = event.get("direction")
                if status == 1:
                    allowed_identities.add(identity)
                    bucket["active_plates"].add(identity)
                    summary["passes"] += 1
                    if direction == "entry":
                        summary["visits"] += 1
                        summary["entries"] += 1
                        bucket["entries"] += 1
                        bucket["entry_plates"].add(identity)
                    elif direction == "exit":
                        summary["exits"] += 1
                        bucket["exits"] += 1
                    if direction == "exit" and (
                        not event.get("paired_entry_ts") or event.get("duration_minutes") is None
                    ):
                        summary["unmatched_exits"] += 1
                    duration = event.get("duration_minutes")
                    if direction == "exit" and duration is not None:
                        try:
                            if float(duration) >= 0:
                                durations.append(float(duration))
                        except (TypeError, ValueError):
                            pass
                elif status == 0:
                    summary["denied"] += 1
                    bucket["denied"] += 1
                elif status == 2:
                    summary["unregistered"] += 1
                    bucket["unregistered"] += 1
                if event.get("decision_source") == "manual":
                    summary["manual"] += 1

                vehicle_acc = vehicles.get(identity)
                if vehicle_acc is None:
                    vehicle_acc = self._new_vehicle(event)
                    vehicles[identity] = vehicle_acc
                self._update_vehicle(vehicle_acc, event)
                if event.get("resident_id") is not None:
                    rid = int(event["resident_id"])
                    resident_acc = resident_stats.get(rid)
                    if resident_acc is None:
                        resident_acc = self._new_resident(event)
                        resident_stats[rid] = resident_acc
                    self._update_resident(resident_acc, event)

            open_at_end = 0
            open_in_period = 0
            for event in state.values():
                if event.get("direction") != "entry":
                    continue
                if not _matches(event, q, resident_id, vehicle_id, plate_key, unit):
                    continue
                open_at_end += 1
                last_entry = event.get("last_entry_ts")
                if last_entry and start_ts <= str(last_entry) <= end_ts:
                    open_in_period += 1

            vehicle_rows = [self._public_vehicle(v) for v in vehicles.values()]
            vehicle_rows.sort(key=lambda v: (-v["visits"], -v["passes"], str(v.get("last_ts") or ""), str(v.get("plate_display") or "")))
            resident_rows = [self._public_resident(r) for r in resident_stats.values()]
            resident_rows.sort(key=lambda r: (-r["visits"], -r["passes"], str(r.get("resident_name") or "")))

            matches = {"residents": [], "vehicles": []}
            if q:
                for resident in residents.values():
                    count = sum(1 for v in vehicles_by_id.values() if v.get("resident_id") == resident.get("id"))
                    if self._matches_search(resident.get("full_name"), q, (resident.get("unit"),)):
                        matches["residents"].append(self._basic_resident(resident, count))
                    if len(matches["residents"]) >= 8:
                        break
                for vehicle in vehicles_by_id.values():
                    resident = residents.get(_as_int(vehicle.get("resident_id")))
                    if self._matches_search(
                        vehicle.get("plate_display"), q,
                        (vehicle.get("plate_key"), vehicle.get("make"), vehicle.get("color"),
                         (resident or {}).get("full_name"), (resident or {}).get("unit")),
                    ):
                        basic = self._basic_vehicle(vehicle, resident)
                        identity = _identity(self._enrich({
                            "id": 0, "vehicle_id": vehicle["id"], "plate_key": vehicle.get("plate_key"),
                            "plate_display": vehicle.get("plate_display"), "resident_id": vehicle.get("resident_id"),
                            "status": None, "direction": None, "ts": None,
                        }, residents, vehicles_by_id, vehicles_by_plate))
                        acc = vehicles.get(identity)
                        if acc is not None:
                            basic.update(self._public_vehicle(acc))
                        matches["vehicles"].append(basic)
                    if len(matches["vehicles"]) >= 8:
                        break

            daily_rows = []
            for day in sorted(daily):
                bucket = daily[day]
                daily_rows.append({
                    "date": day,
                    "unique_plates": len(bucket["entry_plates"]),
                    "active_plates": len(bucket["active_plates"]),
                    "entries": bucket["entries"], "exits": bucket["exits"],
                    "denied": bucket["denied"], "unregistered": bucket["unregistered"],
                })

            summary.update(_duration_stats(durations))
            summary.update({
                "unique_plates": len(allowed_identities),
                "vehicles_with_traffic": sum(1 for v in vehicle_rows if v["passes"] > 0),
                "residents_with_traffic": sum(1 for r in resident_rows if r["passes"] > 0),
                "open_at_end": open_at_end,
                "open_in_period": open_in_period,
            })
            return {
                "range": {"from": start_day.isoformat(), "to": end_day.isoformat()},
                "filters": {"q": q, "resident_id": resident_id, "vehicle_id": vehicle_id,
                            "plate_key": plate_key, "unit": unit},
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "summary": summary,
                "daily": daily_rows,
                "top_residents": [r for r in resident_rows if r["passes"] > 0][:10],
                "top_vehicles": [v for v in vehicle_rows if v["passes"] > 0][:10],
                "vehicles": vehicle_rows[:limit],
                "vehicles_total": len(vehicle_rows),
                "matches": matches,
            }

    def events(
        self,
        start: Optional[str] = None,
        end: Optional[str] = None,
        q: str = "",
        resident_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        plate_key: Optional[str] = None,
        unit: str = "",
        limit: int = 200,
    ) -> Dict[str, Any]:
        _start_day, _end_day, start_ts, end_ts = _range(start, end)
        limit = max(1, min(int(limit or 200), 1000))
        q = str(q or "").strip()
        resident_id = _as_int(resident_id)
        vehicle_id = _as_int(vehicle_id)
        with self.db.conn() as connection:
            residents, vehicles_by_id, vehicles_by_plate = self._maps(connection)
            recent = deque(maxlen=limit)
            matched = 0
            for row in self._iter_events(connection, start_ts, end_ts):
                event = self._enrich(row, residents, vehicles_by_id, vehicles_by_plate)
                if not _matches(event, q, resident_id, vehicle_id, plate_key, unit):
                    continue
                matched += 1
                recent.append(self._public_event(event, self))
            selected_vehicle = vehicles_by_id.get(vehicle_id) if vehicle_id is not None else None
            if selected_vehicle is None and plate_key:
                wanted = _compact(plate_key)
                selected_vehicle = next(
                    (v for v in vehicles_by_id.values() if wanted in (_compact(v.get("plate_key")), _compact(v.get("plate_display")))),
                    None,
                )
            selected_resident = residents.get(_as_int(selected_vehicle.get("resident_id"))) if selected_vehicle else None
            return {
                "range": {"from": _start_day.isoformat(), "to": _end_day.isoformat()},
                "events": list(reversed(recent)),
                "matched": matched,
                "returned": len(recent),
                "has_more": matched > limit,
                "vehicle": self._basic_vehicle(selected_vehicle, selected_resident) if selected_vehicle else None,
            }
