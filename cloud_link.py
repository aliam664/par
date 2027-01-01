# -*- coding: utf-8 -*-
"""پیوند ابری (Supabase) — مرکز کنترل: قفل از راه دور، دستورها و رخدادها.

v1.26.3 — این ماژول مشترک است:
  • سرور (server.py) از آن برای «وضعیت قفل» و «بارگذاری رخدادها» استفاده می‌کند.
  • supervisor از بخش دستورها برای «به‌روزرسانی فوری» استفاده می‌کند.

پیکربندی: فایل cloud.json در ریشهٔ پروژه (همان که supervisor می‌خواند):

{
  "enabled": true,
  "supabase_url": "https://YOUR-PROJECT.supabase.co",
  "supabase_anon_key": "...",
  "table_prefix": "lpr_",
  "grace_hours": 72,           ← اگر ابر در دسترس نبود، تا این ساعت‌ها با آخرین اجازه کار می‌کند
  "unregistered": "allow",     ← دستگاهی که در پنل ثبت نشده: allow یا lock
  "events_share": true         ← ارسال خلاصهٔ رخدادها (پلاک/زمان/وضعیت) برای جست‌وجوی بین‌دستگاهی
}

جدول‌های Supabase (supabase-schema.sql):
  {prefix}device_policy    ← وضعیت هر دستگاه: active / locked / suspended + expires_at + note
  {prefix}global_policy    ← کلید اصلی: id='global' و status='active' یا 'locked'
  {prefix}device_commands  ← دستورهای راه دور (فعلاً UPDATE_NOW)
  {prefix}events           ← خلاصهٔ رخدادهای پلاک برای جست‌وجو
  {prefix}devices          ← heartbeat دستگاه‌ها (از قبل موجود)

ایمنی: فقط کلید anon در سمت دستگاه/پنل است؛ مرز دسترسی = RLS در Supabase.
کلید service_role هرگز داخل برنامه یا بستهٔ نصب نمی‌آید.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DEVICE_FILE = DATA / "device_id.txt"
STATE_FILE = DATA / "cloud_state.json"
UPDATE_NOW_FLAG = DATA / "update_now.flag"


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _device_id() -> str:
    """همان شناسه‌ای که supervisor می‌سازد (data/device_id.txt) — یک منبع واحد."""
    try:
        if DEVICE_FILE.exists():
            v = DEVICE_FILE.read_text(encoding="utf-8").strip()
            if v:
                return v
    except Exception:
        pass
    v = uuid.uuid4().hex
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        DEVICE_FILE.write_text(v, encoding="utf-8")
    except Exception:
        pass
    return v


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Any) -> Optional[float]:
    try:
        txt = str(value or "").strip()
        if not txt:
            return None
        if txt.endswith("Z"):
            txt = txt[:-1] + "+00:00"
        return datetime.fromisoformat(txt).timestamp()
    except Exception:
        return None


def _http_json(url: str, headers: Dict[str, str], method: str = "GET",
               body: Optional[bytes] = None, timeout: float = 15.0) -> Any:
    """نقطهٔ واحد شبکه — در تست‌ها stub می‌شود."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(1_000_000)
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


class LockState:
    """نتیجهٔ ارزیابی سیاست — ویژگی‌های ساده برای مصرف راحت."""

    def __init__(self, locked: bool, reason: str = "", note: str = "",
                 device_id: str = "") -> None:
        self.locked = bool(locked)
        self.reason = reason          # device | global | unregistered | expired | grace | offline_first
        self.note = str(note or "")
        self.device_id = device_id


class CloudLink:
    """وضعیت قفل، صف رخدادها و دستورهای راه دور — بدون هیچ وابستگی خارجی."""

    def __init__(self, cfg_path: Optional[Path] = None) -> None:
        self.cfg = _load_json(Path(cfg_path) if cfg_path else ROOT / "cloud.json")
        self.enabled = bool(self.cfg.get("enabled")) and bool(str(self.cfg.get("supabase_url") or "").strip()) \
            and bool(str(self.cfg.get("supabase_anon_key") or "").strip())
        self.url = str(self.cfg.get("supabase_url") or "").rstrip("/")
        self.key = str(self.cfg.get("supabase_anon_key") or "")
        self.prefix = str(self.cfg.get("table_prefix") or "lpr_")
        self.grace_hours = max(1.0, float(self.cfg.get("grace_hours") or 72))
        self.unregistered = "lock" if str(self.cfg.get("unregistered") or "allow").strip().lower() == "lock" else "allow"
        self.events_enabled = self.enabled and bool(self.cfg.get("events_share", True))
        self.device_id = _device_id()
        self.hostname = socket.gethostname()
        self.app_version = str(_load_json(ROOT / "version.json").get("version") or "")
        self._lock = threading.Lock()
        self._policy: Optional[LockState] = None
        self._events: deque = deque(maxlen=800)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        state = _load_json(STATE_FILE)
        self._first_attempt = float(state.get("first_attempt") or 0.0)
        self._last_ok = float(state.get("last_ok") or 0.0)

    # ------------------------------------------------------------ infra
    def _headers(self) -> Dict[str, str]:
        return {"apikey": self.key, "Authorization": "Bearer " + self.key,
                "Accept": "application/json", "Content-Type": "application/json"}

    def _save_state(self) -> None:
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps({
                "first_attempt": self._first_attempt, "last_ok": self._last_ok,
            }, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    @property
    def locked(self) -> bool:
        st = self._policy
        return bool(st and st.locked)

    def state(self) -> LockState:
        st = self._policy
        if st is None:
            st = LockState(False, "", "", self.device_id)
        return st

    # ------------------------------------------------------------ سیاست
    def _eval(self, dev: Optional[dict], glob: Optional[dict]) -> LockState:
        if dev is not None and str(dev.get("status") or "active").strip().lower() != "active":
            return LockState(True, "device", str(dev.get("note") or "این دستگاه از مرکز کنترل بسته شده است"),
                             self.device_id)
        if glob is not None and str(glob.get("status") or "active").strip().lower() == "locked":
            return LockState(True, "global", str(glob.get("note") or "سامانه از مرکز کنترل موقتاً بسته شده است"),
                             self.device_id)
        exp = _parse_iso(dev.get("expires_at")) if dev else None
        if exp and time.time() > exp:
            return LockState(True, "expired", "مهلت استفادهٔ این دستگاه به پایان رسیده است", self.device_id)
        if dev is None and self.unregistered == "lock":
            return LockState(True, "unregistered",
                             "این دستگاه در مرکز کنترل ثبت نشده است — با مدیر تماس بگیرید", self.device_id)
        return LockState(False, "", "", self.device_id)

    def refresh_policy(self) -> LockState:
        """از Supabase سیاست را می‌گیرد؛ با خطای شبکه طبق مهلت (grace) تصمیم می‌گیرد."""
        if not self.enabled:
            st = LockState(False, "", "", self.device_id)
            with self._lock:
                self._policy = st
            return st
        now = time.time()
        if not self._first_attempt:
            self._first_attempt = now
        dev = glob = None
        ok = False
        try:
            rows = _http_json(
                f"{self.url}/rest/v1/{self.prefix}device_policy"
                f"?device_id=eq.{self.device_id}&select=status,note,expires_at",
                self._headers()) or []
            dev = rows[0] if rows else None
            rows = _http_json(
                f"{self.url}/rest/v1/{self.prefix}global_policy?id=eq.global&select=status,note",
                self._headers()) or []
            glob = rows[0] if rows else None
            ok = True
        except Exception:
            ok = False
        if ok:
            self._last_ok = now
            st = self._eval(dev, glob)
        else:
            if not self._last_ok and now - self._first_attempt > self.grace_hours * 3600:
                st = LockState(True, "grace", "اتصال به مرکز کنترل برقرار نشد و مهلت اولیه به پایان رسید",
                               self.device_id)
            elif self._last_ok and now - self._last_ok > self.grace_hours * 3600:
                st = LockState(True, "grace", "اتصال به مرکز کنترل طولانی قطع بود و مهلت به پایان رسید",
                               self.device_id)
            else:
                st = LockState(False, "", "", self.device_id)   # داخل مهلت — آزاد
        self._save_state()
        with self._lock:
            self._policy = st
        return st

    # ------------------------------------------------------------ رخدادها
    def submit_event(self, plate_key: str, plate: str, status: int,
                     direction: str = "", camera: str = "", ts: Optional[float] = None) -> None:
        if not self.events_enabled:
            return
        try:
            ev = {
                "device_id": self.device_id,
                "hostname": self.hostname,
                "app_version": self.app_version,
                "plate_key": str(plate_key or "")[:40],
                "plate": str(plate or "")[:40],
                "status": int(status),
                "direction": str(direction or "")[:20],
                "camera": str(camera or "")[:80],
                "ts": datetime.fromtimestamp(ts or time.time(), timezone.utc).isoformat(),
            }
        except Exception:
            return
        with self._lock:
            self._events.append(ev)

    def flush_events(self, batch: int = 200) -> int:
        """همهٔ صف را می‌فرستد؛ تعداد رکورد فرستاده‌شده را برمی‌گرداند (خطا = صفر)."""
        if not self.enabled or not self.events_enabled:
            with self._lock:
                n = len(self._events)
                self._events.clear()
                return 0
        sent = 0
        while True:
            with self._lock:
                if not self._events:
                    break
                chunk = [self._events.popleft() for _ in range(min(batch, len(self._events)))]
            try:
                body = json.dumps(chunk).encode("utf-8")
                _http_json(f"{self.url}/rest/v1/{self.prefix}events", self._headers(),
                           method="POST", body=body)
                sent += len(chunk)
            except Exception:
                with self._lock:
                    for ev in reversed(chunk):
                        self._events.appendleft(ev)   # بعداً دوباره؛ صف سقف دارد
                break
        return sent

    def pending_events(self) -> int:
        with self._lock:
            return len(self._events)

    # ------------------------------------------------------------ دستورها (سمت supervisor)
    def poll_commands(self) -> List[dict]:
        """دستورهای در انتظار این دستگاه را می‌گیرد و اجرا می‌کند (UPDATE_NOW / UPDATE_ALL)."""
        if not self.enabled:
            return []
        done: List[dict] = []
        try:
            rows = _http_json(
                f"{self.url}/rest/v1/{self.prefix}device_commands"
                f"?device_id=eq.{self.device_id}&status=eq.pending&select=id,command,args&order=id.asc&limit=20",
                self._headers()) or []
        except Exception:
            return []
        for row in rows:
            cid = row.get("id")
            cmd = str(row.get("command") or "").strip().upper()
            try:
                if cmd in ("UPDATE_NOW", "UPDATE_ALL"):
                    DATA.mkdir(parents=True, exist_ok=True)
                    UPDATE_NOW_FLAG.write_text(_iso_now(), encoding="utf-8")
                result = "ok"
            except Exception as exc:
                result = f"error: {exc}"
            try:
                body = json.dumps({"status": "done", "processed_at": _iso_now(),
                                   "result": result}).encode("utf-8")
                _http_json(f"{self.url}/rest/v1/{self.prefix}device_commands?id=eq.{cid}",
                           self._headers(), method="PATCH", body=body)
            except Exception:
                pass
            done.append({"id": cid, "command": cmd, "result": result})
        return done

    # ------------------------------------------------------------ حلقهٔ سرور
    def start_background(self, interval_s: float = 120.0) -> None:
        if self._thread is not None or not self.enabled:
            return
        def _loop() -> None:
            first = True
            while not self._stop.is_set():
                try:
                    st = self.refresh_policy()
                    self.flush_events()
                    if first:
                        self._log(f"cloud: policy locked={st.locked} reason={st.reason or '-'}")
                        first = False
                except Exception:
                    pass
                self._stop.wait(max(10.0, float(interval_s)))
        self._thread = threading.Thread(target=_loop, daemon=True, name="cloud-link")
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()

    @staticmethod
    def _log(msg: str) -> None:
        try:
            print("[cloud]", msg)
        except Exception:
            pass
