"""
server.py — FastAPI backend + static web UI for the parking LPR system.

Run:  python server.py            (or: uvicorn server:app --host 0.0.0.0 --port 8000)

Endpoints (all JSON, grouped by feature)
  POST /api/recognize          multipart file OR JSON {image_b64}  -> pipeline result
  POST /api/stream/frame       single frame for continuous scanning (browser webcam)
  POST /api/stream/reset       clear the vote buffer for a new car
  POST /api/manual             human decision for an unconfirmed read
  GET  /api/events             access log (filters: status, plate, direction, limit)
  GET  /api/stats              dashboard counters
  GET/POST/PUT/DELETE /api/residents
  GET/POST/PUT/DELETE /api/vehicles
  GET/POST/PUT/DELETE /api/permits
  GET/PUT /api/settings
  GET/POST /api/unregistered   list / resolve
  GET  /frames/<name>          snapshots (auto-deleted after retention_days)
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import struct
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Union, List, Dict, Tuple, Set

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from cameras import CameraManager
from db import DB, seed_demo, STATUS_TEXT
from error_log import ErrorLog
from decision import PlateVoter
from engine import AccessEngine, delivery_bridge
from lpr_core import PlateReader, PlateResult, fa_digits, parse_canonical, canonical_from_parts, THREADS, _iou
from lpr_v26 import YOLO26Reader

APP_VERSION = "1.27.0"
from plate_rules import check as check_plate
import archive as archive_mod
from vehicle_stats import VehicleStatsService

ROOT = Path(__file__).resolve().parent
FRAMES = ROOT / "data" / "frames"      # snapshots (relative names stored in the DB)
ARCHIVE = ROOT / "data" / "archive"    # permanent archive: by plate / by date / index.xlsx
MAX_CLIP_BYTES = 60 * 1024 * 1024      # clips kept for playback are capped (60 MB)
MAX_IMAGE_BYTES = 10 * 1024 * 1024     # uploaded/decoded images: byte cap before decode
MAX_IMAGE_PIXELS = 25_000_000          # ...and a pixel cap (decompression-bomb guard)
MAX_SOUND_BYTES = 5 * 1024 * 1024      # custom alarm sounds: 5 MB is far more than any chime needs
_MAX_B64_CHARS = ((MAX_IMAGE_BYTES + 2) // 3) * 4  # encoded size matching MAX_IMAGE_BYTES
PHOTOS = ROOT / "data" / "photos"
STATIC = ROOT / "static"
for p in (FRAMES, PHOTOS):
    p.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="سامانه هوشمند کنترل تردد پارکینگ", version="1.0")

# ── پیوند ابری (مرکز کنترل) — قفل از راه دور + رخدادها ──────────────────────
from cloud_link import CloudLink, LockState  # noqa: E402

cloud = CloudLink()


def _barrier_apply_enabled(enabled: bool) -> None:
    """راهبند را در سطح مدیر روشن/خاموش می‌کند (قفل ابری)."""
    with barrier_mgr._lock:
        barrier_mgr._enabled = bool(enabled)
        if not enabled:
            ctls = list(barrier_mgr._controllers.values())
            barrier_mgr._controllers = {}
            barrier_mgr._by_camera = {}
        else:
            ctls = []
    for ctl in ctls:
        try:
            ctl.shutdown()
        except Exception:
            pass
    if enabled:
        try:
            barrier_mgr.apply_settings()
        except Exception:
            pass


LOCK_PAGE_HTML = """<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>سامانه بسته است</title>
<style>body{font-family:Tahoma,sans-serif;background:#111827;color:#f9fafb;display:flex;
align-items:center;justify-content:center;min-height:100vh;margin:0}div{max-width:520px;padding:2rem;
text-align:center;border:1px solid #374151;border-radius:16px;background:#1f2937}
h1{font-size:1.4rem;margin:0 0 1rem}p{line-height:1.9;color:#d1d5db;margin:.4rem 0}
code{direction:ltr;display:inline-block;background:#111827;padding:.2rem .6rem;border-radius:8px;color:#93c5fd}</style>
</head><body><div><h1>🔒 سامانه از مرکز کنترل بسته شده است</h1>
<p>دسترسی به این نصب موقتاً بسته شده؛ برای باز شدن با مدیر سامانه تماس بگیرید.</p>
<p id="msg">__NOTE__</p><p>کد دستگاه: <code>__DID__</code></p>
<script>setInterval(function(){fetch('/api/lock-status',{cache:'no-store'}).then(function(r){return r.json()})
.then(function(j){if(j&&j.locked===false)location.reload()}).catch(function(){})},15000);</script>
</div></body></html>"""

DB_PATH = os.environ.get("PARKING_DB", str(ROOT / "data" / "parking.db"))
db = DB(DB_PATH)
seed_demo(db)
vehicle_stats_service = VehicleStatsService(db, FRAMES)
engine = AccessEngine(db, FRAMES)
errlog = ErrorLog(ROOT / "data" / "errors.jsonl")
from barrier import BarrierManager, sanitize_barriers  # noqa: E402  (v1.16.0 اتصال راهبند)
publish = delivery_bridge()

# camera manager needs the pipeline function, which is defined below -> wired lazily
cam_mgr: Optional[CameraManager] = None

SOUNDS = STATIC / "sounds"
SOUNDS.mkdir(parents=True, exist_ok=True)

# Windows 7 profile: Python 3.8 is the last release that runs on Windows 7,
# and the YOLO26 engine needs a newer ultralytics/Python. On Python < 3.9 the
# classic YOLO11 reader is therefore always used (see WINDOWS-7.md).
_WIN7_CLASSIC_ONLY = sys.version_info < (3, 9)

_reader: Optional[Union[PlateReader, YOLO26Reader]] = None
_reader_lock = threading.Lock()
_inference_lock = threading.Lock()   # اجرای واقعی مدل تشخیص سریال است (امنیت نخ + عدالت بین دوربین‌ها)
# (موتور انتخاب‌شده، سرعت) که بارگذاری‌اش شکست خورده است؛ تا وقتی تنظیمات
# عوض نشود دیگر تلاش نمی‌شود (وگرنه در هر فریم مدل جایگزین از اول ساخته می‌شد).
_reader_fallback_for: Optional[Tuple[str, str]] = None
_reader_fail_for: Optional[Tuple[str, str]] = None   # (engine, speed) که ساخت موتور برایش شکست خورد
_reader_fail_until = 0.0
_reader_fail_msg = ""
_READER_COOLDOWN_S = 60.0
# شمارندهٔ تشخیص‌های در حال اجرا (برای ناظر آپدیت: فقط در لحظهٔ خالی آپدیت کن)
_active_recognitions = 0
_active_lock = threading.Lock()
_voters: Dict[str, PlateVoter] = {}
_MAX_VOTERS = 512    # سقف نشست‌های رأی‌گیری: رشتهٔ نشست را هر کلاینتی می‌سازد؛ بدون سقف، حافظه آرام آرام پر می‌شد
_voters_lock = threading.Lock()
# v1.22.0: نتیجهٔ تازهٔ هر پلاک در هر نشست (برای جلوگیری از پردازش تکراری خودرو)
_plate_cache: Dict[str, list] = {}
_plate_cache_lock = threading.Lock()
# v1.23.0: ردیابی هر خودروی تصویر برای رأی‌گیری مستقل (بر اساس مکان جعبهٔ پلاک)
_plate_tracks: Dict[str, list] = {}
_plate_tracks_lock = threading.Lock()
_track_seq = 0


def get_reader():
    """Single shared reader; rebuilt when the speed profile OR the engine changes.

    engine=yolo11  -> our original 3-stage reader (lpr_core.PlateReader)
    engine=yolo26  -> the YOLO26 end2end reader (lpr_v26.YOLO26Reader)
    If the selected engine cannot load (missing model, import error) we fall back
    to the other one instead of breaking the whole app.

    v1.15.2 (سخت‌سازی صنعتی): اگر حتی ساخت موتور جایگزین هم شکست بخورد (مدل خراب/حذف‌شده)،
    شکست تا _READER_COOLDOWN_S حافظه‌دار می‌شود و فراخوانی‌های بعدی فوری رد می‌شوند —
    قبلاً هر فریم یک بار مدل را زیر قفل استنتاج از دیسک لود می‌کرد و همهٔ دوربین‌ها قفل می‌شدند.
    خوانندهٔ قبلی (حتی با پروفایل قدیمی‌تر) اگر موجود باشد سرویس می‌دهد تا تلاش بعدی ممکن شود.
    """
    global _reader, _reader_fallback_for, _reader_fail_for, _reader_fail_until, _reader_fail_msg
    st = db.settings()
    want_speed = st.get("speed_profile", "fast")
    want_engine = st.get("engine", "yolo11")
    if want_engine == "yolo26" and _WIN7_CLASSIC_ONLY:
        # Windows 7 / Python 3.8: YOLO26 (ultralytics >= 8.4) cannot run here,
        # so transparently stay on the classic engine instead of retrying a
        # doomed load on every call.
        want_engine = "yolo11"
    with _reader_lock:
        cur_engine = getattr(_reader, "engine_name", "yolo11") if _reader is not None else None
        if _reader is not None and _reader.speed == want_speed and cur_engine == want_engine:
            return _reader
        if _reader_fail_for == (want_engine, want_speed) and time.time() < _reader_fail_until:
            if _reader is not None:
                return _reader          # خوانندهٔ قبلی بهتر از توقف کامل تشخیص است
            raise RuntimeError(_reader_fail_msg or "موتور تشخیص بارگذاری نشد")
        try:
            # موتور YOLO26 قبلاً برای همین سرعت بارگذاری نشده است: به مدل جایگزین
            # موجود بچسب و دوباره تلاش نکن (در هر فریم چند مدل از دیسک ساخته می‌شد
            # و لاگ خطا پر می‌شد — روی بستهٔ بدون مدل‌های YOLO26 تشخیص قفل می‌کرد).
            if _reader_fallback_for == (want_engine, want_speed):
                if _reader is not None and _reader.speed == want_speed and cur_engine == "yolo11":
                    return _reader
                _reader = PlateReader(use_classifier=False, speed=want_speed)
            elif want_engine == "yolo26":
                try:
                    _reader = YOLO26Reader(speed=want_speed)
                    _reader_fallback_for = None
                except Exception as exc:
                    errlog.add("تشخیص", "موتور YOLO26 بارگذاری نشد — موتور اصلی فعال شد", str(exc), code="engine")
                    _reader_fallback_for = (want_engine, want_speed)
                    _reader = PlateReader(use_classifier=False, speed=want_speed)
            else:
                _reader = PlateReader(use_classifier=False, speed=want_speed)
        except Exception as exc:
            _reader_fail_for = (want_engine, want_speed)
            _reader_fail_until = time.time() + _READER_COOLDOWN_S
            _reader_fail_msg = f"{type(exc).__name__}: {exc}"
            errlog.add("تشخیص", "موتور تشخیص بارگذاری نشد", _reader_fail_msg, code="engine")
            if _reader is not None:
                return _reader          # سرویس تنزل‌یافته با خوانندهٔ قبلی ادامه پیدا کند
            raise RuntimeError(_reader_fail_msg) from exc
        _reader_fail_for = None
        _reader_fail_msg = ""
        return _reader


def _reader_is_broken() -> bool:
    """True وقتی آخرین تلاش بارگذاری موتور شکست خورده و هنوز در مهلت خنک‌سازی هستیم."""
    return _reader is None and _reader_fail_for is not None and time.time() < _reader_fail_until

def get_voter(session: str) -> PlateVoter:
    st = db.settings()
    win = int(st.get("vote_window", "12") or 12)
    with _voters_lock:
        v = _voters.get(session)
        if (v is None
                or str(v.min_agree) != st.get("min_agree", "2")
                or abs(v.min_score - float(st.get("min_score", "0.62"))) > 1e-9
                or getattr(v, "window", 12) != win):
            v = PlateVoter(min_agree=int(st.get("min_agree", "2")),
                           window=win,
                           min_score=float(st.get("min_score", "0.62")))
            _voters[session] = v
        if session in _voters:
            _voters[session] = _voters.pop(session)   # LRU: تازه‌ترین در انتها
        while len(_voters) > _MAX_VOTERS:
            _voters.pop(next(iter(_voters)))          # قدیمی‌ترین نشست را حذف کن
        return v


def reset_session_votes(session: str) -> None:
    """v1.23.0: همهٔ رأی‌گیرهای نشست (اصلی و هر خودرو) پاک می‌شوند."""
    prefix = session + "#"
    with _voters_lock:
        for k in [k for k in _voters if k == session or k.startswith(prefix)]:
            _voters[k].reset()
    with _plate_tracks_lock:
        _plate_tracks.pop(session, None)
    with _plate_cache_lock:
        _plate_cache.pop(session, None)


def _track_voter_for(session: str, r: PlateResult) -> PlateVoter:
    """v1.23.0: رأی‌گیر مستقل برای هر خودروی تصویر.

    هر خودرو از روی مکان جعبهٔ پلاکش در فریم‌های پشت‌سرهم دنبال می‌شود تا رأی‌های
    دو خودروی هم‌زمان با هم قاطی نشود و با تغییر پلاک اصلی (بزرگ‌تر/نزدیک‌تر)
    شمارش خودروی قبلی از صفر شروع نشود.
    """
    box = getattr(r, "plate_box", None)
    if not box:
        return get_voter(f"{session}#k{r.canonical}")
    global _track_seq
    now = time.time()
    with _plate_tracks_lock:
        tracks = [t for t in _plate_tracks.get(session, []) if now - t["ts"] <= 8.0]
        best = None
        best_iou = 0.25
        for t in tracks:
            iou = _iou(box, t["box"])
            if iou > best_iou:
                best, best_iou = t, iou
        if best is None:
            _track_seq += 1
            best = {"id": _track_seq, "box": tuple(int(v) for v in box), "ts": now}
            tracks.append(best)
        else:
            best["box"] = tuple(int(v) for v in box)
            best["ts"] = now
        _plate_tracks[session] = tracks[-24:]
        tid = best["id"]
    return get_voter(f"{session}#t{tid}")


def ensure_dirs() -> None:
    """data/ and its subfolders can be deleted while the server is running
    (cleanup scripts, antivirus, the user emptying the folder). Every write path
    calls this first, so a missing folder self-heals instead of raising 500."""
    for p in (FRAMES, PHOTOS, FRAMES.parent):
        p.mkdir(parents=True, exist_ok=True)


def save_frame(img: np.ndarray, prefix: str = "f") -> str:
    """Save a snapshot; the returned name is *relative to the frames dir*."""
    ensure_dirs()
    name = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.jpg"
    cv2.imwrite(str(FRAMES / name), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return name


def decode_image(data: bytes) -> np.ndarray:
    if not data:
        raise HTTPException(400, "تصویر ارسالی خالی است")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "حجم تصویر بیشتر از حد مجاز (۱۰ مگابایت) است")
    # PNG IHDR carries the pixel dimensions in plain sight (bytes 16..24) — check
    # it even for a truncated file Pillow would refuse to identify.
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        bw, bh = struct.unpack(">II", data[16:24])
        if bw * bh > MAX_IMAGE_PIXELS:
            raise HTTPException(413, "ابعاد تصویر بیشتر از حد مجاز است")
    # Inspect the header *before* cv2 allocates the full bitmap: a tiny file can
    # claim gigapixels (decompression bomb), and by the time imdecode returns the
    # memory is already spent. Pillow is a hard dependency and parses headers
    # lazily; formats it cannot parse fall through to the post-decode check.
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
        if w <= 0 or h <= 0 or w * h > MAX_IMAGE_PIXELS:
            raise HTTPException(413, "ابعاد تصویر بیشتر از حد مجاز است")
    except HTTPException:
        raise
    except Exception:
        pass
    try:
        arr = np.frombuffer(data, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is None:
        raise HTTPException(400, "تصویر قابل خواندن نیست — فایل باید JPG یا PNG باشد")
    h, w = img.shape[:2]
    if w * h > MAX_IMAGE_PIXELS:
        raise HTTPException(413, "ابعاد تصویر بیشتر از حد مجاز است")
    return img


async def _read_upload_capped(file: UploadFile, max_bytes: int, what: str = "تصویر") -> bytes:
    """Stream an upload into memory with a hard cap.

    ``await file.read()`` alone would happily buffer a multi-GB body before any
    size check ever runs; counting per chunk rejects it at the cap instead.
    """
    chunks: List[bytes] = []
    size = 0
    while True:
        block = await file.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > max_bytes:
            raise HTTPException(413, f"حجم {what} بیشتر از حد مجاز است")
        chunks.append(block)
    return b"".join(chunks)


def _public_event(e: dict) -> dict:
    e = dict(e)
    e["status_text"] = STATUS_TEXT.get(e.get("status"), "—")
    e["display"] = e.get("plate_display") or e.get("plate_key") or ""
    return e


# --------------------------------------------------------------------------- #
# recognition                                                                 #
# --------------------------------------------------------------------------- #
def _reader_read_all(img: np.ndarray, background: bool, session: Optional[str] = None):
    """v1.22.0: خواندن همهٔ پلاک‌های تصویر زیر قفل سراسری استنتاج.

    خروجی: لیست PlateResult (برای هر خودرو یک نتیجه) یا None اگر پردازشگر مشغول بود
    (حالت پس‌زمینه هرگز در صف نمی‌ماند). نتیجهٔ همین فریم برای نشست ذخیره می‌شود تا
    خودرویی که چند فریم جلوی دوربین مانده دوباره کاراکترخوانی نشود.
    """
    if background:
        if not _inference_lock.acquire(blocking=False):
            return None
    else:
        _inference_lock.acquire()
    try:
        rd = get_reader()
        reuse = None
        if session:
            with _plate_cache_lock:
                reuse = list(_plate_cache.get(session, ()))
        if hasattr(rd, "read_all"):
            try:
                results = rd.read_all(img, reuse=reuse)
            except TypeError:
                results = rd.read_all(img)
        else:                       # خوانندهٔ جایگزین در تست‌ها فقط read دارد
            one = rd.read(img)
            results = [one] if one is not None else []
        results = [r for r in (results or []) if r is not None]
        if session and results:
            ts = time.time()
            for r in results:
                try:
                    r._seen_ts = ts
                except Exception:
                    pass
            with _plate_cache_lock:
                _plate_cache[session] = results[:12]
                if session in _plate_cache:
                    _plate_cache[session] = _plate_cache.pop(session)
                while len(_plate_cache) > _MAX_VOTERS:
                    _plate_cache.pop(next(iter(_plate_cache)))
        return results
    finally:
        _inference_lock.release()


def _reader_read(img: np.ndarray, background: bool):
    """سازگاری: بهترین نتیجهٔ تصویر (همان رفتار قبلی)."""
    results = _reader_read_all(img, background)
    if results is None:
        return None
    if not results:
        out = PlateResult()
        out.error = "plate_not_found"
        out.crop_reasons.append("plate_not_found")
        return out
    return results[0]


def _plate_confirmed(r: PlateResult) -> bool:
    """قرائت کامل و با اطمینان کافی — همان آستانه‌های پیش‌فرض رأی‌گیر.

    v1.25.2: آستانهٔ کاراکتر از ۰٫۵ به ۰٫۵۵ رسید تا با `PlateVoter.min_char_conf`
    و مسیر تک‌فریم یکی باشد؛ قبلاً یک عکس می‌توانست برای پلاک اصلی سخت‌گیرتر از
    پلاک دومِ همان تصویر باشد.
    """
    try:
        return bool(not r.error and r.canonical and len(r.chars) == 8
                    and r.plate_conf >= 0.45 and all(c.conf >= 0.55 for c in r.chars))
    except Exception:
        return False


def _detection_dict(r: PlateResult) -> Dict[str, Any]:
    ok = _plate_confirmed(r)
    return {
        "plate": r.plate,
        "canonical": r.canonical,
        "plate_type": getattr(r, "plate_type", "") or "شخصی",
        "conf": round(float(r.plate_conf or 0.0), 3),
        "box": list(r.plate_box) if r.plate_box else None,
        "vehicle_box": list(r.vehicle_box) if r.vehicle_box else None,
        "confirmed": ok,
        "status": "confirmed" if ok else "pending",
        "error": r.error,
    }


def _run_pipeline(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    """Wrapper: شمارندهٔ تشخیص فعال برای ناظر آپدیت خودکار (supervisor.py)."""
    global _active_recognitions
    with _active_lock:
        _active_recognitions += 1
    try:
        return _run_pipeline_inner(*args, **kwargs)
    finally:
        with _active_lock:
            _active_recognitions -= 1


def _run_pipeline_inner(img: np.ndarray, session: str, camera: str, commit: bool,
                  force_direction: Optional[str] = None, single: bool = False,
                  camera_id: Optional[int] = None, snapshot_name: Optional[str] = None,
                  min_conf: Optional[float] = None, background: bool = False) -> Dict[str, Any]:
    t0 = time.time()
    try:
        results = _reader_read_all(img, background, session)
    except Exception as exc:
        errlog.add("تشخیص", "خواندن تصویر ممکن نشد", str(exc), code="frame_read")
        raise HTTPException(500, "خواندن تصویر ممکن نشد — دوباره تلاش کنید")
    if results is None:   # پس‌زمینه و پردازشگر مشغول بود ← این نوبت رد شود، بدون خطا و بدون صف
        return {"read": {}, "plate": None, "canonical": "", "plate_conf": 0.0,
                "elapsed_ms": 0, "crop_reasons": [], "error": "busy",
                "car_photo": None, "owner_photo": None, "decision": None,
                "skipped_busy": True}
    if not results:
        _empty = PlateResult()
        _empty.error = "plate_not_found"
        _empty.crop_reasons.append("plate_not_found")
        results = [_empty]
    res = results[0]
    # per-camera minimum plate confidence (set from the camera dialog). Below it the
    # frame is ignored, so a noisy camera does not accumulate low-quality votes.
    if min_conf is not None:
        for _r in results:
            if _r.plate_conf < min_conf:
                _r.crop_reasons.append("below_camera_min_conf")
                _r.chars = []
                _r.canonical = ""
                _r.error = _r.error or "low_plate_confidence"
    detections = [_detection_dict(_r) for _r in results]
    # v1.23.0: رأی‌گیری مستقل برای هر خودروی تصویر. قبلاً فقط پلاک اصلی با یک
    # رأی‌گیر مشترک رأی می‌گرفت؛ با دو یا سه خودروی هم‌زمان، رأی‌ها قاطی می‌شد یا
    # با عوض‌شدن پلاک اصلی شمارش از صفر شروع می‌شد و فقط خودروی اول ثبت می‌شد.
    per_result: list[tuple[PlateResult, Any, Optional[PlateVoter]]] = []
    primary_voter: Optional[PlateVoter] = None
    voter = None
    read = None
    if not single:
        for _r in results:
            _rd = None
            _v = None
            if _r.canonical and not _r.error:
                _v = _track_voter_for(session, _r)
                _rd = _v.add(_r)
            elif _r is res:
                _v = get_voter(session)
                _rd = _v.add(_r)
            per_result.append((_r, _rd, _v))
        # پلاکی که همین حالا تأیید شده اولویت تصمیم/نمایش است؛ وگرنه همان پلاک اول
        for _r, _rd, _v in per_result:
            if _rd is not None and _rd.status == "confirmed":
                res, read, primary_voter = _r, _rd, _v
                break
        else:
            res, read, primary_voter = per_result[0]
    if single:
        # v1.25.2 — «تک‌فریم» یعنی همان قاعده‌های چندفریمی با یک قرائت، نه یک مسیر
        # آسان‌گیرِ جدا. قبلاً این‌جا نتیجهٔ رأی‌گیر با شرط سخت‌کدشده‌ای (پلاک ≥ ۰٫۴۵ و
        # کاراکترها ≥ ۰٫۵۵) به confirmed ارتقا می‌یافت، حتی وقتی امتیاز از `min_score`
        # تنظیم‌شده پایین‌تر بود؛ یعنی «حداقل اطمینان تصمیم» برای عکس آپلودی داشبورد
        # عملاً بی‌اثر بود (خلاف README). حالا فقط خودِ رأی‌گیر تصمیم می‌گیرد و
        # عکس کم‌اطمینان در حالت «در انتظار» می‌ماند تا اپراتور دستی تأیید کند.
        voter = PlateVoter(min_agree=1, min_score=float(db.settings().get("min_score", "0.62")))
        read = voter.add(res)
        primary_voter = voter
        per_result = [(res, read, voter)]
    if res.error == "low_plate_confidence" and read.status != "confirmed":
        read.reason = "اطمینان تشخیص پلاک برای این دوربین کافی نیست"
    out: Dict[str, Any] = {
        "read": read.to_dict(),
        "plate": read.plate or res.plate,
        "canonical": read.key or res.canonical,
        "plate_conf": round(res.plate_conf, 3),
        "elapsed_ms": int((time.time() - t0) * 1000),
        "crop_reasons": res.crop_reasons,
        "error": res.error,
        "plate_type": getattr(res, "plate_type", "") or "شخصی",
        "image_size": [int(img.shape[1]), int(img.shape[0])],
        "plates": [
            {
                "plate": _r.plate,
                "canonical": _r.canonical,
                "plate_type": getattr(_r, "plate_type", "") or "شخصی",
                "plate_conf": round(float(_r.plate_conf or 0.0), 3),
                "plate_box": list(_r.plate_box) if _r.plate_box else None,
                "confirmed": _plate_confirmed(_r),
                "error": _r.error,
            }
            for _r in results
        ],
        "detections": detections,
        "extra_plates": [],
        "car_photo": None,
        "owner_photo": None,
    }
    if len(read.candidates) > 1:
        out["ambiguous"] = read.candidates[:3]

    def _extras_for() -> List[Dict[str, Any]]:
        """v1.22.0/1.23.0: تصمیم برای خودروهای دیگرِ همان تصویر.

        رأی هر خودرو در همین فریم (یک بار) در رأی‌گیر مستقل خودش ثبت شده است؛
        این‌جا فقط تصمیم همان رأی‌ها ساخته می‌شود.
        """
        extra: List[Dict[str, Any]] = []
        items = per_result if not single else [(r, None, None) for r in results]
        for _r, _rd, _v in items:
            if _r is res or not _r.canonical or _r.error:
                continue
            item: Dict[str, Any] = {
                "plate": _r.plate, "canonical": _r.canonical,
                "plate_type": getattr(_r, "plate_type", "") or "شخصی",
                "plate_conf": round(float(_r.plate_conf or 0.0), 3),
                "plate_box": list(_r.plate_box) if _r.plate_box else None,
                "confirmed": False, "decision": None,
            }
            try:
                if single:
                    # v1.25.2 — پلاک‌های دیگرِ همان عکس هم فقط با آستانه‌های رأی‌گیر
                    # تأیید می‌شوند (قبلاً با آستانهٔ جدا و بدون min_score).
                    _v = PlateVoter(min_agree=1, min_score=float(db.settings().get("min_score", "0.62")))
                    _rd = _v.add(_r)
                elif _rd is None:
                    continue
                item["confirmed"] = _rd.status == "confirmed"
                if _rd.status == "confirmed":
                    if commit:
                        _dd = engine.decide(_rd.key, _rd.plate or _r.plate, confidence=_rd.score,
                                            camera=camera, source="auto-single" if single else "auto",
                                            camera_id=camera_id)
                        item["decision"] = _dd.to_dict()
                        item["status"] = _dd.status
                    if not single and _v is not None:
                        _v.commit(_rd.key)
            except Exception:
                pass
            extra.append(item)
        return extra

    if read.status != "confirmed":
        # Fail closed: never authorise on an unconfirmed read.
        out["decision"] = None
        if commit:
            out["extra_plates"] = _extras_for()
        return out

    grammar = check_plate(read.key)
    out["grammar"] = {"ok": grammar.ok, "type": grammar.plate_type,
                      "province": grammar.province, "code": grammar.parts.get("code", ""),
                      "errors": grammar.errors,
                      "warnings": grammar.warnings}

    if not commit:
        # preview only: show what *would* happen, without writing an event
        d = engine.decide(read.key, read.plate, confidence=read.score, camera=camera,
                          source="auto", force_direction=force_direction, log=False)
        out["decision"] = d.to_dict()
        out["owner_photo"] = (d.resident or {}).get("photo") if d.status == 1 else None
        if not single and primary_voter is not None:
            primary_voter.commit(read.key)      # v1.9.2: the next different plate starts a fresh count
        out["extra_plates"] = _extras_for()
        return out

    frame_name = plate_crop = None
    # v1.9.2 — the vote buffer now survives a decision, so a car standing in front of
    # the camera reaches this point on EVERY frame. We must not write a new snapshot
    # (and a new crop) each time: a lingering car would fill the disk with hundreds
    # of identical pictures. Duplicate sightings reuse the picture of the real event.
    last_ev = db.last_event(read.key, status=None)
    reuse = None
    if last_ev and last_ev.get("frame") and (FRAMES / Path(str(last_ev["frame"])).name).exists():
        reuse = last_ev
    # خواننده همین حالا با موفقیت اجرا شده؛ فراخوانی دوبارهٔ get_reader وسط خط‌لوله
    # (v1.15.2) می‌توانست با تغییر پروفایل وسط درخواست، مدل را از نو بسازد یا خطای بارگذاری بدهد.
    if reuse is not None and not single:
        frame_name = reuse.get("frame")
        plate_crop = reuse.get("plate_crop")
    else:
        frame_name = snapshot_name or save_frame(img, "evt")
        if read.best is not None and read.best.crop is not None:
            plate_crop = save_frame(read.best.crop, "plt")
    try:
        d = engine.decide(read.key, read.plate, confidence=read.score, camera=camera,
                          frame=frame_name, plate_crop=plate_crop,
                          force_direction=force_direction,
                          source="auto-single" if single else "auto",
                          camera_id=camera_id)
    except Exception as exc:
        errlog.add("تصمیم", "ثبت تصمیم ممکن نشد", str(exc), code="server")
        raise HTTPException(500, "ثبت تصمیم ممکن نشد — دوباره تلاش کنید")
    out["decision"] = d.to_dict()
    out["frame"] = frame_name
    out["plate_crop"] = plate_crop
    out["car_photo"] = frame_name                       # the car's own snapshot (for the operator)
    owner_photo = (d.resident or {}).get("photo") if d.status == 1 else None
    out["owner_photo"] = owner_photo                    # registered owner photo (if any)
    publish({"event": "decision", "plate": read.key, "status": d.status,
             "direction": d.direction, "open": bool(d.status == 1)})
    try:
        # v1.16.0: تصمیم تأییدشده به راهبندهای متصل به دوربین می‌رسد؛
        # سیاست خودکار هر راهبند وضعیت‌های مجاز/غیرمجاز/ثبت‌نشده را جداگانه تعیین می‌کند.
        barrier_mgr.on_decision(camera_id, d.direction, d.status == 1, read.key, status=d.status)
    except Exception:
        pass          # راهبند هرگز پاسخ تشخیص را نمی‌شکند
    try:
        # v1.26.3: خلاصهٔ رخداد برای مرکز کنترل (جست‌وجوی پلاک بین دستگاه‌ها) — فقط اگر cloud.json فعال باشد
        cloud.submit_event(read.key, read.plate, d.status,
                           direction=d.direction or "", camera=camera)
    except Exception:
        pass
    if single:
        out["single_frame"] = True
    elif primary_voter is not None:
        primary_voter.commit(read.key)          # v1.9.2: same car keeps counting, a new car starts fresh
    out["extra_plates"] = _extras_for()
    # v1.9.2 — the vote buffer is NOT cleared here on purpose.
    # It used to be reset after every committed decision, so the very next frame
    # of the SAME car in front of the SAME camera started counting from zero:
    # the verdict flickered (مجاز → در انتظار خودرو → مجاز …) and the operator
    # saw «در انتظار خودرو» again while the car was still standing there.
    # The buffer is a 12-frame sliding window, so old votes fall out by
    # themselves; explicit resets happen through /api/stream/reset (new car).
    return out


cam_mgr = CameraManager(db, _run_pipeline, save_frame)
barrier_mgr = BarrierManager(db, errlog)
db._session_reset_hook = reset_session_votes


@app.on_event("startup")
def _startup():
    try:
        ensure_dirs()
    except Exception:
        pass
    try:
        fixed = db.heal_settings()
        if fixed:
            print("[startup] settings healed:", ", ".join(f"{k}={v}" for k, v in fixed.items()))
    except Exception as e:  # never block startup on a settings repair
        print("[startup] settings heal skipped:", e)
    # مرکز کنترل: اولین ارزیابی سیاست، بعد شروع حلقهٔ پس‌زمینه؛ اگر بسته بود، راهبند از ابتدا خاموش
    try:
        st = cloud.refresh_policy()
        cloud.start_background()
        threading.Thread(target=_cloud_enforcer, daemon=True, name="cloud-enforcer").start()
        if cloud.enabled:
            print("[startup] cloud control:", "LOCKED (%s)" % st.reason if st.locked else "unlocked")
    except Exception as e:
        print("[startup] cloud control skipped:", e)
    cam_mgr.autostart()
    try:
        barrier_mgr.apply_settings()
    except Exception as e:  # راهبند هرگز نباید استارت سرور را بخواباند
        print("[startup] barrier init skipped:", e)


@app.on_event("shutdown")
def _shutdown():
    try:
        barrier_mgr.shutdown()
    except Exception:
        pass
    if cam_mgr:
        cam_mgr.stop_all()
    try:
        cloud.stop_background()
        cloud.flush_events()
    except Exception:
        pass


# ── قفل ابری: میان‌افزار + وضعیت برای صفحهٔ قفل ──────────────────────────────
_LOCK_BYPASS = ("/api/health", "/api/lock-status")


@app.get("/api/lock-status")
def lock_status():
    st = cloud.state()
    return {"locked": bool(cloud.locked), "reason": st.reason, "note": st.note,
            "device_id": cloud.device_id, "cloud_enabled": bool(cloud.enabled)}


@app.middleware("http")
async def _cloud_lock_middleware(request, call_next):
    if cloud.locked and request.url.path not in _LOCK_BYPASS:
        html = LOCK_PAGE_HTML.replace("__NOTE__", cloud.state().note or "بدون توضیح")
        html = html.replace("__DID__", cloud.device_id)
        return HTMLResponse(html, status_code=503,
                            headers={"Cache-Control": "no-store"})
    return await call_next(request)


def _cloud_enforcer() -> None:
    """گذارهای قفل/آزاد را به راهبند اعمال می‌کند (خاموش هنگام قفل، بازسازی هنگام آزاد)."""
    last: Optional[bool] = None
    while True:
        try:
            locked = bool(cloud.locked)
            if last is None or locked != last:
                _barrier_apply_enabled(not locked)
                last = locked
        except Exception:
            pass
        time.sleep(20)


# --------------------------------------------------------------------------- #
# cameras (IP / RTSP / HTTP / MJPEG / file)                                   #
# --------------------------------------------------------------------------- #
class CameraIn(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    url: Optional[str] = None
    direction: Optional[str] = None
    enabled: Optional[int] = None
    interval_s: Optional[float] = None
    cooldown_s: Optional[float] = None
    note: Optional[str] = None


_URL_SCHEMES = ("rtsp://", "rtsps://", "http://", "https://", "rtmp://")


def _clean_url(url: Optional[str]) -> str:
    return str(url or "").strip().strip('"\'').strip()


def _guess_type(url: str) -> str:
    u = _clean_url(url).lower()
    if u.startswith(("rtsp://", "rtsps://", "rtmp://")):
        return "rtsp"
    if u.startswith(("http://", "https://")):
        if u.endswith((".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v")) or "/video" in u:
            return "mjpeg" if "/video" in u or "mjpeg" in u or "mjpg" in u else "http"
        return "mjpeg" if ("mjpeg" in u or "mjpg" in u or "video" in u) else "http"
    return ""


def _check_url(kind: Optional[str], url: str) -> Optional[str]:
    """Return a Persian error message, or None when the URL looks usable."""
    if not url:
        if (kind or "") == "webcam":
            return None
        return "آدرس دوربین الزامی است"
    if " " in url:
        return "در آدرس دوربین نباید فاصله باشد"
    low = url.lower()
    if low.isdigit():
        return None                                  # local webcam index
    if low.startswith(("file://", "javascript:", "data:", "ftp://")) or not low.startswith(_URL_SCHEMES):
        return ("آدرس دوربین باید با rtsp:// یا http:// شروع شود — "
                "مثل http://192.168.1.45:8080/video یا rtsp://user:pass@192.168.1.64:554/Streaming/Channels/101")
    host = low.split("://", 1)[1].split("/", 1)[0]
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    if not host or host.startswith(":") or "." not in host and host != "localhost" and ":" not in host:
        return "آدرس دوربین کامل نیست — IP یا نام دستگاه را درست بنویسید"
    return None


def _mask_url(url: Optional[str]) -> str:
    """Hide the password part of rtsp://user:pass@host for the list view."""
    if not url:
        return ""
    try:
        import re
        return re.sub(r"(://[^:/@]+):[^@]+@", r"\1:***@", url)
    except Exception:
        return url


@app.get("/api/cameras")
def cameras_list(reveal: int = 0):
    out = []
    for c in db.cameras():
        c = dict(c)
        st = cam_mgr.status(int(c["id"])) if cam_mgr else {"state": "stopped"}
        c["status"] = st
        c["running"] = st.get("state") in ("live", "connecting", "reconnecting")
        st["running"] = c["running"]
        if not reveal:
            c["url"] = _mask_url(c["url"])
        out.append(c)
    return out


def _check_camera(body: CameraIn) -> None:
    if body.type is not None and body.type not in VALID_CAM_TYPES:
        raise HTTPException(400, "نوع دوربین نامعتبر است")
    if body.direction is not None and body.direction not in VALID_CAM_DIRS:
        raise HTTPException(400, "جهت دوربین نامعتبر است")
    if body.interval_s is not None and not (0.1 <= float(body.interval_s) <= 60):
        raise HTTPException(400, "فاصله تحلیل باید بین ۰٫۱ تا ۶۰ ثانیه باشد")
    if body.cooldown_s is not None and not (0 <= float(body.cooldown_s) <= 600):
        raise HTTPException(400, "توقف بعد از تصمیم باید بین ۰ تا ۶۰۰ ثانیه باشد")


@app.post("/api/cameras")
def cameras_create(body: CameraIn):
    _check_camera(body)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "نام دوربین الزامی است")
    url = _clean_url(body.url)
    kind = body.type
    if not kind:                              # let the URL decide when the UI did not say
        kind = _guess_type(url) or ("webcam" if not url else "rtsp")
    msg = _check_url(kind, url)
    if msg:
        raise HTTPException(400, msg)
    cid = db.add_camera(name, kind, url, body.direction or "entry",
                        body.enabled if body.enabled is not None else 1,
                        body.interval_s or 1.0, body.cooldown_s or 6.0, body.note or "")
    return {"id": cid, "ok": True}


@app.put("/api/cameras/{cid}")
def cameras_update(cid: int, body: CameraIn):
    if not db.camera(cid):
        raise HTTPException(404, "دوربین یافت نشد")
    _check_camera(body)
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    if "url" in data and "***" in str(data["url"]):
        data.pop("url")                      # masked value came back from the UI: keep the real one
    if "url" in data:
        data["url"] = _clean_url(data["url"])
        msg = _check_url(data.get("type"), data["url"])
        if msg:
            raise HTTPException(400, msg)
    if "name" in data and not str(data["name"]).strip():
        raise HTTPException(400, "نام دوربین الزامی است")
    db.update_camera(cid, **data)
    # restart the worker so new settings take effect immediately
    if cam_mgr and cam_mgr.status(cid).get("state") in ("live", "connecting", "reconnecting", "error"):
        cam_mgr.stop(cid)
        cam = db.camera(cid)
        if cam and cam["enabled"] and cam["type"] != "webcam":
            cam_mgr.start(cid)
    return {"ok": True}


@app.delete("/api/cameras/{cid}")
def cameras_delete(cid: int):
    if not db.camera(cid):
        raise HTTPException(404, "دوربین یافت نشد")
    if cam_mgr:
        cam_mgr.stop(cid)
    db.remove_camera(cid)
    return {"ok": True}


@app.post("/api/cameras/{cid}/start")
def cameras_start(cid: int):
    cam = db.camera(cid)
    if not cam:
        raise HTTPException(404, "دوربین یافت نشد")
    if cam["type"] == "webcam":
        return {"ok": True, "status": {"camera_id": cid, "state": "browser"}}
    msg = _check_url(cam.get("type"), _clean_url(cam.get("url")))
    if msg:
        raise HTTPException(400, msg)
    try:
        st = cam_mgr.start(cid)
    except Exception as exc:
        errlog.add("دوربین", "شروع دوربین ممکن نشد", str(exc), code="cam_connect")
        raise HTTPException(500, f"شروع دوربین ممکن نشد: {exc}")
    return {"ok": True, "status": st.to_dict()}


@app.post("/api/cameras/{cid}/stop")
def cameras_stop(cid: int):
    if not db.camera(cid):
        raise HTTPException(404, "دوربین یافت نشد")
    st = cam_mgr.stop(cid)
    return {"ok": True, "status": st.to_dict()}


@app.get("/api/cameras/{cid}/status")
def cameras_status(cid: int):
    """Lightweight live status: used by the dashboard to show «وصل شد / قطع شد»
    without downloading the whole camera list every couple of seconds."""
    cam = db.camera(cid)
    if not cam:
        raise HTTPException(404, "دوربین یافت نشد")
    st = cam_mgr.status(cid) if cam_mgr else {"camera_id": cid, "state": "stopped"}
    st["running"] = st.get("state") in ("live", "connecting", "reconnecting")
    return st


@app.post("/api/cameras/{cid}/test")
def cameras_test(cid: int):
    """Try to grab one frame from the camera right now (useful while adding it)."""
    cam = db.camera(cid)
    if not cam:
        raise HTTPException(404, "دوربین یافت نشد")
    msg = _check_url(cam.get("type"), _clean_url(cam.get("url")))
    if msg:
        return {"ok": False, "error": msg}
    t0 = time.time()
    try:
        img = cam_mgr.snapshot(cid)
    except Exception as exc:
        img, why = None, str(exc)
    else:
        why = ""
    if img is None:
        detail = why or "اتصال برقرار نشد یا فریمی دریافت نشد"
        errlog.add("دوربین", f"تست دوربین «{cam['name']}» ناموفق بود", detail, code="cam_connect")
        return {"ok": False, "error": "اتصال برقرار نشد — آدرس، رمز، شبکه یا روشن بودن دوربین را بررسی کنید",
                "detail": detail}
    name = save_frame(img, "snap")
    return {"ok": True, "elapsed_ms": int((time.time() - t0) * 1000),
            "resolution": f"{img.shape[1]}×{img.shape[0]}", "frame": name}


@app.get("/api/cameras/{cid}/frame")
def cameras_frame(cid: int):
    """Latest JPEG frame of a running camera worker (used by the dashboard grid)."""
    jpg = cam_mgr.jpeg(cid) if cam_mgr else None
    if not jpg:
        raise HTTPException(404, "فریمی موجود نیست")
    return Response(content=jpg, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.get("/api/cameras/{cid}/stream")
async def cameras_stream(cid: int, request: Request):
    """استریم زندهٔ MJPEG: هر فریم تازه همان لحظه ارسال می‌شود (بدون پولینگ مرورگر)."""
    w = cam_mgr.worker(cid) if cam_mgr else None
    if w is None:
        raise HTTPException(404, "دوربین در حال اجرا نیست")

    async def gen():
        w.viewer_join()
        seq = w.jpeg_seq_now()
        try:
            while True:
                if await request.is_disconnected():
                    break
                seq2, jpg = await asyncio.to_thread(w.next_jpeg_since, seq, 1.0)
                if not jpg:      # فریم تازه‌ای نیامد؛ اتصال زنده می‌ماند
                    continue
                seq = seq2
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
        finally:
            w.viewer_leave()

    return StreamingResponse(
        gen(), media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/cameras/{cid}/snapshot")
def cameras_snapshot(cid: int):
    """One fresh JPEG grabbed right now (works even when the worker is stopped).
    The UI uses it as a fallback when the live thumbnail has not arrived yet, so a
    camera tile never stays as an empty black box."""
    cam = db.camera(cid)
    if not cam:
        raise HTTPException(404, "دوربین یافت نشد")
    try:
        img = cam_mgr.snapshot(cid)
    except Exception:
        img = None
    if img is None:
        raise HTTPException(404, "فریمی موجود نیست")
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise HTTPException(500, "ساخت تصویر ممکن نشد")
    return Response(content=buf.tobytes(), media_type="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.post("/api/cameras/{cid}/recognize")
def cameras_recognize(cid: int, direction: Optional[str] = None):
    """Grab one frame from the camera and run it through the pipeline right now."""
    cam = db.camera(cid)
    if not cam:
        raise HTTPException(404, "دوربین یافت نشد")
    try:
        img = cam_mgr.snapshot(cid)
    except Exception as exc:
        errlog.add("دوربین", f"گرفتن تصویر از «{cam['name']}» ممکن نشد", str(exc), code="cam_no_frame")
        raise HTTPException(400, "فریمی از دوربین دریافت نشد")
    if img is None:
        errlog.add("دوربین", f"گرفتن تصویر از «{cam['name']}» ممکن نشد",
                   "دوربین جواب نداد یا تصویر نمی‌فرستد", code="cam_no_frame")
        raise HTTPException(400, "فریمی از دوربین دریافت نشد — اتصال دوربین را با دکمهٔ «تست» بررسی کنید")
    snap = save_frame(img, f"cam{cid}")
    st = db.settings()
    out = _run_pipeline(img, f"cam-{cid}", f"دوربین {cam['name']}", True,
                        direction or (cam["direction"] if cam["direction"] != "both" else None),
                        camera_id=cid, snapshot_name=snap,
                        min_conf=float(st.get("camera_min_conf", "0.55")))
    if not out.get("decision") and out.get("read", {}).get("status") != "confirmed":
        errlog.add("تشخیص", "در تصویر دوربین پلاکی خوانده نشد",
                   (out.get("read", {}).get("reason") or "پلاک واضح نبود"),
                   code="frame_read", severity="warn")
    return out


# --------------------------------------------------------------------------- #
# sounds: list, upload, preview, delete, select per state                     #
# --------------------------------------------------------------------------- #
class SoundStateIn(BaseModel):
    state: int                       # 0 | 1 | 2
    file: str


@app.get("/api/sounds")
def sounds_list():
    st = db.settings()
    builtin = sorted([p.name for p in SOUNDS.glob("*.wav") if p.name.startswith(("confirm_", "denied_", "warn_"))])
    custom = json.loads(st.get("custom_sounds", "[]") or "[]")
    return {
        "builtin": builtin,
        "custom": custom,
        "selected": {"1": st.get("sound_1", "confirm_chime.wav"),
                     "0": st.get("sound_0", "denied_low.wav"),
                     "2": st.get("sound_2", "warn_triple.wav")},
        "volume": float(st.get("sound_volume", "0.8")),
        "enabled": st.get("sound_enabled", "1") == "1",
        "muted_states": {"0": st.get("sound_0_muted", "1") == "1"},
    }


@app.post("/api/sounds/select")
async def sounds_select(request: Request):
    """Pick the sound for a state (0 denied / 1 allowed / 2 unregistered).

    Accepts BOTH JSON (`{"state":1,"file":"…"}`) and multipart/form-data — the
    settings page posts a FormData, which used to be rejected with 422 so the UI
    showed «ذخیره شد» while nothing actually changed.
    """
    ctype = (request.headers.get("content-type") or "").lower()
    if "json" in ctype:
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(400, "بدنهٔ درخواست نامعتبر است")
    else:
        data = dict(await request.form())
        for key, val in list(data.items()):
            if isinstance(val, str):
                data[key] = val.strip()
    try:
        state = int(data.get("state"))
    except (TypeError, ValueError):
        raise HTTPException(400, "وضعیت نامعتبر")
    if state not in (0, 1, 2):
        raise HTTPException(400, "وضعیت نامعتبر")
    fname = str(data.get("file") or "")
    if (not fname or "/" in fname or "\\" in fname or ".." in fname
            or not (SOUNDS / fname).is_file()):
        raise HTTPException(400, "فایل صوتی یافت نشد")
    db.set_setting(f"sound_{state}", fname)
    if state == 0:
        db.set_setting("sound_0_muted", "0")
    return {"ok": True, "state": state, "file": fname}


@app.post("/api/sounds/mute")
async def sounds_mute(request: Request):
    """Mute/unmute a state. Accepts JSON and form data (the UI posts FormData)."""
    ctype = (request.headers.get("content-type") or "").lower()
    if "json" in ctype:
        try:
            data = await request.json()
        except Exception:
            data = {}
    else:
        data = dict(await request.form())
    try:
        state = int(data.get("state"))
    except (TypeError, ValueError):
        raise HTTPException(400, "وضعیت نامعتبر")
    if state not in (0, 1, 2):
        raise HTTPException(400, "وضعیت نامعتبر")
    muted = str(data.get("muted", "1")).strip().lower()
    db.set_setting(f"sound_{state}_muted", "1" if muted in ("1", "true", "on", "yes") else "0")
    return {"ok": True, "state": state, "muted": db.settings().get(f"sound_{state}_muted") == "1"}


_SOUND_EXTS = (".wav", ".mp3", ".ogg", ".m4a", ".aac")


def _sound_header_ok(ext: str, head: bytes) -> bool:
    """Sniff the container header — the extension alone proves nothing, and a
    renamed executable served from /sounds/ must never reach the browser."""
    if ext == ".wav":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext == ".mp3":
        return head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if ext == ".ogg":
        return head[:4] == b"OggS"
    if ext == ".m4a":
        return len(head) >= 8 and head[4:8] == b"ftyp"
    if ext == ".aac":  # ADTS sync word (or an ID3 tag in front of it)
        return head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xF0) == 0xF0)
    return False


@app.post("/api/sounds/upload")
async def sounds_upload(file: UploadFile = File(...), label: str = Form(""), state: int = Form(1)):
    """Upload a custom sound (wav/mp3/ogg/m4a/aac).

    Streamed to a temp file with a hard 5 MB cap (a whole-body ``file.read()``
    let any LAN client fill the disk/RAM), header-checked against its extension,
    and only then atomically moved to its final name — a rejected upload never
    clobbers an existing sound.
    """
    ext = Path(file.filename or "sound.wav").suffix.lower()
    if ext not in _SOUND_EXTS:
        raise HTTPException(400, "فقط فایل‌های صوتی wav/mp3/ogg/m4a/aac پذیرفته می‌شوند")
    name = f"custom_{uuid.uuid4().hex[:8]}{ext}"
    SOUNDS.mkdir(parents=True, exist_ok=True)
    tmp = SOUNDS / f".upload_{uuid.uuid4().hex[:12]}.tmp"
    head = bytearray()
    total = 0
    try:
        with tmp.open("wb") as out:
            while True:
                chunk = await file.read(256 * 1024)
                if not chunk:
                    break
                if len(head) < 4096:
                    head.extend(chunk[: 4096 - len(head)])
                total += len(chunk)
                if total > MAX_SOUND_BYTES:
                    raise HTTPException(413, "حجم فایل صوتی بیشتر از حد مجاز (۵ مگابایت) است")
                out.write(chunk)
        if total == 0:
            raise HTTPException(400, "فایل صوتی خالی است")
        if not _sound_header_ok(ext, bytes(head)):
            raise HTTPException(400, "محتوای فایل با پسوند آن سازگار نیست — فایل صوتی واقعی انتخاب کنید")
        tmp.replace(SOUNDS / name)
    except HTTPException:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        errlog.add("صدا", "آپلود صدای سفارشی ممکن نشد", str(exc), code="sound_upload")
        raise HTTPException(500, "ذخیرهٔ صدا ممکن نشد — دوباره تلاش کنید")
    st = db.settings()
    custom = json.loads(st.get("custom_sounds", "[]") or "[]")
    custom.append({"id": uuid.uuid4().hex[:6], "label": label or "صدای سفارشی",
                   "file": name, "state": state})
    db.set_setting("custom_sounds", json.dumps(custom, ensure_ascii=False))
    return {"ok": True, "file": name, "label": label or "صدای سفارشی"}


@app.delete("/api/sounds/{name}")
def sounds_delete(name: str):
    """Delete a *custom* sound (built-in files are never deleted).

    The name is validated strictly (generated names only) so a crafted value such
    as `custom_../../server.py` can never delete anything outside the sounds folder.
    """
    if not re.fullmatch(r"custom_[a-f0-9]{8}\.(wav|mp3|ogg|m4a|aac)", name or ""):
        raise HTTPException(400, "صداهای پیش‌فرض قابل حذف نیستند")
    st = db.settings()
    custom = [c for c in json.loads(st.get("custom_sounds", "[]") or "[]") if c["file"] != name]
    db.set_setting("custom_sounds", json.dumps(custom, ensure_ascii=False))
    # if it was selected, fall back to the built-in default
    for state, default in ((1, "confirm_chime.wav"), (0, "denied_low.wav"), (2, "warn_triple.wav")):
        if st.get(f"sound_{state}") == name:
            db.set_setting(f"sound_{state}", default)
    try:
        (SOUNDS / name).unlink(missing_ok=True)
    except Exception:
        pass
    return {"ok": True}


@app.post("/api/sample")
def sample(session: str = Form("sample"), camera: str = Form("تصویر نمونه"),
           mode: str = Form("live"), name: str = Form("car_a.jpg"), single: str = Form("0")):
    """Feed one of the bundled sample car photos into the pipeline, exactly like
    a camera frame, so the multi-frame voting engine can be demonstrated
    without hardware. Call it N times with the same session to reach consensus."""
    files = sorted((ROOT / "models").glob("car_*.jpg"))
    if not files:
        raise HTTPException(404, "تصویر نمونه‌ای موجود نیست")
    pool = [f for f in files if f.name == name] or files
    img = cv2.imread(str(pool[0]))
    if img is None:
        raise HTTPException(404, "تصویر نمونه قابل خواندن نیست")
    out = _run_pipeline(img, session, camera, mode == "live",
                        single=str(single) in ("1", "true", "True"))
    out["sample"] = pool[0].name
    return out


class FrameIn(BaseModel):
    image_b64: str
    session: str = "default"
    camera: str = "cam-entry"
    mode: str = "live"          # live (commit when confirmed) | preview
    direction: Optional[str] = None
    camera_id: Optional[int] = None


@app.post("/api/stream/frame")
def stream_frame(body: FrameIn):
    b64 = (body.image_b64 or "").split(",")[-1].strip()
    if not b64:
        raise HTTPException(400, "تصویر ارسالی خالی است")
    # reject by encoded length first (no point decoding a huge string), then
    # decode strictly: validate=False silently ignored junk such as "@@@...".
    if len(b64) > _MAX_B64_CHARS + 8:
        raise HTTPException(413, "حجم تصویر بیشتر از حد مجاز (۱۰ مگابایت) است")
    try:
        raw = base64.b64decode("".join(b64.split()), validate=True)
    except Exception:
        raise HTTPException(400, "تصویر ارسالی نامعتبر است (کدگذاری Base64 خراب است)")
    if not raw:
        raise HTTPException(400, "تصویر ارسالی نامعتبر است (کدگذاری Base64 خراب است)")
    img = decode_image(raw)
    commit = body.mode == "live"
    return _run_pipeline(img, body.session, body.camera, commit, body.direction,
                         camera_id=body.camera_id,
                         min_conf=float(db.settings().get("camera_min_conf", "0.55")) if body.camera_id else None)


@app.post("/api/stream/reset")
def stream_reset(session: str = Form("default")):
    reset_session_votes(session)
    return {"ok": True}


@app.post("/api/recognize")
async def recognize(file: Optional[UploadFile] = File(default=None),
                    session: str = Form("upload"),
                    camera: str = Form("آپلود تصویر"),
                    mode: str = Form("live"),
                    direction: Optional[str] = Form(None),
                    single: str = Form("0")):
    if file is None:
        raise HTTPException(400, "فایل تصویر ارسال نشده است")
    img = decode_image(await _read_upload_capped(file, MAX_IMAGE_BYTES))
    return _run_pipeline(img, session, camera, mode == "live", direction or None,
                         single=str(single) in ("1", "true", "True"))


@app.post("/api/recognize-video")
async def recognize_video(file: UploadFile = File(...), session: str = Form("video"),
                          camera: str = Form("آپلود فیلم"), mode: str = Form("live"),
                          direction: Optional[str] = Form(None)):
    """Read a short clip on the server: sample a spread of frames, let the
    multi-frame voter decide, and hand back the sampled frames (as thumbnails)
    so the browser can play the clip with a timeline of what was read where.

    The full clip is *not* kept: only the small JPEG thumbnails of the sampled
    frames are saved (under data/frames), so retention/purge rules still apply.
    """
    # Read with a hard cap: a multi-GB upload used to fill RAM and the disk
    # because only the *kept* copy was limited to MAX_CLIP_BYTES.
    chunks: List[bytes] = []
    size = 0
    while True:
        block = await file.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > MAX_CLIP_BYTES:
            raise HTTPException(413, "حجم ویدیو بیشتر از حد مجاز (۶۰ مگابایت) است — "
                                     "آن را کوتاه‌تر یا کم‌حجم‌تر کنید")
        chunks.append(block)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(400, "فایل ویدیو خالی است")
    ensure_dirs()
    tmp = FRAMES / f"_tmp_{uuid.uuid4().hex[:8]}.mp4"
    cap = None
    clip_name = None
    total = 0
    fps = 25
    dur = 0.0
    grabs: List[Tuple[float, np.ndarray]] = []
    try:
        tmp.write_bytes(data)
        cap = cv2.VideoCapture(str(tmp))
        if not cap.isOpened():
            raise HTTPException(400, "ویدیو قابل خواندن نیست (MP4/H.264 پیشنهاد می‌شود)")
        # keep a bounded copy for playback (auto-purged with the other frames per retention_days)
        ext = (Path(file.filename or "").suffix or ".mp4").lower()
        if ext not in (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi", ".3gp"):
            ext = ".mp4"
        if len(data) <= MAX_CLIP_BYTES:
            clip_name = f"clip_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}{ext}"
            try:
                (FRAMES / clip_name).write_bytes(data)
            except Exception:
                clip_name = None
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        dur = total / fps if total else 0
        n_samples = max(3, min(8, int(total // 12) if total else 6))

        # 1) grab the frames we want to look at (kept in memory, small)
        for i in range(n_samples):
            idx = int(total * (i + 0.5) / n_samples) if total else 0
            if total:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            grabs.append((round(idx / fps, 2) if fps else 0.0, frame))
    finally:
        # On *every* path out of the temp-file section — success, a bad clip, or
        # an exception from the decoder — release the handle and delete the temp
        # file. (release()/unlink(missing_ok=True) are idempotent, so the normal
        # path is unaffected; before, a mid-section exception leaked both.)
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
    if not grabs:
        raise HTTPException(400, "هیچ فریمی از ویدیو خوانده نشد")

    # 2) run the pipeline on them (stops early once the voter confirms)
    reads = 0
    last: Optional[Dict[str, Any]] = None
    frames_meta: List[Dict[str, Any]] = []
    for t_sec, frame in grabs:
        out = _run_pipeline(frame, session, camera, mode == "live", direction or None)
        reads += 1
        last = out
        # a small thumbnail of the sampled frame (never the full-resolution frame)
        thumb = frame.copy()
        h, w = thumb.shape[:2]
        scale = 480 / max(1, w)
        if scale < 1:
            thumb = cv2.resize(thumb, (480, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
        try:
            thumb_name = save_frame(thumb, "vid")
        except Exception:
            thumb_name = None
        frames_meta.append({
            "t": t_sec,
            "thumb": thumb_name,
            "plate": out.get("plate") or "",
            "canonical": out.get("canonical") or "",
            "plate_conf": out.get("plate_conf"),
            "status": (out.get("decision") or {}).get("status") if out.get("decision") else None,
            "direction": (out.get("decision") or {}).get("direction"),
            "display": ((out.get("decision") or {}).get("plate_display")
                        or out.get("plate") or ""),
            "reason": ((out.get("decision") or {}).get("reason")
                       or (out.get("read") or {}).get("reason") or ""),
            "read": (out.get("read") or {}).get("status"),
            "elapsed_ms": out.get("elapsed_ms"),
        })
        if out.get("decision"):
            break
    if last is None:
        raise HTTPException(400, "هیچ فریمی از ویدیو خوانده نشد")
    last["video"] = {
        "frames_sampled": reads,
        "duration_s": round(dur, 1),
        "total_frames": total,
        "fps": round(float(fps), 1),
        "frames": frames_meta,
        "src": f"/frames/{clip_name}" if clip_name else None,
        "filename": file.filename or "",
        "size_bytes": len(data),
    }
    return last


# --------------------------------------------------------------------------- #
# manual override                                                            #
# --------------------------------------------------------------------------- #
class ManualIn(BaseModel):
    key: str
    plate_display: str = ""
    approve: bool = True
    operator: str = "اپراتور"


@app.post("/api/manual")
def manual(body: ManualIn):
    """Human decision for a read the model could not confirm. Only for plates
    already registered by an admin — the API refuses to create permits on the fly."""
    parsed = parse_canonical(body.key)
    key = canonical_from_parts(**parsed) if parsed else body.key
    if engine.db.vehicle_by_key(key) is None:
        raise HTTPException(400, "این پلاک در سامانه ثبت نشده است؛ برای صدور مجوز ابتدا خودرو را از بخش مدیریت خودروها ثبت کنید")
    d = engine.manual_override(key, body.plate_display, body.approve, body.operator)
    return d.to_dict()


# --------------------------------------------------------------------------- #
# «ثبت سریع پلاک» — one atomic call for the simple mode (v1.9.0)              #
# --------------------------------------------------------------------------- #
class EasyRegisterIn(BaseModel):
    plate: Optional[str] = None            # the plate the camera just read (pre-filled)
    name: Optional[str] = None             # owner name
    unit: Optional[str] = None             # unit / apartment
    make: Optional[str] = None             # optional car model
    color: Optional[str] = None            # optional car colour
    camera: Optional[str] = None
    frame: Optional[str] = None
    plate_crop: Optional[str] = None
    confidence: Optional[float] = None
    camera_id: Optional[int] = None
    log_entry: bool = True              # also record the pass (entry/exit) right now
    photo: Optional[str] = None            # v1.9.2 — owner photo already uploaded for this plate


@app.post("/api/easy/register")
def easy_register(body: EasyRegisterIn):
    """One-click registration used by the simple mode.

    Everything happens in ONE request and ONE database transaction:
      1. validate the plate (Iranian grammar),
      2. reuse an existing resident with the same name+unit, or create one,
      3. create the vehicle (or attach the owner to an existing vehicle),
      4. issue the «ساکن» permit when the vehicle has none,
      5. optionally record the entry/exit right now,
      6. copy the snapshot into the permanent archive.

    Nothing is left half-done if a step fails, and the response is written in
    plain Persian so the UI can show it without translating anything.
    """
    name = (body.name or "").strip()
    unit = (body.unit or "").strip()
    if not name:
        raise HTTPException(400, "نام و نام خانوادگی را بنویسید")
    if not unit:
        raise HTTPException(400, "شمارهٔ واحد را بنویسید")
    if not body.plate:
        raise HTTPException(400, "پلاک خوانده نشده — چند لحظهٔ دیگر دوباره تلاش کنید")

    key, display = parse_or_400(body.plate)
    existing = None
    rid = None

    try:
        with db.conn() as c:
            # BEGIN IMMEDIATE takes the write lock up-front, so the lookups below
            # and the inserts that follow are ONE atomic unit: two simultaneous
            # registrations of the same person/plate can no longer both pass the
            # "not found" checks (which used to create duplicate residents), and
            # no other writer can slip in between the check and the insert.
            c.execute("BEGIN IMMEDIATE")
            vrow = c.execute("SELECT * FROM vehicles WHERE plate_key=?", (key,)).fetchone()
            existing = dict(vrow) if vrow else None
            # ---- find or create the resident (same name + unit is the same person) ----
            rrow = c.execute(
                "SELECT id FROM residents WHERE full_name=? AND unit=? ORDER BY id LIMIT 1",
                (name, unit)).fetchone()
            rid = int(rrow["id"]) if rrow else None
            if rid is None:
                cur = c.execute(
                    "INSERT INTO residents(full_name, unit, phone, role, note) VALUES (?,?,?,?,?)",
                    (name, unit, "", "resident", "ثبت‌شده از حالت ساده"))
                rid = int(cur.lastrowid)

            if existing is None:
                chk = check_plate(key, ALLOWED_PLATE_TYPES)
                cur = c.execute(
                    "INSERT INTO vehicles(resident_id, plate_key, plate_display, make, color, plate_type)"
                    " VALUES (?,?,?,?,?,?)",
                    (rid, key, display, (body.make or "").strip(), (body.color or "").strip(),
                     chk.plate_type))
                vid = int(cur.lastrowid)
            else:
                vid = int(existing["id"])
                # attach the owner if the car had none; never overwrite an owner
                c.execute("UPDATE vehicles SET resident_id = COALESCE(resident_id, ?) WHERE id = ?",
                          (rid, vid))

            # a vehicle must have at least one active permit to be allowed
            has_permit = c.execute(
                "SELECT 1 FROM permits WHERE vehicle_id=? AND allowed=1 "
                "AND (valid_to IS NULL OR valid_to >= datetime('now','localtime')) LIMIT 1",
                (vid,)).fetchone()
            if not has_permit:
                c.execute("INSERT INTO permits(vehicle_id, kind, note) VALUES (?,?,?)",
                          (vid, "ساکن", "صدور خودکار از حالت ساده"))
    except HTTPException:
        raise
    except Exception as exc:
        errlog.add("ثبت", "ثبت خودرو ممکن نشد", str(exc), code="server")
        raise HTTPException(500, "ثبت انجام نشد — دوباره تلاش کنید")

    already = existing is not None
    out: Dict[str, Any] = {
        "ok": True, "created": (not already), "vehicle_id": vid, "resident_id": rid,
        "plate_key": key, "plate_display": display,
        "message": ("این پلاک از قبل ثبت بود؛ نام مالک به آن وصل شد" if already
                    else "پلاک ثبت شد و مجوز ساکن صادر گردید"),
    }

    # ---- record the pass right now (the car is standing at the gate) ----------
    # source="easy" (not "manual"): the presence windows still apply, so clicking
    # twice within `presence_seconds` is ONE pass, never entry + instant exit.
    if body.log_entry:
        try:
            d = engine.decide(key, display, confidence=body.confidence, camera=body.camera or "ثبت سریع",
                              frame=body.frame, plate_crop=body.plate_crop, source="easy",
                              camera_id=body.camera_id)
            out["decision"] = d.to_dict()
            if d.duplicate:
                out["message"] += " — همین الان تردد این خودرو ثبت شده بود"
            elif d.status == 1:
                out["message"] += " — " + ("ورود" if d.direction == "entry" else "خروج") + " ثبت شد"
            else:
                out["message"] += f" — تردد ثبت نشد: {d.reason}"
        except Exception as exc:                       # the registration itself already succeeded
            errlog.add("تصمیم", "ثبت تردد بعد از ثبت خودرو ممکن نشد", str(exc), code="server")

    # ---- attach the owner photo that was uploaded while the car was standing here
    if body.photo:
        try:
            with db.conn() as c:
                c.execute("UPDATE residents SET photo=? WHERE id=?", (str(body.photo), rid))
            out["photo"] = body.photo
        except Exception:
            pass

    # ---- keep the snapshot in the permanent archive --------------------------
    # This is deliberately NOT awaited as a blocker for the UI: the archive is an
    # index, and rebuilding it synchronously used to keep the request busy while
    # the next car was already in front of the camera.
    try:
        archive_mod.rebuild(db, FRAMES, ARCHIVE)
    except Exception:
        pass
    out["archive"] = archive_mod.summary(ARCHIVE)
    return out


# --------------------------------------------------------------------------- #
# «بایگانی تردد» — permanent archive (by plate / by date / Excel)             #
# --------------------------------------------------------------------------- #
@app.get("/api/archive/summary")
def archive_summary():
    return archive_mod.summary(ARCHIVE)


@app.post("/api/archive/rebuild")
def archive_rebuild():
    res = archive_mod.rebuild(db, FRAMES, ARCHIVE)
    res["summary"] = archive_mod.summary(ARCHIVE)
    return res


@app.get("/api/archive/index.xlsx")
def archive_download_xlsx():
    p = ARCHIVE / "index.xlsx"
    if not p.exists():
        archive_mod.rebuild(db, FRAMES, ARCHIVE)
    if not p.exists():
        raise HTTPException(404, "فایل اکسل ساخته نشد — کتابخانهٔ openpyxl نصب است؟")
    return FileResponse(p, filename="iran-lpr-archive.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/archive/index.csv")
def archive_download_csv():
    p = ARCHIVE / "index.csv"
    if not p.exists():
        archive_mod.rebuild(db, FRAMES, ARCHIVE)
    if not p.exists():
        raise HTTPException(404, "فایل CSV ساخته نشد")
    return FileResponse(p, filename="iran-lpr-archive.csv", media_type="text/csv")


# --------------------------------------------------------------------------- #
# residents / vehicles / permits / settings                                  #
# --------------------------------------------------------------------------- #
class ResidentIn(BaseModel):
    full_name: Optional[str] = None
    unit: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = "resident"
    active: Optional[int] = None
    note: Optional[str] = None


@app.get("/api/residents")
def residents_list():
    return db.residents()


@app.post("/api/residents")
def residents_create(body: ResidentIn):
    if not body.full_name or not body.unit:
        raise HTTPException(400, "نام و واحد الزامی است")
    rid = db.add_resident(body.full_name, body.unit, body.phone or "", body.role or "resident",
                          note=body.note or "")
    return {"id": rid}


@app.put("/api/residents/{rid}")
def residents_update(rid: int, body: ResidentIn):
    _resident_or_404(rid)
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    if "role" in data and not data["role"]:
        del data["role"]
    db.update_resident(rid, **data)
    return {"ok": True}


@app.delete("/api/residents/{rid}")
def residents_delete(rid: int):
    _resident_or_404(rid)
    db.delete_resident(rid)
    return {"ok": True}


@app.post("/api/owner-photo")
async def owner_photo_by_plate(plate: str = Form(""), file: UploadFile = File(...)):
    """آپلود عکس صاحب خودرو با شمارهٔ پلاک (v1.9.2).

    در حالت ساده، کاربر روی همان کارت نتیجه دکمهٔ «افزودن عکس» را می‌زند؛ آن‌جا
    فقط پلاک معلوم است، نه شناسهٔ ساکن. اگر خودرو مالکی دارد، عکس روی همان ساکن
    ذخیره می‌شود؛ اگر ندارد، یک ساکن موقت با همان پلاک ساخته می‌شود تا عکس گم نشود.
    """
    raw = (plate or "").strip()
    if not raw:
        raise HTTPException(400, "شمارهٔ پلاک لازم است")
    # accepts both the display form («۲۸ ی ۶۸۹ - ۲۳») and the canonical key
    parsed = parse_canonical(raw)
    if parsed:
        key = canonical_from_parts(**parsed)
    else:
        key = raw
    vehicle = db.vehicle_by_key(key)
    img = decode_image(await _read_upload_capped(file, MAX_IMAGE_BYTES))
    # a photo of a person: keep it small and square-ish, never the raw phone image
    img = _shrink_photo(img)
    ensure_dirs()
    rid = int(vehicle["resident_id"]) if (vehicle and vehicle.get("resident_id")) else None
    if rid is None:
        if vehicle is None:
            raise HTTPException(404, "این پلاک در سامانه ثبت نشده است")
        # the car exists but has no owner: create a placeholder resident so the
        # photo has a home (the operator can rename it from the residents page)
        rid = db.add_resident("صاحب خودرو", "—", note=f"ساخته‌شده خودکار برای عکس پلاک {key}")
        with db.conn() as c:
            c.execute("UPDATE vehicles SET resident_id=? WHERE id=?", (rid, vehicle["id"]))
    name = f"res_{rid}_{uuid.uuid4().hex[:6]}.jpg"
    cv2.imwrite(str(PHOTOS / name), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    db.update_resident(rid, photo=name)
    # tidy: remove the previous photo file of this resident (no orphans on disk)
    return {"ok": True, "photo": name, "url": f"/photos/{name}?role=staff",
            "resident_id": rid, "plate_key": key}


def _shrink_photo(img: np.ndarray, max_side: int = 640) -> np.ndarray:
    """عکس مالک را کوچک و جمع‌وجور می‌کند تا حجم پایگاه/دیسک کم بماند."""
    try:
        h, w = img.shape[:2]
        m = max(h, w)
        if m > max_side:
            sc = max_side / float(m)
            img = cv2.resize(img, (max(1, int(w * sc)), max(1, int(h * sc))),
                             interpolation=cv2.INTER_AREA)
    except Exception:
        pass
    return img


@app.post("/api/residents/{rid}/photo")
async def residents_photo(rid: int, file: UploadFile = File(...)):
    _resident_or_404(rid)
    img = _shrink_photo(decode_image(await _read_upload_capped(file, MAX_IMAGE_BYTES)))
    old = (_resident_or_404(rid) or {}).get("photo")
    name = f"res_{rid}_{uuid.uuid4().hex[:6]}.jpg"
    ensure_dirs()
    cv2.imwrite(str(PHOTOS / name), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    db.update_resident(rid, photo=name)
    if old and old != name:
        try:
            (PHOTOS / Path(str(old)).name).unlink(missing_ok=True)
        except Exception:
            pass
    return {"ok": True, "photo": name, "url": f"/photos/{name}?role=staff"}


class VehicleIn(BaseModel):
    resident_id: Optional[int] = None
    plate: Optional[str] = None          # human input, any spacing
    make: Optional[str] = None
    color: Optional[str] = None
    blocked: Optional[int] = None
    block_reason: Optional[str] = None
    active: Optional[int] = None


VALID_CAM_TYPES = {"rtsp", "http", "mjpeg", "file", "webcam"}
VALID_CAM_DIRS = {"entry", "exit", "both"}
ALLOWED_PLATE_TYPES = ("شخصی", "معلولین و جانبازان")


def _sane_date(value: Optional[str]) -> Optional[str]:
    """Accept 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS'; anything else is rejected."""
    if value in (None, ""):
        return None
    v = str(value).strip().replace("T", " ")
    if len(v) == 10:
        v += " 23:59:59"
    try:
        return datetime.strptime(v, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise HTTPException(400, "تاریخ نامعتبر است — قالب درست: ۱۴۰۵/۱۰/۰۱ یا 2026-12-31")


def _clamp_setting(key: str, value: str) -> str:
    """Keep numeric settings inside sane ranges instead of trusting the client."""
    ranges = {
        "capacity": (1, 5000), "retention_days": (0, 3650), "min_agree": (1, 6),
        "camera_min_conf": (0.2, 0.99), "dedupe_seconds": (0, 600),
        "min_turnaround_seconds": (0, 600),
        # v1.9.0 — presence tracking
        "presence_seconds": (0, 3600), "absence_seconds": (0, 300),
        # v1.9.2
        "hold_seconds": (0, 120), "vote_window": (4, 30),
        "barrier_pulse_ms": (150, 3000), "barrier_close_delay_s": (0, 300),
        "barrier_travel_timeout_s": (5, 120),
    }
    if key in ranges:
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise HTTPException(400, f"مقدار «{key}» باید عدد باشد")
        lo, hi = ranges[key]
        num = max(lo, min(hi, num))
        return str(int(num)) if key in ("capacity", "retention_days", "min_agree", "dedupe_seconds",
                                        "min_turnaround_seconds", "presence_seconds",
                                        "absence_seconds", "hold_seconds", "vote_window",
                                        "barrier_pulse_ms", "barrier_close_delay_s",
                                        "barrier_travel_timeout_s") else str(round(num, 3))
    if key == "min_score":
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise HTTPException(400, "مقدار «حداقل اطمینان» باید عدد باشد")
        return str(round(max(0.2, min(0.99, num)), 3))
    if key == "speed_profile":
        if value not in ("fast", "balanced", "accurate"):
            raise HTTPException(400, "پروفایل سرعت نامعتبر است")
        return value
    if key == "engine":
        if value not in ("yolo11", "yolo26"):
            raise HTTPException(400, "موتور تشخیص نامعتبر است")
        return value
    if key == "sound_volume":
        try:
            return str(round(max(0.0, min(1.0, float(value))), 2))
        except (TypeError, ValueError):
            raise HTTPException(400, "بلندی صدا نامعتبر است")
    if key == "barriers_json":
        try:
            return json.dumps(sanitize_barriers(value), ensure_ascii=False)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    return value


def _vehicle_or_404(vid: int) -> dict:
    row = db.vehicle(vid)
    if not row:
        raise HTTPException(404, "خودرو یافت نشد")
    return row


def _resident_or_404(rid: int) -> dict:
    row = db.resident(rid)
    if not row:
        raise HTTPException(404, "ساکن یافت نشد")
    return row


def parse_or_400(plate: str) -> Tuple[str, str]:
    p = parse_canonical(plate)
    if not p:
        raise HTTPException(400, "قالب پلاک نامعتبر است. نمونه درست: ۱۲ ب ۳۴۵ - ۴۲")
    key = canonical_from_parts(**p)
    g = check_plate(key, ALLOWED_PLATE_TYPES)
    if not g.parts:
        raise HTTPException(400, "حروف پلاک ایران مجاز نیست: " + "، ".join(g.errors))
    if not g.ok:
        raise HTTPException(400, "این پلاک پذیرفته نمی‌شود: " + "، ".join(g.errors))
    display = fa_digits(f"{p['a']} {p['letter']} {p['c']} - {p['code']}")
    return key, display


@app.get("/api/vehicles")
def vehicles_list():
    return db.vehicles()


@app.post("/api/vehicles")
def vehicles_create(body: VehicleIn):
    if not body.plate:
        raise HTTPException(400, "شماره پلاک الزامی است")
    key, display = parse_or_400(body.plate)
    if db.vehicle_by_key(key):
        raise HTTPException(409, "این پلاک قبلاً ثبت شده است")
    if body.resident_id is not None:
        _resident_or_404(body.resident_id)
    chk = check_plate(key, ALLOWED_PLATE_TYPES)
    vid = db.add_vehicle(body.resident_id, key, display, body.make or "", body.color or "",
                         plate_type=chk.plate_type)
    if body.resident_id:
        db.add_permit(vid, "ساکن")
    return {"id": vid, "plate_key": key, "plate_display": display, "plate_type": chk.plate_type}


@app.put("/api/vehicles/{vid}")
def vehicles_update(vid: int, body: VehicleIn):
    _vehicle_or_404(vid)
    if body.resident_id is not None:
        _resident_or_404(body.resident_id)
    data: Dict[str, Any] = {}
    if body.plate:
        key, display = parse_or_400(body.plate)
        other = db.vehicle_by_key(key)
        if other and other["id"] != vid:
            raise HTTPException(409, "این پلاک برای خودروی دیگری ثبت شده است")
        data["plate_key"], data["plate_display"] = key, display
    for f in ("resident_id", "make", "color", "blocked", "block_reason", "active"):
        v = getattr(body, f)
        if v is not None:
            data[f] = v
    db.update_vehicle(vid, **data)
    return {"ok": True}


@app.delete("/api/vehicles/{vid}")
def vehicles_delete(vid: int):
    _vehicle_or_404(vid)
    db.delete_vehicle(vid)
    return {"ok": True}


class PermitIn(BaseModel):
    vehicle_id: int
    kind: str = "ساکن"
    valid_to: Optional[str] = None
    max_entries: Optional[int] = None
    allowed: Optional[int] = None
    note: Optional[str] = None


@app.get("/api/permits")
def permits_list(vehicle_id: Optional[int] = None):
    return db.permits(vehicle_id)


@app.post("/api/permits")
def permits_create(body: PermitIn):
    _vehicle_or_404(body.vehicle_id)
    valid_to = _sane_date(body.valid_to)
    if body.max_entries is not None and body.max_entries < 1:
        raise HTTPException(400, "سقف تردد باید حداقل ۱ باشد")
    pid = db.add_permit(body.vehicle_id, body.kind, valid_to, body.max_entries, body.note or "",
                        allowed=1 if body.allowed is None else int(body.allowed))
    return {"id": pid}


class PermitUpdate(BaseModel):
    kind: Optional[str] = None
    valid_to: Optional[str] = None
    max_entries: Optional[int] = None
    allowed: Optional[int] = None
    note: Optional[str] = None


@app.put("/api/permits/{pid}")
def permits_update(pid: int, body: PermitUpdate):
    if not db.permit(pid):
        raise HTTPException(404, "مجوز یافت نشد")
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    if "valid_to" in data:
        data["valid_to"] = _sane_date(data["valid_to"])
    if data.get("max_entries") is not None and data["max_entries"] < 1:
        raise HTTPException(400, "سقف تردد باید حداقل ۱ باشد")
    if data:
        db.set_permit(pid, **data)
    return {"ok": True}


@app.delete("/api/permits/{pid}")
def permits_delete(pid: int):
    if not db.permit(pid):
        raise HTTPException(404, "مجوز یافت نشد")
    db.delete_permit(pid)
    return {"ok": True}


class SettingsIn(BaseModel):
    site_name: Optional[str] = None
    capacity: Optional[Union[str, int]] = None
    retention_days: Optional[Union[str, int]] = None
    sound_enabled: Optional[Union[str, bool]] = None
    guest_auto_allow: Optional[Union[str, bool]] = None
    min_agree: Optional[Union[str, int]] = None
    min_score: Optional[Union[str, float]] = None
    camera_min_conf: Optional[Union[str, float]] = None
    dedupe_seconds: Optional[Union[str, int]] = None
    speed_profile: Optional[str] = None
    engine: Optional[str] = None
    presence_seconds: Optional[Union[str, int]] = None
    absence_seconds: Optional[Union[str, int]] = None
    # v1.9.2 — verdict hold + what the operator sees on the verdict card
    hold_seconds: Optional[Union[str, int]] = None
    show_owner_photo: Optional[Union[str, bool]] = None
    show_car_photo: Optional[Union[str, bool]] = None
    show_confidence: Optional[Union[str, bool]] = None
    show_plate_card: Optional[Union[str, bool]] = None
    hold_skip_on_new_plate: Optional[Union[str, bool]] = None
    vote_window: Optional[Union[str, int]] = None
    sound_volume: Optional[Union[str, float]] = None
    min_turnaround_seconds: Optional[Union[str, int]] = None
    # v1.16.0 — راهبند
    barrier_enabled: Optional[Union[str, bool]] = None
    barriers_json: Optional[str] = None
    barrier_pulse_ms: Optional[Union[str, int]] = None
    barrier_close_delay_s: Optional[Union[str, int]] = None
    barrier_travel_timeout_s: Optional[Union[str, int]] = None


@app.get("/api/settings")
def settings_get():
    return db.settings()


@app.put("/api/settings")
def settings_put(body: SettingsIn):
    for k, v in body.model_dump().items():
        if v is None:
            continue
        sv = ("1" if v else "0") if isinstance(v, bool) else str(v)
        if k == "site_name":
            sv = re.sub(r"\s+", " ", sv).strip()[:80]
        db.set_setting(k, _clamp_setting(k, sv))
    if any(k.startswith("barrier") for k, v in body.model_dump().items() if v is not None):
        try:
            barrier_mgr.apply_settings()
        except Exception as exc:
            print("[settings] barrier apply skipped:", exc)
    # a new speed profile is picked up immediately by get_reader()
    return db.settings()


# --------------------------------------------------------------------------- #
# barrier (راهبند) — وضعیت و کنترل دستی نگهبان (v1.16.0)                      #
# --------------------------------------------------------------------------- #
@app.get("/api/barrier/status")
def barrier_status():
    return {"enabled": bool(barrier_mgr.health_summary()["enabled"]),
            "barriers": barrier_mgr.status_all()}


@app.get("/api/barrier/ports")
def barrier_ports():
    """پورت‌های COM موجود روی این کامپیوتر — برای انتخاب در تنظیمات راهبند."""
    return {"ports": barrier_mgr.available_ports()}


def _barrier_missing_message(bid: str):
    """پیام دقیق وقتی راهبند پیدا نشد: ذخیره نشده یا اتصال راهبند خاموش است؟"""
    try:
        st = db.settings()
        saved = sanitize_barriers(st.get("barriers_json") or "[]")
    except Exception:
        st, saved = {}, []
    hit = next((b for b in saved if str(b.get("id")) == str(bid)), None)
    if hit is None:
        return 404, "راهبند یافت نشد — ابتدا تنظیمات راهبند را ذخیره کنید"
    if str(st.get("barrier_enabled", "0")) != "1":
        return 409, (f"راهبند «{hit.get('name') or bid}» ذخیره شده ولی «اتصال راهبند فعال باشد» خاموش است — "
                     "آن را روشن کنید و «ذخیره تنظیمات» را فشار دهید")
    return 409, "راهبند ذخیره شده ولی هنوز شروع نشده — «ذخیره تنظیمات» را دوباره بزنید"


@app.post("/api/barrier/{bid}/{action}")
def barrier_manual(bid: str, action: str):
    """مدیریت و کنترل یک راهبند مشخص (v1.21.0):
    connect | disconnect | test | open | close | stop
    هر فرمان فقط به راهبندی می‌رسد که شناسهٔ آن در مسیر آمده است."""
    if action == "connect":
        try:
            st = barrier_mgr.connect(bid)
        except KeyError:
            _code, _msg = _barrier_missing_message(bid)
            raise HTTPException(_code, _msg)
        return {"ok": bool(st.get("connected")), "barrier": st}
    if action == "disconnect":
        try:
            st = barrier_mgr.disconnect(bid)
        except KeyError:
            _code, _msg = _barrier_missing_message(bid)
            raise HTTPException(_code, _msg)
        return {"ok": True, "barrier": st}
    if action == "test":
        try:
            res = barrier_mgr.test(bid)
            st = barrier_mgr.status(bid)
        except KeyError:
            _code, _msg = _barrier_missing_message(bid)
            raise HTTPException(_code, _msg)
        return {"ok": bool(res.get("ok")), "test": res, "barrier": st}
    if action == "pause":
        # نگهداشت آپدیت: دوربین‌ها و راهبند موقتاً متوقف — تشخیص دستی از بین نمی‌رود
        if bid == "__all__":
            barrier_mgr.pause_all()
            cam_mgr.pause_all()
            return {"ok": True, "paused": True}
        try:
            barrier_mgr.pause_all()
        except Exception as exc:
            raise HTTPException(500, f"توقف راهبند ممکن نشد: {exc}")
        cam_mgr.pause_all()
        return {"ok": True, "paused": True}
    if action == "resume":
        try:
            barrier_mgr.apply_settings()
        except Exception as exc:
            raise HTTPException(500, f"بازگردانی راهبند ممکن نشد: {exc}")
        cam_mgr.autostart()
        return {"ok": True, "paused": False}
    if action not in ("open", "close", "stop"):
        raise HTTPException(400, "عمل نامعتبر است")
    try:
        return {"ok": True, "barrier": barrier_mgr.manual(bid, action)}
    except KeyError:
        _code, _msg = _barrier_missing_message(bid)
        raise HTTPException(_code, _msg)
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
    except ValueError:
        raise HTTPException(400, "عمل نامعتبر است")


# --------------------------------------------------------------------------- #
# vehicle / resident traffic statistics (read-only, full dashboard only)       #
# --------------------------------------------------------------------------- #
@app.get("/api/vehicle-stats/overview")
def vehicle_stats_overview(
    q: Optional[str] = Query(""),
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    resident_id: Optional[int] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    plate_key: Optional[str] = Query(None),
    unit: Optional[str] = Query(""),
    limit: int = Query(100, ge=1, le=500),
):
    """Aggregate vehicle/resident statistics without changing the access log."""
    try:
        return vehicle_stats_service.overview(
            start=from_date, end=to_date, q=q or "", resident_id=resident_id,
            vehicle_id=vehicle_id, plate_key=plate_key, unit=unit or "", limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/vehicle-stats/events")
def vehicle_stats_events(
    q: Optional[str] = Query(""),
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    resident_id: Optional[int] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    plate_key: Optional[str] = Query(None),
    unit: Optional[str] = Query(""),
    limit: int = Query(200, ge=1, le=1000),
):
    """Recent event rows and their car/plate photos for one filtered view."""
    try:
        return vehicle_stats_service.events(
            start=from_date, end=to_date, q=q or "", resident_id=resident_id,
            vehicle_id=vehicle_id, plate_key=plate_key, unit=unit or "", limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# --------------------------------------------------------------------------- #
# events / stats / maintenance                                               #
# --------------------------------------------------------------------------- #
@app.get("/api/events")
def events_list(limit: int = 100, status: Optional[int] = None, plate: Optional[str] = None,
                direction: Optional[str] = None, days: Optional[int] = None,
                after_id: Optional[int] = None):
    since = None
    if days:
        from datetime import timedelta
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    return [_public_event(e) for e in db.events(limit=min(limit, 1000), status=status,
                                                plate=plate, since=since, direction=direction,
                                                after_id=after_id)]


@app.get("/api/stats")
def stats():
    st = db.stats()
    st["capacity"] = int(db.settings().get("capacity", "40") or 40)
    st["inside_list"] = db.inside_now()[:50]
    return st


@app.get("/api/unregistered")
def unregistered_list(only_open: bool = True):
    return db.unregistered(only_open)


@app.post("/api/unregistered/{uid}/resolve")
def unregistered_resolve(uid: int):
    db.resolve_unregistered(uid)
    return {"ok": True}


@app.post("/api/maintenance/purge")
def maintenance_purge():
    days = int(db.settings().get("retention_days", "30"))
    removed = db.purge_old_frames(days, FRAMES)
    orphans = _purge_orphan_frames(days)
    return {"ok": True, "removed_frames": removed, "removed_orphans": orphans,
            "retention_days": days}


def _purge_orphan_frames(days: int) -> int:
    """Delete snapshot files that no DB row references any more and that are
    older than the retention window (camera snapshots of frames without a plate
    used to pile up forever and fill the disk)."""
    removed = 0
    try:
        cutoff = time.time() - max(0, days) * 86400
        if days <= 0:
            return 0
        known: Set[str] = db.frame_refs()   # v1.16.0: فقط نام فایل‌ها، نه ۱۰۰هزار ردیف کامل
        for f in FRAMES.glob("*"):
            if not f.is_file() or f.name in known:
                continue
            if f.name.startswith("_tmp_"):
                continue
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
                    removed += 1
            except Exception:
                continue
    except Exception:
        pass
    return removed


@app.get("/frames/{name}")
def frames(name: str, json: int = 0):
    if "/" in name or ".." in name or "\\" in name:
        raise HTTPException(400, "bad name")
    p = FRAMES / name
    if not p.exists():
        raise HTTPException(404, "not found")
    if json:
        # probe for media: tiny json body instead of streaming the file itself
        return {"ok": True, "name": name, "size": p.stat().st_size}
    return FileResponse(p)


@app.get("/photos/{name}")
def photos(name: str, role: str = Query("staff")):
    """Owner photos are only served to the guard/manager view (see README:
    in production put this behind real authentication)."""
    if role not in ("staff", "manager"):
        raise HTTPException(403, "دسترسی به تصویر مالک مجاز نیست")
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "bad name")
    p = PHOTOS / name
    if not p.exists():
        raise HTTPException(404, "not found")
    return FileResponse(p)


@app.get("/api/version")
def version_info():
    vf = ROOT / "version.json"
    if vf.exists():
        try:
            return json.loads(vf.read_text("utf-8"))
        except Exception:
            pass
    return {"version": APP_VERSION, "history": []}


def _lan_addresses() -> List[str]:
    """Best-effort list of this machine's LAN IPv4 addresses (what a phone on the
    same Wi-Fi would type to reach the dashboard, and where the phone camera can
    be reached from)."""
    ips: List[str] = []
    try:
        import socket
        for target in (("8.8.8.8", 80), ("1.1.1.1", 80)):   # no packet is sent, just picks the route
            so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                so.connect(target)
                ip = so.getsockname()[0]
                if ip and not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
            finally:
                so.close()
    except Exception:
        pass
    try:
        import socket
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except Exception:
        pass
    # 169.254.x.x means "link-local / no real network" - keep it only as a last resort
    real = [ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254.")]
    link = [ip for ip in ips if ip.startswith("169.254.")]
    return (real + link)[:3]


@app.get("/api/health")
def health():
    st = db.settings()
    cams = cam_mgr.all_status() if cam_mgr else {}
    live = sum(1 for x in cams.values() if x.get("state") == "live")
    try:
        b_summary = barrier_mgr.health_summary()
    except Exception:
        b_summary = {"enabled": False, "total": 0, "connected": 0, "faults": 0, "barriers": []}
    return {"ok": True, "reader_loaded": _reader is not None,
            "engine_ok": not _reader_is_broken(),
            "engine_error": _reader_fail_msg if _reader_is_broken() else "",
            "models": sorted(p.name for p in (ROOT / "models").glob("*.pt")),
            "version": APP_VERSION,
            "speed_profile": st.get("speed_profile", "fast"),
            "engine": st.get("engine", "yolo11"),
            "windows7_profile": _WIN7_CLASSIC_ONLY,
            "presence_seconds": st.get("presence_seconds", "300"),
            "threads": THREADS,
            "lan_addresses": _lan_addresses(),
            "cameras_live": live,
            "active_recognitions": _active_recognitions,
            "cameras_total": len(cams),
            "barriers": b_summary,
            "errors": errlog.count()}


# --------------------------------------------------------------------------- #
# «دفتر خطاها» — plain-language error log for the operator                   #
# --------------------------------------------------------------------------- #
class ErrorIn(BaseModel):
    source: Optional[str] = None
    title: Optional[str] = None
    detail: Optional[str] = None
    hint: Optional[str] = None
    code: Optional[str] = None
    severity: Optional[str] = None


@app.get("/api/errors")
def errors_list(limit: int = 100, source: Optional[str] = None):
    return {"count": errlog.count(), "items": errlog.list(limit=limit, source=source)}


@app.post("/api/errors")
def errors_add(body: ErrorIn):
    """Browser-side problems (webcam denied, upload failed, connection lost) are
    written by the page itself so they show up in the same place as server errors."""
    rec = errlog.add(body.source or "مرورگر", body.title or "خطای مرورگر",
                     body.detail or "", body.hint or "", body.code or "client",
                     body.severity or "error")
    return {"ok": True, "record": rec}


@app.delete("/api/errors")
def errors_clear():
    n = errlog.clear()
    return {"ok": True, "cleared": n}


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    """Any unexpected server error is logged in plain Persian and answered with a
    readable JSON message instead of a bare «Internal Server Error»."""
    detail = f"{type(exc).__name__}: {exc}"
    errlog.add("سرور", "خطای غیرمنتظره در سامانه", f"{request.method} {request.url.path} — {detail}",
               code="server")
    return JSONResponse(status_code=500,
                        content={"detail": "خطای داخلی سامانه — جزئیات در صفحهٔ «خطاهای سامانه» ثبت شد",
                                 "error": detail})


class _BodyLimitMiddleware:
    """سقف اندازهٔ بدنه پیش از پارس (v1.15.2): بدنهٔ غول‌پیکر نباید RAM را پیش از
    بررسی‌های داخل اندپوینت پر کند. فقط Content-Length صریح را می‌گیرد؛ بدنه‌های
    chunked همچنان با سقف‌های داخل اندپوینت‌ها مهار می‌شوند."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("method") in ("POST", "PUT", "PATCH"):
            limit = (MAX_CLIP_BYTES + 4 * 1024 * 1024 if scope.get("path") == "/api/recognize-video"
                     else 16 * 1024 * 1024)
            for k, v in scope.get("headers") or []:
                if k.lower() == b"content-length":
                    try:
                        too_big = int(v) > limit
                    except (TypeError, ValueError):
                        too_big = False
                    if too_big:
                        resp = JSONResponse(
                            status_code=413,
                            content={"detail": "حجم درخواست بیشتر از حد مجاز است"})
                        await resp(scope, receive, send)
                        return
                    break
        await self.app(scope, receive, send)


app.add_middleware(_BodyLimitMiddleware)

app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")
