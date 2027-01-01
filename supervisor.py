"""supervisor.py — ناظر و به‌روزرسان خودکار ساکت (v1.12.0)

نحوهٔ کار:
  1. سرور (uvicorn + server:app) را به‌صورت زیرپروسه اجرا و نگهبانی می‌کند؛
     اگر سرور کرش کند با تأخیر تصاعدی دوباره بالا می‌آید.
  2. در پس‌زمینه (بدون هیچ مزاحمتی برای کاربر) هر چند دقیقه یک‌بار کانال
     انتشار را چک می‌کند: اول سوپابیس (اگر در cloud.json فعال باشد)، بعد
     مانیفست گیت‌هاب (updates/stable.json). بدون اینترنت، بی‌صدا رد می‌شود
     و دفعهٔ بعد دوباره تلاش می‌کند — سیستم محلی مثل همیشه کار می‌کند.
  3. اگر نسخهٔ جدیدتری بود: دانلود در پس‌زمینه + بررسی SHA-256، صبر تا
     لحظهٔ خالی (هیچ تشخیص فعالی نیست)، توقف کوتاه سرور، اعمال با
     updater.py (همراه با بکاپ)، راه‌اندازی مجدد و چک سلامت /api/health.
     اگر بالا نیامد، خودکار rollback می‌شود و نسخهٔ ناموفق تا ۲۴ ساعت
     دوباره تلاش نمی‌شود.

غیرفعال کردن: متغیر محیطی AUTOUPDATE_ENABLED=0 (سرور مثل قبل تنها اجرا می‌شود).
اجرا: python supervisor.py   (از run.bat / run-win7.bat / run.sh صدا زده می‌شود)
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
UPDATES = DATA / "updates"
LOG_FILE = DATA / "autoupdate.log"
STATUS_FILE = DATA / "autoupdate-status.json"
DEVICE_FILE = DATA / "device_id.txt"
UPDATE_NOW_FLAG = DATA / "update_now.flag"
FAILED_FILE = UPDATES / "failed.json"

DEFAULT_MANIFEST_URL = ("https://github.com/aliam664/par/raw/refs/heads/main/"
                        "updates/stable.json")
MAX_ZIP_BYTES = 60 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = "[autoupdate %s] %s" % (_now(), msg)
    print(line, flush=True)
    try:
        UPDATES.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1024 * 1024:
            LOG_FILE.replace(LOG_FILE.with_suffix(".old.log"))
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def vkey(version: str) -> tuple:
    out = []
    for part in str(version).split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


def local_version() -> str:
    v = _load_json(ROOT / "version.json")
    return str(v.get("version") or "0.0.0")


class Config:
    def __init__(self) -> None:
        user = _load_json(ROOT / "autoupdate.json")
        cloud = _load_json(ROOT / "cloud.json")

        def env_bool(name: str, default: bool) -> bool:
            raw = os.environ.get(name)
            if raw is None:
                return default
            return raw.strip().lower() not in ("0", "false", "no", "off", "")

        self.enabled = env_bool("AUTOUPDATE_ENABLED", bool(user.get("enabled", True)))
        self.port = int(os.environ.get("PORT") or user.get("port") or 8000)
        try:
            self.check_interval_s = int(os.environ.get("AUTOUPDATE_INTERVAL_S")
                                        or user.get("check_interval_s") or 1800)
        except Exception:
            self.check_interval_s = 1800
        self.check_interval_s = max(2, self.check_interval_s)
        self.idle_max_wait_s = int(user.get("idle_max_wait_s") or 600)
        self.manifest_url = (os.environ.get("AUTOUPDATE_MANIFEST_URL")
                             or user.get("manifest_url") or DEFAULT_MANIFEST_URL)
        # Supabase (اختیاری): فقط وقتی cloud.json فعال و پر باشد.
        self.sb_url = str(cloud.get("supabase_url") or "").rstrip("/")
        self.sb_key = str(cloud.get("supabase_anon_key") or "")
        self.sb_enabled = bool(cloud.get("enabled", False)) and bool(self.sb_url) \
            and bool(self.sb_key) and env_bool("AUTOUPDATE_SUPABASE", True)
        self.table_prefix = str(cloud.get("table_prefix") or "lpr_")


def http_get_json(url: str, headers: Optional[Dict[str, str]] = None,
                  timeout: float = 20.0) -> Any:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))


def http_download(url: str, dest: Path, timeout: float = 60.0) -> Path:
    req = urllib.request.Request(url)
    written = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, \
            open(dest, "wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_ZIP_BYTES:
                raise ValueError("download too large")
            out.write(chunk)
    return dest


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(256 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class Supervisor:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.proc: Optional[subprocess.Popen] = None
        self.proc_started = 0.0
        self.device_id = self._device_id()
        UPDATES.mkdir(parents=True, exist_ok=True)
        self._status = {"state": "starting", "local_version": local_version(),
                        "device_id": self.device_id}
        self._immediate_check = False   # UPDATE_NOW از مرکز کنترل
        self._force_apply = False       # UPDATE_ALL: بدون انتظار بیکاری
        self._cmd_lock = threading.Lock()

    # ---------------------------------------------------------- utilities
    def _device_id(self) -> str:
        try:
            if DEVICE_FILE.exists():
                v = DEVICE_FILE.read_text(encoding="utf-8").strip()
                if v:
                    return v
            v = uuid.uuid4().hex
            DATA.mkdir(parents=True, exist_ok=True)
            DEVICE_FILE.write_text(v, encoding="utf-8")
            return v
        except Exception:
            return "unknown-device"

    def set_status(self, state: str, **kw: Any) -> None:
        self._status.update(kw)
        self._status["state"] = state
        self._status["local_version"] = local_version()
        self._status["updated_at"] = _now()
        try:
            STATUS_FILE.write_text(json.dumps(self._status, ensure_ascii=False,
                                              indent=2), encoding="utf-8")
        except Exception:
            pass

    def health(self) -> Optional[Dict[str, Any]]:
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/health" % self.cfg.port)
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    # ---------------------------------------------------------- server mgmt
    def start_server(self) -> None:
        cmd = [sys.executable, "-m", "uvicorn", "server:app",
               "--host", "0.0.0.0", "--port", str(self.cfg.port)]
        log("starting server (pid follows): " + " ".join(cmd))
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT))
        self.proc_started = time.time()

    def stop_server(self, timeout_s: float = 15.0) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=timeout_s)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def wait_healthy(self, timeout_s: float = 90.0) -> bool:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                return False
            h = self.health()
            if h and h.get("ok") and h.get("engine_ok", True):
                return True
            time.sleep(2)
        return False

    # ---------------------------------------------------------- cloud
    def _sb_headers(self) -> Dict[str, str]:
        key = self.cfg.sb_key
        return {"apikey": key, "Authorization": "Bearer " + key,
                "Accept": "application/json"}

    def heartbeat(self, status: str) -> None:
        if not self.cfg.sb_enabled:
            return
        try:
            body = json.dumps({
                "device_id": self.device_id,
                "app_version": local_version(),
                "hostname": socket.gethostname(),
                "status": status,
                "last_seen": datetime.now(timezone.utc).isoformat(),
            }).encode("utf-8")
            url = "%s/rest/v1/%sdevices?on_conflict=device_id" % (
                self.cfg.sb_url, self.cfg.table_prefix)
            req = urllib.request.Request(url, data=body, method="POST", headers={
                **self._sb_headers(), "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates"})
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as exc:
            log("heartbeat skipped: %s" % exc)

    def fetch_manifest(self) -> Optional[Dict[str, Any]]:
        # ۱) سوپابیس (اگر فعال باشد)
        if self.cfg.sb_enabled:
            try:
                url = ("%s/rest/v1/%sapp_releases?select=version,zip_url,sha256"
                       "&published=eq.true&limit=20" % (self.cfg.sb_url,
                                                       self.cfg.table_prefix))
                rows = http_get_json(url, headers=self._sb_headers())
                usable = [r for r in (rows or [])
                          if r.get("version") and r.get("zip_url") and r.get("sha256")]
                if usable:
                    usable.sort(key=lambda r: vkey(r["version"]))
                    return usable[-1]
            except Exception as exc:
                log("supabase manifest unavailable (%s) — trying github" % exc)
        # ۲) گیت‌هاب (کانال پشتیبان همیشگی)
        try:
            man = http_get_json(self.cfg.manifest_url)
            if man and man.get("version") and man.get("zip_url") and man.get("sha256"):
                return man
        except Exception as exc:
            log("manifest check skipped (offline?): %s" % exc)
        return None

    # ---------------------------------------------------------- update flow
    def _failed_versions(self) -> Dict[str, float]:
        return _load_json(FAILED_FILE)

    def _mark_failed(self, version: str) -> None:
        failed = self._failed_versions()
        failed[version] = time.time()
        try:
            FAILED_FILE.write_text(json.dumps(failed), encoding="utf-8")
        except Exception:
            pass

    def _recently_failed(self, version: str) -> bool:
        ts = self._failed_versions().get(version)
        return bool(ts) and (time.time() - float(ts)) < 24 * 3600

    def _wait_idle(self) -> bool:
        """صبر تا هیچ تشخیص فعالی نباشد (۳ بررسی پیاپی)؛ حداکثر idle_max_wait_s."""
        deadline = time.time() + self.cfg.idle_max_wait_s
        quiet = 0
        while time.time() < deadline:
            h = self.health()
            if h is not None and not h.get("active_recognitions"):
                quiet += 1
                if quiet >= 3:
                    return True
            else:
                quiet = 0
            time.sleep(3)
        return False

    def _run_updater(self, *args: str) -> int:
        cmd = [sys.executable, "updater.py"] + list(args)
        log("running: " + " ".join(cmd))
        try:
            done = subprocess.run(cmd, cwd=str(ROOT), timeout=600,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out = done.stdout.decode("utf-8", "replace")[-2000:]
            if out.strip():
                log("updater output: " + out.replace("\n", " | "))
            return int(done.returncode)
        except Exception as exc:
            log("updater failed to run: %s" % exc)
            return 1

    def tick(self) -> None:
        """یک چرخهٔ بررسی آپدیت (فقط وقتی سرور بالا است صدا زده می‌شود)."""
        self.heartbeat("running")
        man = self.fetch_manifest()
        if not man:
            self.set_status("idle")
            return
        new_ver = str(man["version"])
        cur_ver = local_version()
        if vkey(new_ver) <= vkey(cur_ver):
            self.set_status("idle", latest_version=new_ver)
            return
        if self._recently_failed(new_ver):
            log("version %s failed recently — skipping for now" % new_ver)
            self.set_status("failed_recently", target_version=new_ver)
            return
        log("new version %s available (current %s) — downloading in background"
            % (new_ver, cur_ver))
        self.set_status("downloading", target_version=new_ver)
        staged = UPDATES / ("staged-%s.zip" % new_ver)
        tmp = UPDATES / ("download-%s.zip.tmp" % new_ver)
        try:
            http_download(str(man["zip_url"]), tmp)
            digest = sha256_file(tmp)
            if digest.lower() != str(man["sha256"]).lower():
                log("SHA-256 mismatch for %s — refusing update" % new_ver)
                self.set_status("hash_mismatch", target_version=new_ver)
                return
            with zipfile.ZipFile(str(tmp)) as zf:
                if zf.testzip() is not None:
                    log("zip corrupt: %s" % new_ver)
                    return
                inner = json.loads(zf.read("update.json").decode("utf-8"))
            if str(inner.get("version")) != new_ver:
                log("manifest version mismatch inside zip: %s != %s"
                    % (inner.get("version"), new_ver))
                return
            tmp.replace(staged)
        except Exception as exc:
            log("download/verify failed: %s" % exc)
            self.set_status("download_failed", target_version=new_ver,
                            last_error=str(exc)[:300])
            try:
                tmp.unlink()
            except Exception:
                pass
            return

        log("update %s staged — waiting for an idle moment" % new_ver)
        self.set_status("ready", target_version=new_ver)
        with self._cmd_lock:
            force = self._force_apply
            self._force_apply = False
        if force:
            log("UPDATE_ALL — applying immediately (cameras/barriers paused)")
        elif self._wait_idle():
            log("system idle — applying %s" % new_ver)
        else:
            log("no idle moment within grace period — applying anyway (brief restart)")
        # اعمال: توقف کوتاه سرور → آپدیتر → بالا آمدن → چک سلامت
        # مرتب‌سازی خاموشی: نخست دوربین‌ها/راهبند از HTTP توقف می‌شوند (پالس وسط کار نمی‌ماند)
        try:
            import urllib.request
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/barrier/__all__/pause" % self.cfg.port, method="POST")
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:
            pass   # سرور شاید از قبل خاموش باشد؛ مرتب‌سازی تلاشی است
        self.stop_server()
        rc = self._run_updater("update", str(staged))
        self.start_server()
        healthy = (rc == 0) and self.wait_healthy(90)
        if healthy:
            log("update to %s applied and healthy" % new_ver)
            self.set_status("updated", target_version=new_ver,
                            local_version=new_ver)
            try:
                staged.unlink()
            except Exception:
                pass
            self.heartbeat("updated")
            return
        log("update %s did not become healthy — rolling back" % new_ver)
        self.stop_server()
        self._mark_failed(new_ver)
        self._run_updater("rollback")
        self.start_server()
        if self.wait_healthy(90):
            self.set_status("rolled_back", target_version=new_ver)
            log("rollback complete — back on %s" % local_version())
        else:
            self.set_status("rollback_failed", target_version=new_ver)
            log("WARNING: rollback also unhealthy — check data/autoupdate.log")

    # ---------------------------------------------------------- main loop
    def run(self) -> int:
        cfg = self.cfg
        log("supervisor started (updates %s, interval %ss, supabase %s, version %s)"
            % ("ON" if cfg.enabled else "OFF", cfg.check_interval_s,
               "ON" if cfg.sb_enabled else "off", local_version()))
        self.start_server()
        self.set_status("running")
        # مرکز کنترل: حلقهٔ سبک دستورهای راه دور (به‌روزرسانی فوری) — مستقل از فاصلهٔ آپدیت
        if cfg.sb_enabled:
            try:
                import cloud_link
                threading.Thread(target=self._commands_loop, daemon=True,
                                 name="cloud-commands").start()
            except Exception as exc:
                log("cloud commands loop skipped: %s" % exc)
        last_check = 0.0
        crash_delay = 2.0
        try:
            while True:
                proc = self.proc
                if proc is not None and proc.poll() is not None:
                    rc = int(proc.returncode)
                    uptime = time.time() - self.proc_started
                    if rc == 75:      # درخواست ری‌استارت تمیز
                        log("server requested restart — relaunching")
                        self.start_server()
                        continue
                    if rc == 0:
                        log("server stopped cleanly — supervisor exiting")
                        return 0
                    if uptime > 60:
                        crash_delay = 2.0
                    log("server crashed (rc=%s) — restart in %.0fs" % (rc, crash_delay))
                    time.sleep(crash_delay)
                    crash_delay = min(crash_delay * 2, 60)
                    self.start_server()
                    continue
                cmd_fired = False
                with self._cmd_lock:
                    if self._immediate_check:
                        self._immediate_check = False
                        cmd_fired = True
                if cmd_fired:
                    log("cloud command — immediate update check")
                    last_check = 0.0
                if cfg.enabled and time.time() - last_check >= cfg.check_interval_s:
                    last_check = time.time()
                    try:
                        self.tick()
                    except Exception as exc:
                        log("update tick error: %s" % exc)
                        self.set_status("tick_error", last_error=str(exc)[:300])
                time.sleep(1)
        except KeyboardInterrupt:
            log("stop requested — shutting down server")
            self.stop_server(10)
            return 0

    def _commands_loop(self) -> None:
        """هر ۶۰ ثانیه دستورهای در انتظار این دستگاه را از مرکز کنترل می‌گیرد و اجرا می‌کند.

        UPDATE_NOW → بررسی فوری آپدیت (باند ۱). UPDATE_ALL → بررسی فوری + آپدیت بدون انتظار
        برای لحظهٔ بیکاری (باند ۲، از پنل فعال می‌شود)."""
        try:
            import cloud_link
            link = cloud_link.CloudLink()
        except Exception:
            return
        while True:
            try:
                for row in link.poll_commands():
                    cmd = str(row.get("command") or "").upper()
                    log("cloud command %s → %s" % (cmd, row.get("result")))
                    if row.get("result") == "ok" and cmd in ("UPDATE_NOW", "UPDATE_ALL"):
                        with self._cmd_lock:
                            if cmd == "UPDATE_ALL":
                                self._force_apply = True
                            self._immediate_check = True
            except Exception:
                pass
            time.sleep(60)


def main() -> int:
    random.seed()
    cfg = Config()
    try:
        return Supervisor(cfg).run()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
