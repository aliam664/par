"""
engine.py — the access-control decision engine ("the brain").

Input : a *confirmed* plate read (key + confidence).
Output: one of the three project states

    1  مجاز        registered + active permit + not blocked  -> confirm sound
    0  غیرمجاز     registered but no valid permit / blocked -> no sound
    2  ثبت‌نشده     plate not in the database at all          -> warning sound

Hard rules implemented here
  * Fail-closed: unconfirmed/unknown -> deny, never allow.  (خطا هرگز مجوز نمی‌دهد)
  * Only allowed vehicles expose the resident's name & photo.
  * Anti-passback: an allowed vehicle cannot "enter" twice in a row; the second
    read is logged as an exit (with parking duration). A blocked/expired plate
    is never shown as "inside".
  * Guest / temporary permits can be limited by date and by number of entries.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from db import (DB, STATUS_ALLOWED, STATUS_DENIED, STATUS_UNREGISTERED, STATUS_TEXT)
from plate_rules import check as check_plate, PlateCheck

NOW_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class Decision:
    status: int                      # 1 | 0 | 2
    status_text: str
    allowed: bool
    sound: str                       # confirm | silent | warning
    reason: str
    direction: str | None = None
    key: str = ""
    plate_display: str = ""
    vehicle_id: int | None = None
    resident_id: int | None = None
    resident: dict[str, Any] | None = None
    reveal_owner: bool = False       # only for status == 1
    duration_minutes: float | None = None
    paired_entry_ts: str | None = None
    event_id: int | None = None          # exact row this decision wrote (v1.9.0)
    duplicate: bool = False
    checks: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status, "status_text": self.status_text,
            "allowed": self.allowed, "sound": self.sound, "reason": self.reason,
            "direction": self.direction, "key": self.key, "plate": self.plate_display,
            "display": self.plate_display,
            "vehicle_id": self.vehicle_id, "resident_id": self.resident_id,
            "resident": self.resident if self.reveal_owner else None,
            "reveal_owner": self.reveal_owner,
            "duration_minutes": self.duration_minutes, "paired_entry_ts": self.paired_entry_ts,
            "event_id": self.event_id, "duplicate": self.duplicate,
            "checks": self.checks,
        }


class AccessEngine:
    def __init__(self, db: DB, frames_dir=None, allowed_types: tuple[str, ...] = ("شخصی", "معلولین و جانبازان")):
        self.db = db
        self.frames_dir = frames_dir
        self.allowed_types = allowed_types

    # ------------------------------------------------------------------ #
    def _is_duplicate(self, key: str, direction: str, source: str, status: int | None = None) -> bool:
        """Suppress re-logging the same *presence* of a car (v1.9.0).

        A car waiting in front of a camera is one presence, not one event per
        frame. Three windows (all tunable in settings):

          1. `presence_seconds` (default 300s = 5 min): same plate + same
             direction within this window is the SAME car still standing there
             -> no new event; the existing row just gets seen_count + 1 and a
             fresh last_seen_ts. (This is what used to create 5 duplicate
             "entry" rows per minute for a parked car in front of an entry cam.)
          2. `absence_seconds` (default 20s): to flip direction (entry <-> exit)
             the camera must first have LOST the car for this long; otherwise it
             is still the same presence (the car has not driven away yet).
          3. `min_turnaround_seconds` (default 8s): hard physical floor — one car
             cannot enter and leave that fast.

        Manual operator decisions are never suppressed.
        """
        if source == "manual":
            return False
        last = self.db.last_event(key, status=status)
        if not last:
            return False
        now = datetime.now()
        try:
            dt = (now - datetime.strptime(last["ts"], NOW_FMT)).total_seconds()
        except Exception:
            return False
        st = self.db.settings()
        presence = float(st.get("presence_seconds", "300"))
        turnaround = float(st.get("min_turnaround_seconds", "8"))
        absence = float(st.get("absence_seconds", "20"))
        seen = last.get("last_seen_ts") or last["ts"]
        try:
            gap = (now - datetime.strptime(seen, NOW_FMT)).total_seconds()
        except Exception:
            gap = dt
        if last["direction"] == direction:
            dup = dt < presence
        else:
            dup = gap < absence or dt < turnaround
        if dup:
            # remember that the same car is still there (no new event row)
            try:
                self.db.touch_event(int(last["id"]), now.strftime(NOW_FMT))
            except Exception:
                pass
        return dup

    def _check_permit(self, vehicle_id: int) -> tuple[bool, str, dict | None]:
        now = datetime.now().strftime(NOW_FMT)
        permits = [p for p in self.db.permits(vehicle_id) if p["allowed"]]
        if not permits:
            return False, "برای این خودرو مجوز فعالی ثبت نشده است", None
        reasons = []
        for p in permits:
            if p["valid_from"] and p["valid_from"] > now:
                reasons.append(f"مجوز {p['kind']} هنوز شروع نشده است")
                continue
            if p["valid_to"] and p["valid_to"] < now:
                reasons.append(f"مجوز {p['kind']} در تاریخ {p['valid_to']} منقضی شده است")
                continue
            if p["max_entries"] is not None and p["entries_used"] >= p["max_entries"]:
                reasons.append(f"سقف تردد مجوز {p['kind']} ({p['max_entries']} بار) مصرف شده است")
                continue
            return True, f"مجوز فعال: {p['kind']}", p
        return False, "؛ ".join(reasons) or "مجوز معتبری وجود ندارد", None

    # ------------------------------------------------------------------ #
    def decide(self, key: str, plate_display: str = "", confidence: float | None = None,
               camera: str | None = None, frame: str | None = None, plate_crop: str | None = None,
               source: str = "auto", force_direction: str | None = None,
               log: bool = True, camera_id: int | None = None) -> Decision:
        """Decide for a *confirmed* read. Unconfirmed reads must not be passed here."""
        chk: PlateCheck = check_plate(key, self.allowed_types)
        base = dict(key=key, plate_display=plate_display or key, confidence=confidence,
                    camera=camera, camera_id=camera_id, frame=frame, plate_crop=plate_crop,
                    source=source, force_direction=force_direction)

        # ---- structural rule violation -> treated as unregistered & denied ----
        if not chk.ok:
            d = self._deny_unknown(key, plate_display, "ساختار پلاک معتبر نیست: " + "؛ ".join(chk.errors),
                                   base, log=log, checks={"grammar": chk.__dict__})
            return d

        vehicle = self.db.vehicle_by_key(key)

        # ---- status 2: not registered ----------------------------------------
        if vehicle is None:
            return self._deny_unknown(key, plate_display, "پلاک در سامانه ثبت نشده است", base,
                                      log=log, checks={"grammar": chk.__dict__})

        # ---- registered: evaluate permits + block flag ------------------------
        checks: dict[str, Any] = {"grammar": chk.__dict__, "vehicle_id": vehicle["id"]}

        if not vehicle["active"]:
            return self._deny_registered(vehicle, "خودرو در سامانه غیرفعال شده است", base, log, checks)

        if vehicle["blocked"]:
            return self._deny_registered(
                vehicle, f"خودرو مسدود است: {vehicle['block_reason'] or 'بدون توضیح'}", base, log, checks)

        ok, why, permit = self._check_permit(vehicle["id"])
        checks["permit"] = why
        if not ok:
            return self._deny_registered(vehicle, why, base, log, checks)

        resident = self.db.resident(vehicle["resident_id"]) if vehicle["resident_id"] else None
        if not resident or not resident["active"]:
            return self._deny_registered(vehicle, "ساکن مربوطه در سامانه فعال نیست", base, log, checks)

        # ---- anti-passback / direction ---------------------------------------
        # Only a *allowed* event changes whether the car is inside. A denied or
        # unregistered sighting (blocked car, expired permit) must never make the
        # gate believe the car has left/entered.
        last = self.db.last_event(key, status=STATUS_ALLOWED)
        if force_direction in ("entry", "exit"):
            direction = force_direction
        else:
            direction = "exit" if (last and last["direction"] == "entry") else "entry"

        duration = None
        paired_entry_ts = None
        if direction == "exit" and last and last["direction"] == "entry":
            try:
                t0 = datetime.strptime(last["ts"], NOW_FMT)
                duration = round((datetime.now() - t0).total_seconds() / 60, 1)
                paired_entry_ts = last["ts"]     # exact entry this exit closes
            except Exception:
                duration = None

        # De-duplicate: a car lingering in front of a fixed-direction camera would
        # otherwise create an identical event every few seconds. Same plate + same
        # direction within `dedupe_seconds` -> allow (gate may open) but log nothing.
        duplicate = self._is_duplicate(key, direction, source, STATUS_ALLOWED)
        if duplicate and last:
            # the car is still the same presence: report the direction it really has
            # (not the "next" direction it would get if it had left)
            direction = last["direction"]

        # consume a limited permit entry on entry (not on a duplicate frame)
        if direction == "entry" and permit and permit["max_entries"] is not None and not duplicate:
            with self.db.conn() as c:
                c.execute("UPDATE permits SET entries_used = entries_used + 1 WHERE id=?",
                          (permit["id"],))

        resident_public = {
            "id": resident["id"], "full_name": resident["full_name"], "unit": resident["unit"],
            "photo": resident["photo"], "phone": resident["phone"], "role": resident["role"],
            "make": vehicle.get("make") or "", "color": vehicle.get("color") or "",
        }
        d = Decision(
            status=STATUS_ALLOWED, status_text=STATUS_TEXT[STATUS_ALLOWED], allowed=True,
            sound="confirm",
            reason=(f"مجوز فعال: {permit['kind']}" if permit else "مجاز")
                   + (" — ثبت تکراری نادیده گرفته شد" if duplicate else ""),
            direction=direction, key=key, plate_display=plate_display or vehicle["plate_display"],
            vehicle_id=vehicle["id"], resident_id=resident["id"], resident=resident_public,
            reveal_owner=True, duration_minutes=duration, paired_entry_ts=paired_entry_ts,
            duplicate=duplicate, checks=checks,
        )
        event_id = None
        if log and not duplicate:
            event_id = self.db.log_event(plate_key=key, plate_display=d.plate_display, direction=direction,
                              status=STATUS_ALLOWED, decision_source=source, reason=d.reason,
                              confidence=confidence, vehicle_id=vehicle["id"],
                              resident_id=resident["id"], camera=camera, camera_id=camera_id,
                              frame=frame, plate_crop=plate_crop, duration_minutes=duration,
                              paired_entry_ts=paired_entry_ts)
        if event_id:
            d.event_id = int(event_id)
        return d

    # ------------------------------------------------------------------ #
    def _deny_registered(self, vehicle: dict, reason: str, base: dict, log: bool,
                         checks: dict) -> Decision:
        """Status 0 — the plate is known but has no right to pass."""
        last = self.db.last_event(vehicle["plate_key"], status=STATUS_ALLOWED)
        direction = "entry" if not last or last["direction"] == "exit" else "exit"
        duplicate = self._is_duplicate(vehicle["plate_key"], direction, base.get("source", "auto"), STATUS_DENIED)
        d = Decision(
            status=STATUS_DENIED, status_text=STATUS_TEXT[STATUS_DENIED], allowed=False,
            sound="silent", reason=reason + (" — ثبت تکراری نادیده گرفته شد" if duplicate else ""),
            direction=direction,
            key=vehicle["plate_key"], plate_display=base.get("plate_display") or vehicle["plate_display"],
            vehicle_id=vehicle["id"], resident_id=vehicle["resident_id"],
            resident=None, reveal_owner=False, duplicate=duplicate, checks=checks,
        )
        if log and not duplicate:
            self.db.log_event(plate_key=d.key, plate_display=d.plate_display, direction=direction,
                              status=STATUS_DENIED, decision_source=base.get("source", "auto"),
                              reason=reason, confidence=base.get("confidence"),
                              vehicle_id=vehicle["id"], resident_id=vehicle["resident_id"],
                              camera=base.get("camera"), camera_id=base.get("camera_id"),
                              frame=base.get("frame"), plate_crop=base.get("plate_crop"))
        return d

    def _deny_unknown(self, key: str, plate_display: str, reason: str, base: dict,
                      log: bool, checks: dict) -> Decision:
        """Status 2 — the plate is not in the database."""
        # unknown plate: honour the caller's direction; otherwise fall back to the
        # last *allowed* sighting of that plate (so an unregistered car that was
        # let in manually and is now leaving is logged as "exit").
        direction = base.get("force_direction") or "entry"
        if not base.get("force_direction") and key:
            prev = self.db.last_event(key, status=STATUS_ALLOWED)
            if prev and prev["direction"] == "entry":
                direction = "exit"
        duplicate = self._is_duplicate(key, direction, base.get("source", "auto"), STATUS_UNREGISTERED) if key else False
        d = Decision(
            status=STATUS_UNREGISTERED, status_text=STATUS_TEXT[STATUS_UNREGISTERED],
            allowed=False, sound="warning",
            reason=reason + (" — ثبت تکراری نادیده گرفته شد" if duplicate else ""),
            direction=direction, key=key,
            plate_display=plate_display or key, reveal_owner=False, duplicate=duplicate,
            checks=checks,
        )
        if log and not duplicate:
            d.event_id = int(self.db.log_event(
                              plate_key=key, plate_display=d.plate_display, direction=direction,
                              status=STATUS_UNREGISTERED, decision_source=base.get("source", "auto"),
                              reason=reason, confidence=base.get("confidence"),
                              camera=base.get("camera"), camera_id=base.get("camera_id"),
                              frame=base.get("frame"), plate_crop=base.get("plate_crop")))
            if key:
                self.db.log_unregistered(key, d.plate_display, base.get("confidence") or 0.0,
                                         base.get("frame"), base.get("camera"))
        return d

    # ------------------------------------------------------------------ #
    def manual_override(self, key: str, plate_display: str = "", approve: bool = True,
                        operator: str = "اپراتور", camera: str | None = "manual",
                        frame: str | None = None) -> Decision:
        """Human decision for a plate the reader could not confirm (or an appeal).
        Approving creates/keeps a record and is always marked decision_source=manual."""
        vehicle = self.db.vehicle_by_key(key)
        if approve:
            if vehicle is None:
                return self._deny_unknown(key, plate_display, "تأیید دستی بدون رکورد خودرو ممکن نیست؛ ابتدا خودرو را ثبت کنید",
                                          dict(plate_display=plate_display, confidence=None, camera=camera,
                                               frame=frame, source="manual"), log=True, checks={})
            # Never force "entry": the car may already be inside (operator is
            # approving its exit). Let anti-passback choose the direction from
            # the last allowed event, exactly like an automatic read.
            d = self.decide(key, plate_display or vehicle["plate_display"], confidence=None,
                            camera=camera, frame=frame, source="manual")
            return d
        # explicit denial
        # A manual rejection must not fake the in/out state either: use the same
        # direction the automatic path would use.
        prev = self.db.last_event(key, status=STATUS_ALLOWED)
        direction = "exit" if (prev and prev["direction"] == "entry") else "entry"
        d = Decision(status=STATUS_DENIED, status_text=STATUS_TEXT[STATUS_DENIED], allowed=False,
                     sound="silent", reason=f"رد دستی توسط {operator}", direction=direction,
                     key=key, plate_display=plate_display or key,
                     vehicle_id=vehicle["id"] if vehicle else None, reveal_owner=False)
        self.db.log_event(plate_key=key, plate_display=d.plate_display, direction=direction,
                          status=STATUS_DENIED, decision_source="manual",
                          reason=d.reason, camera=camera, frame=frame)
        return d


def delivery_bridge():
    """Optional MQTT publisher (paho-mqtt) for opening a gate relay.
    Enabled only when MQTT_HOST is set; failures never block a decision."""
    import os
    host = os.environ.get("MQTT_HOST")
    if not host:
        return lambda payload: None
    try:
        import json
        import paho.mqtt.client as mqtt
        try:  # paho-mqtt 2.x wants an explicit callback API version
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except (TypeError, AttributeError):
            client = mqtt.Client()
        client.connect(host, int(os.environ.get("MQTT_PORT", 1883)), 60)
        # Without loop_start() no network thread ever sends the queued packets,
        # so publishes silently vanish once the socket buffer fills. Start the
        # (daemon) loop thread for the lifetime of the bridge and wait for each
        # publish to actually leave, so a dropped broker never looks delivered.
        client.loop_start()
        topic = os.environ.get("MQTT_TOPIC", "parking/gate")
        def publish(payload: dict):
            try:
                info = client.publish(topic, json.dumps(payload, ensure_ascii=False))
                try:
                    info.wait_for_publish(timeout=5)
                except TypeError:  # older paho without the timeout argument
                    info.wait_for_publish()
            except Exception:
                pass
        return publish
    except Exception:
        return lambda payload: None
