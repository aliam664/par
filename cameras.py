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
    fps: float = 0.0            # سازگار با قبل: برابر stream_fps (سرعت واقعی استریم دوربین)
    stream_fps: float = 0.0     # فریم‌های گرفته‌شده از دوربین در ثانیه (ترد گیرنده)
    analysis_fps: float = 0.0   # تلاش‌های تشخیص در ثانیه (ترد تحلیل)
    viewers: int = 0            # بیننده‌های زندهٔ MJPEG این دوربین
    busy_skips: int = 0         # نوبت‌هایی که چون پردازشگر مشغول بود رد شدند
    frames: int = 0
    skipped: int = 0
    last_error: str = ""
    last_error_ts: float = 0.0
    last_ok_ts: float = 0.0
    last_frame_ts: float = 0.0
    last_decision: dict | None = None
    resolution: str = ""
    started_at: float = 0.0
    burst_frames: int = 0       # فریم‌های «انفجاری» بعد از دیدن یک پلاکِ تأییدنشده
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera_id": self.camera_id, "state": self.state,
            "fps": round(self.fps, 2), "stream_fps": round(self.stream_fps, 2),
            "analysis_fps": round(self.analysis_fps, 2),
            "viewers": self.viewers, "busy_skips": self.busy_skips,
            "frames": self.frames, "skipped": self.skipped,
            "last_error": self.last_error,
            "last_error_age": round(time.time() - self.last_error_ts) if self.last_error_ts else None,
            "last_ok_age": round(time.time() - self.last_ok_ts) if self.last_ok_ts else None,
            "last_frame_age": round(time.time() - self.last_frame_ts, 2) if self.last_frame_ts else None,
            "last_decision": self.last_decision,
            "resolution": self.resolution, "uptime": round(time.time() - self.started_at) if self.started_at else 0,
            "burst_frames": self.burst_frames,
            "online": self.state == "live",
            "last_skip": self.extra.get("last_skip", ""),
        }


# v1.25.5 — «حالت انفجاری»: به‌محض دیدن پلاکی که هنوز رأی کافی ندارد، فریم بعدی
# تقریباً بی‌درنگ تحلیل می‌شود تا خودروی در حال عبور رأی دوم و تأیید را بگیرد.
# در حالت عادی دوربین با interval کاربر (پیش‌فرض ۱ ثانیه) کار می‌کند و CPU آزاد است؛
# اندازه‌گیری: صف ۴ خودروی پشت‌سرهم با فاصلهٔ ۰٫۴ ثانیه، بدون انفجار ۱/۴ تأیید می‌شد،
# با انفجار ۴/۴ (هر خودرو ۰٫۳–۰٫۷ ثانیه بعد از ورود به کادر).
BURST_GAP_S = 0.18          # فاصلهٔ فریم در حالت انفجاری (کفِ آن هنوز زمان پردازش است)
BURST_MAX_FRAMES = 8        # سقف انفجار برای یک پلاکِ لجباز (بعد از آن برگشت به interval)

def schedule_gap(interval_s: float, pipe_ema: float | None, read_pending: bool,
                 extra_pending: bool, burst_left: int) -> tuple[float, int, bool]:
    """v1.25.5 — فاصلهٔ فریمِ بعدی: عادی = interval کاربر (کفِ آن زمان پردازش)،
    ولی وقتی پلاکی دیده شده و هنوز «تأیید» نشده، حالت انفجاری تا BURST_MAX_FRAMES.

    برمی‌گرداند (gap، burst_left تازه، آیا این فریم انفجاری بود؟).
    وضعیت burst_left: منفی = بی‌کار (انفجار بعدی آزاد)، صفر = سقفِ همین پلاک تمام شد.
    اندازه‌گیری (صف ۴ خودرو، فاصلهٔ ۰٫۴ ثانیه، دوربین ۱۳۰ms): بدون انفجار ۱/۴ خودرو
    تأیید می‌شد، با انفجار ۴/۴ و تأخیر تأیید ۰٫۲–۱٫۰ ثانیه با همان interval=1s.
    """
    base = float(interval_s or 1.0)
    if pipe_ema:
        base = max(base, float(pipe_ema) * 1.15)
    if not (read_pending or extra_pending):
        return base, -1, False           # هیچ پلاکِ نیمه‌کاری نیست: برگشت به حالت عادی
    if burst_left == 0:
        return base, 0, False            # سقف انفجار همین پلاک تمام شد (لجباز): استراحت
    left = int(burst_left) if burst_left and burst_left > 0 else BURST_MAX_FRAMES
    return min(base, BURST_GAP_S), left - 1, True


OPEN_TIMEOUT_MS = 5000      # a dead IP camera must not block the worker for minutes
READ_TIMEOUT_MS = 7000


def _tune_cap(cap) -> None:
    """کم‌تأخیرترین فریم تازه: بافر داخلی را روی ۱ نگه دار تا تحلیل روی فریم کهنه نماند."""
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:
        pass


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
        _tune_cap(cap)
        return cap
    # OpenCV: prefer FFMPEG backend, RTSP over TCP (more reliable behind NAT).
    # nobuffer/low_delay: تازه‌ترین فریم، بدون صف‌کردن فریم‌های قدیمی داخل FFmpeg
    # (قبلاً هنگام مکث بین تحلیل‌ها، فریم تحلیل‌شده چند ثانیه از زنده عقب بود).
    import os
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS",
                          "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay")
    params = []
    if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
        params += [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, int(open_timeout_ms)]
    if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
        params += [cv2.CAP_PROP_READ_TIMEOUT_MSEC, int(read_timeout_ms)]
    if hasattr(cv2, "CAP_PROP_HW_ACCELERATION") and hasattr(cv2, "VIDEO_ACCELERATION_ANY"):
        # دیکود سخت‌افزاری اگر بیلد OpenCV پشتیبانی کند (به‌ویژه H.265 روی ویندوز)؛
        # اگر پشتیبانی نکند بی‌اثر است و به دیکود نرم‌افزاری برمی‌گردد
        params += [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY]
    try:
        cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG, params) if params else cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    except Exception:
        cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    _tune_cap(cap)
    return cap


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
        # v1.23.0: خنک‌سازی فقط برای همان پلاک (نه توقف کل دوربین) تا خودروهای
        # بعدیِ صف هم خوانده و ثبت شوند
        self._recent_decisions: dict[str, float] = {}
        self._fps_t0 = time.time()
        self._fps_n = 0
        self._cap = None
        self._grab_thread: threading.Thread | None = None
        self._latest_frame = None
        self._latest_ts = 0.0
        self._ana_t0 = time.time()
        self._ana_n = 0
        self._last_seen_ts = 0.0
        self._jpeg_seq = 0
        self._jpeg_cond = threading.Condition(self._lock)
        self._viewers = 0
        self._pipe_ema = None
        self._burst_left = -1          # منفی = بی‌کار؛ صفر = سقف انفجارِ پلاکِ فعلی پر شده
        # v1.22.0: کادرهای هوشمند پلاک که روی تصویر زنده کشیده می‌شوند
        self._dets: list = []
        self._dets_ts = 0.0
        self._dets_size = (0, 0)

    # ---------------------------- lifecycle ---------------------------- #
    def start(self):
        if self._thread and self._thread.is_alive() and not self._stop.is_set():
            return                      # همین نسل در حال اجراست (شروع دوباره بی‌اثر)
        # v1.15.2 (نسل‌های رویداد توقف): اگر ترد قبلی در join گیر کرده باشد، Start قفل نمی‌شود —
        # ترد کهنه رویداد خودش را می‌بیند و می‌میرد، ترد تازه با رویداد تازه شروع می‌کند.
        self._stop = threading.Event()
        self.status = CameraStatus(camera_id=int(self.cam["id"]), state="connecting",
                                   started_at=time.time())
        self._thread = threading.Thread(target=self._safe_run, args=(self._stop,),
                                        name=f"cam-{self.cam['id']}", daemon=True)
        self._thread.start()

    def _safe_run(self, stop_ev=None):
        """Any unexpected exception must land in the status, not kill the thread silently."""
        if stop_ev is None:
            stop_ev = self._stop
        try:
            self._run(stop_ev)
        except Exception as exc:                     # pragma: no cover - defensive
            if stop_ev is self._stop:                # فقط نسل جاری وضعیت را لمس کند
                self.status.state = "error"
                self.status.last_error = f"خطای غیرمنتظرهٔ دوربین: {exc}"
                self.status.last_error_ts = time.time()

    def stop(self):
        self._stop.set()
        cap = self._cap
        if cap is not None:      # آزادکردن cap خواندنِ گیرنده را هم بیدار می‌کند تا سریع بمیرد
            try:
                cap.release()
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=6)
        self.status.state = "stopped"
        self.status.fps = 0.0
        self.status.stream_fps = 0.0
        self.status.analysis_fps = 0.0

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------ grabber ------------------------------ #
    def _latest_snapshot(self):
        with self._lock:
            return self._latest_frame, self._latest_ts

    def _grab_loop(self, cap, stop_ev=None):
        if stop_ev is None:
            stop_ev = self._stop
        """ترد گیرنده: همیشه تازه‌ترین فریم را نگه می‌دارد و FPS واقعی استریم را می‌شمارد.

        قبلاً یک ترد هم می‌گرفت هم تحلیل می‌کرد و بین تحلیل‌ها می‌خوابید؛ نتیجه:
        فریم تحلیل‌شده از بافر FFmpeg کهنه بود و FPS نمایش‌داده‌شده در واقع سرعت
        تحلیل بود نه سرعت دوربین. حالا گرفتن و تحلیل از هم جداست.
        """
        try:
            while not stop_ev.is_set():
                try:
                    ok, frame = cap.read()
                except Exception:      # a backend hiccup must not kill the grabber silently
                    ok, frame = False, None
                if not ok or frame is None:
                    if not stop_ev.is_set():
                        self.status.state = "reconnecting"
                        self.status.last_error = "جریان تصویر قطع شد — تلاش برای اتصال مجدد"
                        self.status.last_error_ts = time.time()
                    break
                ts = time.time()
                with self._lock:
                    self._latest_frame, self._latest_ts = frame, ts
                self._encode_preview(frame)   # نرخ به بیننده گره خورده؛ از ریتم تحلیل مستقل است
                self.status.frames += 1
                self.status.last_frame_ts = ts
                self.status.last_ok_ts = ts
                self._fps_n += 1
                if ts - self._fps_t0 >= 2.0:
                    self.status.stream_fps = self._fps_n / max(0.1, ts - self._fps_t0)
                    self.status.fps = self.status.stream_fps
                    self._fps_t0, self._fps_n = ts, 0
        finally:
            try:
                cap.release()
            except Exception:
                pass

    def _encode_preview(self, frame):
        """JPEG پیش‌نمایش: وقتی بینندهٔ زنده هست ~۱۱ بار در ثانیه، وگرنه ۲ بار.

        قبلاً روی تک‌تک فریم‌های استریم (۲۵ بار در ثانیه) resize+encode انجام می‌شد
        و با تردهای تشخیص برای CPU رقابت می‌کرد. حالا نرخ انکود به تعداد بیننده‌های
        MJPEG گره خورده و هر انکود تازه با یک شمارهٔ ترتیبی (seq) به استریم اعلام می‌شود."""
        now = time.time()
        with self._lock:
            gap = 0.09 if self._viewers > 0 else 0.5
        if now - self._last_jpeg_ts < gap:
            return
        try:
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (640, max(1, int(640 * h / max(1, w)))))
            # v1.22.0: کادر قرمز (در حال خواندن) / سبز (پلاک خوانده شد) دور هر پلاک
            dets = self._active_dets(now)
            if dets:
                sw, sh = self._dets_size
                k = small.shape[1] / max(1.0, float(sw))
                for d in dets:
                    b = d.get("box")
                    if not b:
                        continue
                    x1, y1, x2, y2 = [int(round(v * k)) for v in b]
                    color = (34, 197, 94) if d.get("confirmed") else (68, 68, 239)
                    cv2.rectangle(small, (x1, y1), (x2, y2), color, 2)
            okj, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if okj:
                with self._jpeg_cond:
                    self._last_jpeg, self._last_jpeg_ts = buf.tobytes(), now
                    self._jpeg_seq += 1
                    self._jpeg_cond.notify_all()
        except Exception:      # dashboard preview must never stall recognition
            pass

    # ---------------------------- smart boxes ---------------------------- #
    def set_detections(self, dets, frame_shape=None) -> None:
        with self._lock:
            self._dets = [d for d in (dets or []) if d.get("box")]
            self._dets_ts = time.time()
            if self._dets and frame_shape is not None:
                try:
                    self._dets_size = (int(frame_shape[1]), int(frame_shape[0]))
                except Exception:
                    pass

    def _active_dets(self, now: float | None = None) -> list:
        now = time.time() if now is None else now
        with self._lock:
            if not self._dets or (now - self._dets_ts) > 3.5:
                return []
            return list(self._dets)

    def _recent_decision(self, key: str, now: float, cooldown_s: float) -> bool:
        """v1.23.0: آیا همین پلاک به‌تازگی تصمیم گرفته شده است؟"""
        for k in list(self._recent_decisions):
            if now - self._recent_decisions[k] > max(30.0, cooldown_s * 2):
                self._recent_decisions.pop(k, None)
        ts = self._recent_decisions.get(key)
        return bool(ts is not None and (now - ts) < cooldown_s)

    # ------------------------------ loop ------------------------------- #
    def _run(self, stop_ev):
        cam = self.db.camera(int(self.cam["id"])) or self.cam
        interval = float(cam.get("interval_s") or 1.0)
        min_conf = float(self.db.settings().get("camera_min_conf", "0.55"))
        fails = 0
        _conf_ts = 0.0
        next_due = 0.0
        try:
            while not stop_ev.is_set():
                if cam.get("type") == "webcam":
                    # browser-side camera: the page streams frames here, nothing to open
                    stop_ev.wait(1.0)
                    continue
                # ---- (re)connect and hand the capture to the grabber thread ----
                if self._grab_thread is None or not self._grab_thread.is_alive():
                    if self._grab_thread is not None and self._cap is not None:
                        fails += 1
                        stop_ev.wait(min(1.0 + fails, 5.0))
                        if stop_ev.is_set():
                            break
                    cap = open_capture(cam["url"] or "")
                    self._cap = cap
                    if not cap.isOpened():
                        try:
                            cap.release()
                        except Exception:
                            pass
                        self._cap = None
                        fails += 1
                        self.status.state = "error"
                        self.status.last_error = ("اتصال به دوربین برقرار نشد — آدرس، "
                                                 "نام کاربری/رمز، شبکه یا روشن بودن دوربین را بررسی کنید")
                        self.status.last_error_ts = time.time()
                        stop_ev.wait(min(4 + fails * 2, 20))
                        continue
                    ok, probe = cap.read()
                    if not ok or probe is None:
                        try:
                            cap.release()
                        except Exception:
                            pass
                        self._cap = None
                        fails += 1
                        self.status.state = "error"
                        self.status.last_error = "دوربین وصل شد ولی تصویر نمی‌فرستد (فریم خالی)"
                        self.status.last_error_ts = time.time()
                        stop_ev.wait(min(4 + fails, 15))
                        continue
                    self.status.resolution = f"{probe.shape[1]}×{probe.shape[0]}"
                    self.status.state = "live"
                    self.status.last_error = ""
                    self.status.last_ok_ts = time.time()
                    fails = 0
                    self._fps_t0 = time.time()
                    self._fps_n = 0
                    self._ana_t0 = time.time()
                    self._ana_n = 0
                    with self._lock:
                        self._latest_frame, self._latest_ts = probe, time.time()
                    self._last_seen_ts = 0.0
                    self._grab_thread = threading.Thread(
                        target=self._grab_loop, args=(cap, stop_ev),
                        name=f"camgrab-{self.cam['id']}", daemon=True)
                    self._grab_thread.start()
                    next_due = 0.0

                # ---- wait for a fresh frame at/after its analysis due time ----
                frame = None
                frame_ts = 0.0
                while not stop_ev.is_set():
                    if self._grab_thread is None or not self._grab_thread.is_alive():
                        break
                    f, fts = self._latest_snapshot()
                    if f is not None and fts > self._last_seen_ts and time.time() >= next_due:
                        frame, frame_ts = f, fts
                        break
                    stop_ev.wait(0.05)
                if stop_ev.is_set():
                    break
                if frame is None:
                    continue  # گیرنده مرده است؛ بالای حلقه دوباره وصل می‌شود
                self._last_seen_ts = frame_ts
                t_an0 = time.time()
                self._encode_preview(frame)

                # ---- cheap quality gate (rate-limited like the analysis itself) ----
                try:
                    good, why = frame_quality(frame)
                except Exception:      # a gate failure must never stall the loop
                    good, why = True, ""
                if not good:
                    self.status.skipped += 1
                    self.status.extra["last_skip"] = why
                    next_due = t_an0 + 0.25
                    continue

                # ---- recognition on the freshest frame ----
                try:
                    if time.time() - _conf_ts > 5.0:
                        # the «حداقل اطمینان دوربین» setting can change while the
                        # camera runs — pick it up without restarting the worker
                        min_conf = float(self.db.settings().get("camera_min_conf", "0.55"))
                        _conf_ts = time.time()
                    d = cam.get("direction")
                    out = self.pipeline(frame, self._session, f"دوربین {cam['name']}",
                                        True, None if d == "both" else d, False, int(self.cam["id"]),
                                        None, min_conf, background=True)
                except Exception as exc:                   # never kill the worker, never hammer it
                    self.status.last_error = f"خطای پردازش: {exc}"
                    self.status.last_error_ts = time.time()
                    next_due = t_an0 + 0.5
                    continue
                if out.get("skipped_busy"):
                    # پردازشگر (قفل سراسری استنتاج) مشغول دوربین/درخواست دیگری است:
                    # این نوبت را رد کن؛ فریم کهنه در صف نمی‌ماند و ترد گیرنده آزاد می‌ماند
                    self.status.busy_skips += 1
                    next_due = t_an0 + 0.25
                    continue
                try:
                    self.set_detections(out.get("detections"), frame.shape[:2])
                except Exception:
                    pass
                _dur = time.time() - t_an0
                self._pipe_ema = _dur if self._pipe_ema is None else 0.65 * self._pipe_ema + 0.35 * _dur
                self._ana_n += 1
                if t_an0 - self._ana_t0 >= 2.0:
                    self.status.analysis_fps = self._ana_n / max(0.1, t_an0 - self._ana_t0)
                    self._ana_t0, self._ana_n = t_an0, 0
                read = out.get("read") or {}
                cooldown_s = float(cam.get("cooldown_s") or 6)
                now = time.time()
                # v1.23.0: هر خودروی تازهٔ همین فریم (اصلی یا اضافه) — خنک‌سازی فقط
                # برای همان پلاک است، پس دوربین برای خودروی دوم/سومِ صف قفل نمی‌شود.
                fresh: list[tuple[str, dict]] = []
                if read.get("status") == "confirmed" and out.get("decision"):
                    dec = out["decision"]
                    key = str(dec.get("key") or read.get("key") or out.get("canonical") or "")
                    if key and not self._recent_decision(key, now, cooldown_s):
                        fresh.append((key, dec))
                for ex in out.get("extra_plates") or []:
                    if not isinstance(ex, dict) or not ex.get("confirmed"):
                        continue
                    dec = ex.get("decision")
                    if not dec:
                        continue
                    key = str(dec.get("key") or ex.get("canonical") or "")
                    if key and not self._recent_decision(key, now, cooldown_s):
                        fresh.append((key, dec))
                if fresh:
                    # یک عکس برای همهٔ خودروهای همین فریم؛ هر رویداد تصویر خودش را می‌گیرد
                    snap = None
                    try:
                        snap = self.save_snapshot(frame, f"cam{self.cam['id']}")
                    except Exception:
                        snap = None
                    for key, dec in fresh:
                        self._recent_decisions[key] = now
                        if snap:
                            try:
                                self._link_frame({"decision": dec, "read": {"key": key}}, snap)
                            except Exception:
                                pass
                    pk, pd = fresh[0]
                    self.status.last_decision = {
                        "ts": now, "plate": pd.get("plate") or out.get("plate"),
                        "key": pk, "decision": pd,
                    }
                    if self.on_decision:
                        for key, dec in fresh:
                            try:
                                self.on_decision({"decision": dec, "read": {"status": "confirmed", "key": key},
                                                  "plate": dec.get("plate"), "canonical": key,
                                                  "camera_id": int(self.cam["id"])})
                            except Exception:
                                pass
                # فاصلهٔ تحلیل تطبیقی: دست‌کم interval کاربر، و دست‌کم زمان واقعی پردازش —
                # دوربین کند دیگر با درخواست‌های بی‌وقفه پردازشگر را خفه نمی‌کند
                # v1.25.5: پلاکِ دیده‌شده ولی تأییدنشده = خودرو هنوز در کادر است؛ فریم
                # بعدی را فوری بگیر تا رأی دوم برسد و خودروی بعدیِ صف هم جا نیفتد.
                _gap, _burst, _was_burst = schedule_gap(
                    interval, self._pipe_ema,
                    read.get("status") == "pending",
                    any(isinstance(ex, dict) and not ex.get("confirmed")
                        for ex in (out.get("extra_plates") or [])),
                    self._burst_left)
                self._burst_left = _burst
                if _was_burst:
                    self.status.burst_frames += 1
                next_due = t_an0 + _gap
        finally:
            c = self._cap
            self._cap = None
            if c is not None:
                try:
                    c.release()
                except Exception:
                    pass
            if stop_ev is self._stop and self.status.state != "stopped":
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

    # ------------------------------ live stream ------------------------------ #
    def viewer_join(self) -> None:
        with self._lock:
            self._viewers += 1
            self.status.viewers = self._viewers

    def viewer_leave(self) -> None:
        with self._lock:
            self._viewers = max(0, self._viewers - 1)
            self.status.viewers = self._viewers

    def jpeg_seq_now(self) -> int:
        with self._lock:
            return self._jpeg_seq

    def next_jpeg_since(self, seq: int, timeout: float = 10.0):
        """منتظر JPEG تازهٔ بعدی بعد از seq می‌ماند؛ برمی‌گرداند (seq, bytes|None)."""
        with self._jpeg_cond:
            if self._jpeg_seq == seq:
                self._jpeg_cond.wait(timeout=timeout)
            if self._jpeg_seq == seq:
                return seq, None
            return self._jpeg_seq, self._last_jpeg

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

    def pause_all(self) -> int:
        """نگهداشت آپدیت: همهٔ دوربین‌ها متوقف؛ تعداد خاموش‌شده برگردانده می‌شود (autostart بازمی‌گرداند)."""
        n = 0
        with self._lock:
            ws = list(self.workers.values())
            self.workers.clear()
        for w in ws:
            try:
                w.stop()
                n += 1
            except Exception:
                pass
        return n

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

    def worker(self, camera_id: int):
        """ورکر زندهٔ دوربین (برای استریم MJPEG) یا None."""
        w = self.workers.get(camera_id)
        return w if w and w.alive else None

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
