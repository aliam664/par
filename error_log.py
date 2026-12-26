"""
error_log.py — «دفتر خطاها» (the plain-language error log shown to the operator).

Every error that matters to a non-technical operator (camera cannot connect, a
frame failed to read, a server call failed, the browser lost the webcam) is
written here as one small JSON line:

    {"ts": "2026-12-21 19:22:05", "source": "دوربین", "title": "دوربین گوشی وصل نشد",
     "detail": "آدرس، نام کاربری/رمز، شبکه یا روشن بودن دوربین را بررسی کنید",
     "hint": "آدرس را در مرورگر باز کنید…", "code": "cam_connect"}

The file lives in data/errors.jsonl, is capped at MAX_LINES (old lines are
dropped), and is read by GET /api/errors for the «خطاهای سامانه» page.
Writing must never raise: a broken log must never break a camera or a request.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_LINES = 500
KEEP_AFTER_TRIM = 300

# Known problems → what the operator should actually do. Keys are stable codes.
HINTS: dict[str, str] = {
    "cam_connect": "آدرس دوربین را در مرورگر باز کنید؛ اگر آنجا هم باز نشد مشکل از شبکه یا خود دوربین است.",
    "cam_no_frame": "دوربین روشن است ولی تصویر نمی‌آید — کابل/شبکه را چک کنید و دوباره «اتصال» را بزنید.",
    "cam_url": "آدرس باید با rtsp:// یا http:// شروع شود و کامل باشد (مثل http://192.168.1.45:8080/video).",
    "cam_timeout": "دوربین جواب نمی‌دهد — IP را چک کنید و مطمئن شوید گوشی/دوربین به همان وای‌فای وصل است.",
    "barrier": "ماژول رابط راهبند (آردوینو/USB) و کابل و پورت COM آن را بررسی کنید؛ راهنمای اتصال راهبند داخل بسته آپدیت است.",
    "barrier_motion": "حرکت بوم کامل نشد — فتوسل، لیمیت‌سوئیچ‌ها و مسیر حرکت بوم را بررسی کنید.",
    "frame_read": "تصویر تار یا کم‌نور است — دوربین را ثابت کنید و نور کافی فراهم کنید.",
    "server": "سامانه را ببندید و دوباره اجرا کنید (run.bat). اگر تکرار شد، همین پیام را برای پشتیبانی بفرستید.",
    "webcam": "صفحه را با http://localhost:8000 باز کنید و اجازهٔ دوربین را به مرورگر بدهید.",
}


class ErrorLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        # شمارندهٔ تکراریِ در حافظه (v1.15.2): ادغام ردیف تکراری هر بار فایل را از نو نمی‌نویسد
        self._pend_sig: tuple | None = None
        self._pend_count = 0
        self._pend_flushed = 0
        self._pend_flush_ts = 0.0
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    def add(self, source: str, title: str, detail: str = "", hint: str = "",
            code: str = "", severity: str = "error") -> dict[str, Any]:
        rec = {
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "epoch": round(time.time(), 3),
            "source": str(source or "")[:40],
            "title": str(title or "")[:160],
            "detail": str(detail or "")[:600],
            "hint": str(hint or HINTS.get(code, ""))[:400],
            "code": str(code or "")[:40],
            "severity": severity if severity in ("error", "warn", "info") else "error",
        }
        try:
            with self._lock:
                self._write(rec)
        except Exception:
            pass                                   # logging must never break a request
        return rec

    def _write(self, rec: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False)
        # de-duplicate: the same title+code within 5 min is counted, not repeated
        lines = self._read_lines()
        if lines:
            try:
                last = json.loads(lines[-1])
                if (last.get("title") == rec["title"] and last.get("code") == rec["code"]
                        and last.get("source") == rec["source"]
                        and 0 <= rec["epoch"] - float(last.get("epoch", 0)) < 300):
                    sig = (rec["source"], rec["title"], rec["code"])
                    if self._pend_sig == sig:
                        self._pend_count += 1
                    else:
                        self._pend_sig = sig
                        self._pend_count = int(last.get("count", 1)) + 1
                        self._pend_flushed = int(last.get("count", 1))
                    rec["count"] = self._pend_count
                    rec["first_ts"] = last.get("first_ts", last.get("ts"))
                    rec["ts"] = last.get("ts")       # keep the original time, show «×N» for repeats
                    # در طوفان خطا (مثلاً دوربینِ در حال قطع‌ووصل) هر تکرار فایل را از نو نمی‌نویسد؛
                    # شمارنده در حافظه نگه داشته می‌شود و حداکثر هر ۱۵ ثانیه (یا هر ۱۰ تکرار) می‌نشیند.
                    # list() همیشه شمارندهٔ تازهٔ حافظه را نشان می‌دهد.
                    now = time.time()
                    if (self._pend_count - self._pend_flushed >= 10
                            or now - self._pend_flush_ts >= 15):
                        lines[-1] = json.dumps(rec, ensure_ascii=False)
                        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                        self._pend_flushed = self._pend_count
                        self._pend_flush_ts = now
                    return
            except Exception:
                pass
        if self._pend_sig and lines:
            # شمارندهٔ معلق قبلی را در همین نوشتن روی دیسک بنشان (وگرنه با ردیف تازه گم می‌شد)
            try:
                last = json.loads(lines[-1])
                if (last.get("source"), last.get("title"), last.get("code")) == self._pend_sig \
                        and int(last.get("count", 1)) < self._pend_count:
                    last["count"] = self._pend_count
                    lines[-1] = json.dumps(last, ensure_ascii=False)
            except Exception:
                pass
        lines.append(line)
        if len(lines) > MAX_LINES:
            lines = lines[-KEEP_AFTER_TRIM:]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._pend_sig = None
        self._pend_count = 0
        self._pend_flushed = 0
        self._pend_flush_ts = time.time()

    def _read_lines(self) -> list[str]:
        try:
            if not self.path.exists():
                return []
            return [ln for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except Exception:
            return []

    # ------------------------------------------------------------------ #
    def list(self, limit: int = 100, source: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for ln in reversed(self._read_lines()):
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if source and rec.get("source") != source:
                continue
            if not rec.get("hint"):
                rec["hint"] = HINTS.get(rec.get("code", ""), "")
            out.append(rec)
            if len(out) >= max(1, min(int(limit or 100), MAX_LINES)):
                break
        if self._pend_sig and self._pend_count:
            for rec in out:                 # شمارندهٔ حافظه همیشه تازه‌تر از فایل است
                if (rec.get("source"), rec.get("title"), rec.get("code")) == self._pend_sig:
                    if int(rec.get("count", 1)) < self._pend_count:
                        rec["count"] = self._pend_count
                    break
        return out

    def count(self) -> int:
        return len(self._read_lines())

    def clear(self) -> int:
        n = self.count()
        try:
            with self._lock:
                self._pend_sig = None
                self._pend_count = 0
                self._pend_flushed = 0
                self.path.write_text("", encoding="utf-8")
        except Exception:
            pass
        return n
