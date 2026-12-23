"""
cameras.py — IP camera support (RTSP / HTTP / MJPEG / video file / browser webcam).

Concepts
  * A camera is a row in the `cameras` table: name, type, url, direction, enabled.
  * A CameraWorker owns the connection and runs a background thread that reads
    frames, skips the ones that are too dark/blurry/static, and feeds the default
    "live" session of the plate pipeline. Consecutive similar frames count as
    votes for the same plate (multi-frame consensus), and after a committed
    decision the worker cools down so the car can drive through.
  * Workers are started/stopped at runtime from the UI: no server restart needed.

Privacy / robustness
  * URLs are stored as given (RTSP URLs may contain a password) — the API never
    echoes the full URL back except to the manager view.
  * Every failure (wrong URL, camera offline, codec unsupported) is caught and
    reported in the camera status instead of crashing the worker.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import cv2
import numpy as np

from db import DB


@dataclass
class CameraStatus:
    camera_id: int
    state: str = "stopped"        # stopped | connecting | live | error
    fps: float = 0.0
    frames: int = 0
    skipped: int = 0
    last_error: str = ""
    last_error_ts: float = 0.0
    last_ok_ts: float = 0.0
    last_frame_ts: float = 0.0
    last_decision: dict | None = None
    resolution: str = ""
    started_at: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera_id": self.camera_id, "state": self.state,
            "fps": round(self.fps, 2), "frames": self.frames, "skipped": self.skipped,
            "last_error": self.last_error,
            "last_error_age": round(time.time() - self.last_error_ts) if self.last_error_ts else None,
            "last_ok_age": round(time.time() - self.last_ok_ts) if self.last_ok_ts else None,
            "last_frame_age": round(time.time() - self.last_frame_ts, 2) if self.last_frame_ts else None,
            "last_decision": self.last_decision,
            "resolution": self.resolution, "uptime": round(time.time() - self.started_at) if self.started_at else 0,
            "online": self.state == "live",
            "last_skip": self.extra.get("last_skip", ""),
        }


OPEN_TIMEOUT_MS = 5000      # a dead IP camera must not block the worker for minutes
READ_TIMEOUT_MS = 7000


def open_capture(url: str, open_timeout_ms: int = OPEN_TIMEOUT_MS,
                 read_timeout_ms: int = READ_TIMEOUT_MS) -> cv2.VideoCapture:
    """Open a stream with sane defaults for RTSP/HTTP; forces TCP for RTSP.

    Timeouts are passed as backend *parameters*: that is the only form OpenCV
    actually honours (setting the properties after constructing the capture is
    silently ignored and a black-holed RTSP address then hangs for ~30 s per
    open attempt — which used to freeze the camera worker and the /test button).
    """
    if url.isdigit():                      # local webcam index
        cap = cv2.VideoCapture(int(url))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        return cap
    # OpenCV: prefer FFMPEG backend, RTSP over TCP (more reliable behind NAT)
    import os
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
    params = []
    if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
        params += [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, int(open_timeout_ms)]
    if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
        params += [cv2.CAP_PROP_READ_TIMEOUT_MSEC, int(read_timeout_ms)]
    try:
        return cv2.VideoCapture(url, cv2.CAP_FFMPEG, params) if params else cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    except Exception:
        return cv2.VideoCapture(url, cv2.CAP_FFMPEG)


def frame_quality(img: np.ndarray) -> tuple[bool, str]:
    """Cheap gate: reject frames too dark, too blurry or too small."""
    if img is None or img.size == 0:
        return False, "empty"
    h, w = img.shape[:2]
    if min(h, w) < 120:
        return False, "too_small"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if float(gray.mean()) < 22:
        return False, "too_dark"
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if sharp < 18:
        return False, "too_blurry"
    return True, ""


class CameraWorker:
    """One background thread per camera."""

    def __init__(self, cam: dict, db: DB, pipeline: Callable[..., dict],
                 save_snapshot: Callable[[np.ndarray, str], str],
                 on_decision: Callable[[dict], None] | None = None):
        self.cam = cam
        self.db = db
        self.pipeline = pipeline
        self.save_snapshot = save_snapshot
        self.on_decision = on_decision
        self.status = CameraStatus(camera_id=int(cam["id"]))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_jpeg: bytes | None = None
        self._last_jpeg_ts = 0.0
        self._session = f"cam-{cam['id']}"
        self._cooldown_until = 0.0
        self._fps_t0 = time.time()
        self._fps_n = 0

    # ---------------------------- lifecycle ---------------------------- #
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.status = CameraStatus(camera_id=int(self.cam["id"]), state="connecting",
                                   started_at=time.time())
        self._thread = threading.Thread(target=self._safe_run, name=f"cam-{self.cam['id']}", daemon=True)
        self._thread.start()

    def _safe_run(self):
        """Any unexpected exception must land in the status, not kill the thread silently."""
        try:
            self._run()
        except Exception as exc:                     # pragma: no cover - defensive
            self.status.state = "error"
            self.status.last_error = f"خطای غیرمنتظرهٔ دوربین: {exc}"
            self.status.last_error_ts = time.time()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=6)
        self.status.state = "stopped"
        self.status.fps = 0.0

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------ loop ------------------------------- #
    def _run(self):
        cam = self.db.camera(int(self.cam["id"])) or self.cam
        interval = float(cam.get("interval_s") or 1.0)
        min_conf = float(self.db.settings().get("camera_min_conf", "0.55"))
        cap = None
        fails = 0
        _conf_ts = 0.0
        try:
            while not self._stop.is_set():
                if cam.get("type") == "webcam":
                    # browser-side camera: the page streams frames here, nothing to open
                    self._stop.wait(1.0)
                    continue
                if cap is None or not cap.isOpened():
                    if cap is not None:
                        try:
                            cap.release()
                        except Exception:
                            pass
                        cap = None
                    cap = open_capture(cam["url"] or "")
                    if not cap.isOpened():
                        fails += 1
                        self.status.state = "error"
                        self.status.last_error = ("اتصال به دوربین برقرار نشد — آدرس، "
                                                 "نام کاربری/رمز، شبکه یا روشن بودن دوربین را بررسی کنید")
                        self.status.last_error_ts = time.time()
                        self._stop.wait(min(4 + fails * 2, 20))
                        continue
                    ok, probe = cap.read()
                    if not ok or probe is None:
                        try:
                            cap.release()
                        except Exception:
                            pass
                        cap = None
                        fails += 1
                        self.status.state = "error"
                        self.status.last_error = "دوربین وصل شد ولی تصویر نمی‌فرستد (فریم خالی)"
                        self.status.last_error_ts = time.time()
                        self._stop.wait(min(4 + fails, 15))
                        continue
                    self.status.resolution = f"{probe.shape[1]}×{probe.shape[0]}"
                    self.status.state = "live"
                    self.status.last_error = ""
                    self.status.last_ok_ts = time.time()
                    fails = 0
                    self._fps_t0 = time.time()
                    self._fps_n = 0

                t0 = time.time()
                try:
                    ok, frame = cap.read()
                except Exception:      # a backend hiccup must not kill the worker
                    ok, frame = False, None
                if not ok or frame is None:
                    self.status.last_error = "جریان تصویر قطع شد — تلاش برای اتصال مجدد"
                    self.status.last_error_ts = time.time()
                    self.status.state = "reconnecting"
                    self._stop.wait(1.0)
                    if cap is not None:
                        try:
                            cap.release()
                        except Exception:
                            pass
                    cap = None
                    continue
                self.status.frames += 1
                self.status.last_frame_ts = time.time()
                self.status.last_ok_ts = time.time()
                self._fps_n += 1
                if time.time() - self._fps_t0 >= 2.0:
                    self.status.fps = self._fps_n / (time.time() - self._fps_t0)
                    self._fps_t0, self._fps_n = time.time(), 0

                # cheap JPEG for the dashboard view
                try:
                    small = cv2.resize(frame, (640, int(640 * frame.shape[0] / frame.shape[1])))
                    okj, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    if okj:
                        with self._lock:
                            self._last_jpeg, self._last_jpeg_ts = buf.tobytes(), time.time()
                except Exception:      # dashboard preview must never stall recognition
                    pass

                # ---- recognition path (rate-limited) ----
                if time.time() < self._cooldown_until:
                    continue
                try:
                    good, why = frame_quality(frame)
                except Exception:      # a gate failure must never stall the loop
                    good, why = True, ""
                if not good:
                    self.status.skipped += 1
                    self.status.extra["last_skip"] = why
                    continue
                try:
                    if time.time() - _conf_ts > 5.0:
                        # the «حداقل اطمینان دوربین» setting can change while the
                        # camera runs — pick it up without restarting the worker
                        min_conf = float(self.db.settings().get("camera_min_conf", "0.55"))
                        _conf_ts = time.time()
                    d = cam.get("direction")
                    out = self.pipeline(frame, self._session, f"دوربین {cam['name']}",
                                        True, None if d == "both" else d, False, int(self.cam["id"]),
                                        None, min_conf)
                except Exception as exc:                   # never kill the worker
                    self.status.last_error = f"خطای پردازش: {exc}"
                    continue
                read = out.get("read") or {}
                if read.get("status") == "confirmed" and out.get("decision"):
                    # attach a snapshot to this event only (one file per car, not per second)
                    try:
                        snap = self.save_snapshot(frame, f"cam{self.cam['id']}")
                        if snap and out.get("decision") is not None:
                            self._link_frame(out, snap)
                    except Exception:
                        pass
                    self.status.last_decision = {
                        "ts": time.time(), "plate": out.get("plate"),
                        "key": read.get("key"), "decision": out["decision"],
                    }
                    if self.on_decision:
                        try:
                            self.on_decision(out)
                        except Exception:
                            pass
                    self._cooldown_until = time.time() + float(cam.get("cooldown_s") or 6)
                    self.db.reset_session(self._session)
                self._stop.wait(max(0.05, interval - (time.time() - t0)))
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            if self.status.state != "stopped":
                self.status.state = "error" if self.status.last_error else "stopped"

    def _link_frame(self, out: dict, snap: str) -> None:
        """Store the snapshot name on the event that was just logged.

        The pipeline logs the event *before* we know the read was confirmed
        (the engine runs inside it), so the frame column is filled in right
        after the fact using the last inserted event id.
        """
        dec = out.get("decision") or {}
        key = dec.get("key") or (out.get("read") or {}).get("key")
        if not key:
            return
        try:
            with self.db.conn() as c:
                eid = dec.get("event_id")
                if eid:
                    # v1.9.0: the engine tells us the exact row it wrote — no guessing,
                    # so two cameras seeing the same plate can never swap their pictures.
                    c.execute("UPDATE access_events SET frame=? WHERE id=? AND frame IS NULL",
                              (snap, int(eid)))
                    return
                # fallback for an older payload: only touch a row that has no picture yet
                row = c.execute("SELECT id FROM access_events WHERE plate_key=? AND frame IS NULL "
                                "ORDER BY id DESC LIMIT 1", (key,)).fetchone()
                if row and row["id"]:
                    c.execute("UPDATE access_events SET frame=? WHERE id=? AND frame IS NULL",
                              (snap, row["id"]))
        except Exception:
            pass

    # ------------------------------ output ----------------------------- #
    def latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._last_jpeg

    def snapshot(self) -> np.ndarray | None:
        """Latest frame as an array (used by the REST snapshot endpoint)."""
        # If the worker already streams this camera, reuse its frame: opening a
        # second connection makes many IP cameras drop the live stream.
        jpg = self.latest_jpeg()
        if jpg:
            img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                return img
        cap = open_capture(self.cam.get("url") or "")
        try:
            if not cap.isOpened():
                return None
            ok, f = cap.read()
            return f if ok else None
        finally:
            try:
                cap.release()
            except Exception:
                pass


class CameraManager:
    def __init__(self, db: DB, pipeline, save_snapshot, on_decision=None):
        self.db = db
        self.pipeline = pipeline
        self.save_snapshot = save_snapshot
        self.on_decision = on_decision
        self.workers: dict[int, CameraWorker] = {}
        self._lock = threading.Lock()

    def start(self, camera_id: int) -> CameraStatus:
        cam = self.db.camera(camera_id)
        if not cam:
            raise KeyError("دوربین یافت نشد")
        with self._lock:
            w = self.workers.get(camera_id)
            if w and w.alive:
                w.cam = cam
                return w.status
            w = CameraWorker(cam, self.db, self.pipeline, self.save_snapshot, self.on_decision)
            self.workers[camera_id] = w
        w.start()
        return w.status

    def stop(self, camera_id: int) -> CameraStatus:
        with self._lock:
            w = self.workers.pop(camera_id, None)
        if w:
            w.stop()
            return w.status
        return CameraStatus(camera_id=camera_id, state="stopped")

    def stop_all(self):
        with self._lock:
            ws = list(self.workers.values())
            self.workers.clear()
        for w in ws:
            w.stop()

    def autostart(self):
        for cam in self.db.cameras():
            if cam["enabled"] and cam["type"] != "webcam":
                try:
                    self.start(int(cam["id"]))
                except Exception:
                    pass

    def status(self, camera_id: int) -> dict[str, Any]:
        w = self.workers.get(camera_id)
        if w and w.alive:
            try:
                return w.status.to_dict()
            except Exception as exc:                 # a broken worker must not 500 the API
                return CameraStatus(camera_id=camera_id, state="error",
                                    last_error=f"خطای داخلی دوربین: {exc}").to_dict()
        return CameraStatus(camera_id=camera_id, state="stopped").to_dict()

    def all_status(self) -> dict[int, dict]:
        return {int(c["id"]): self.status(int(c["id"])) for c in self.db.cameras()}

    def jpeg(self, camera_id: int) -> bytes | None:
        w = self.workers.get(camera_id)
        return w.latest_jpeg() if w and w.alive else None

    def snapshot(self, camera_id: int) -> np.ndarray | None:
        w = self.workers.get(camera_id)
        if w and w.alive:
            jpg = w.latest_jpeg()
            if jpg:
                return cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        cam = self.db.camera(camera_id)
        if not cam or not cam["url"]:
            return None
        cap = open_capture(cam["url"])
        try:
            if not cap.isOpened():
                return None
            ok, f = cap.read()
            return f if ok else None
        finally:
            try:
                cap.release()
            except Exception:
                pass
