"""
barrier.py — اتصال راهبند و بازشدن خودکار بر اساس سیاست هر راهبند (v1.16.0)

برد مرکز کنترل BETTA B101F هیچ رابط سریال/شبکه‌ای ندارد؛ فقط کنتاکت خشک می‌فهمد:
  OPEN/GND  = فرمان بازشو      CLOSE/GND = فرمان بسته‌شو      STOP/GND = توقف (NC)
و وضعیت بوم از کنتاکت‌های رلهٔ فلاشر خوانده می‌شود:
  GREEN روشن = بوم کاملاً باز است      RED روشن = بسته یا در حال حرکت

این ماژول بین سرور و برد می‌نشیند:
  * انتقال (Transport): سریال به ماژول رله/آردوینو (پروتکل خطی ساده، پایین) یا
    شبیه‌ساز مجازی (SIM) برای تست و آموزش بدون سخت‌افزار.
  * حالت پله‌ای (step): برای بردهای تک‌شستی که یک کنتاکت START دارند و هر پالس یک مرحله
    (باز ← توقف ← بسته) جلو می‌رود؛ یک رلهٔ آردوینو روی D12 با فرمان STEP پالس می‌دهد و
    کنترلر بر اساس وضعیت فعلی تعداد پالس لازم (۱ یا ۲) را حساب می‌کند.
  * کنترلر هر راهبند یک ماشین وضعیت مستقل دارد (بسته/باز/در حال حرکت/خطا) و
    در ترد خودش کار می‌کند؛ تشخیص پلاک هرگز منتظر بوم نمی‌ماند.
  * روی تصمیمی که سیاست خودکار راهبند اجازه دهد: پالس OPEN → صبر تا GREEN → پس از تأخیر عبور، پالس CLOSE.
    پیش‌فرض فقط پلاک مجاز است؛ وضعیت غیرمجاز/ثبت‌نشده فقط با انتخاب صریح باز می‌شوند.
    اگر فتوسل بوم را برگرداند، شمارنده از نو می‌چرخد؛ اگر بوم به انتها نرسد، خطا و آلارم.

پروتکل سریال (ASCII، پایان خط \\n، پیش‌فرض 115200):
  PC → OPEN [ms] | CLOSE [ms] | STOP [ms]   →  پاسخ: OK
  PC → STATE                                  →  پاسخ: STATE <green 0/1> <red 0/1>
  PC → PING                                   →  پاسخ: PONG
  PC → INFO                                   →  پاسخ: INFO FW=2.0.0 CH=2 STEP_MODE=1 TEST=1

دو کانال روی یک آردوینو (v1.26.0): فریمور نسخهٔ ۲ هر آردوینو را به دو کانال A و B تقسیم
می‌کند (دو رله، دو بوم). هر راهبند در تنظیمات یک «کانال» می‌گیرد و فرمان‌هایش با پیشوند
فرستاده می‌شود:
  PC → A:OPEN 700 | B:STEP 700  →  پاسخ: A:OK / B:BUSY
  PC → A:STATE                  →  پاسخ: A:STATE <green> <red>
دو راهبندی که یک پورت COM مشترک دارند از یک اتصال فیزیکی استفاده می‌کنند (هاب پورت).
راهبندی که کانال خالی دارد مثل قبل تک‌کاناله است و می‌تواند آردوینو جداگانهٔ خودش را داشته باشد.
فریمور آمادهٔ آردوینو: barrier-arduino/barrier-arduino.ino — راهنمای سیم‌کشی:
راهنمای-اتصال-راهبند.md
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
from typing import Optional

BAUDS = (9600, 19200, 38400, 57600, 115200)
_MAX_BARRIERS = 8
_POLL_S = 0.5            # فاصلهٔ خواندن بازخورد فلاشر
_MIN_PULSE_GAP_S = 0.8   # حداقل فاصلهٔ بین دو پالس فرمان
_RECONNECT_S = 5.0


def _fmt_ts(ts) -> str:
    """زمان آخرین ارتباط موفق به وقت محلی؛ صفر/نامعتبر → رشتهٔ خالی."""
    try:
        if not ts or float(ts) <= 0:
            return ""
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
    except Exception:
        return ""


def normalize_port(port) -> str:
    """نام پورت را یک‌دست می‌کند: «com5 » → «COM5»، «sim» → «SIM»."""
    p = str(port or "").strip()
    if not p:
        return ""
    if p.upper() == "SIM":
        return "SIM"
    m = re.fullmatch(r"(?i)com\s*(\d+)", p)
    if m:
        return f"COM{m.group(1)}"
    return p


_CHANNELS = ("A", "B")


def normalize_channel(value) -> str:
    """کانال راهبند: «A» / «B» برای دو بوم روی یک آردوینو، رشتهٔ خالی = تک‌کاناله."""
    ch = str(value or "").strip().upper()
    if not ch:
        return ""
    if ch in ("1", "A"):
        return "A"
    if ch in ("2", "B"):
        return "B"
    raise ValueError("کانال راهبند باید A یا B باشد (برای آردوینو مشترک) یا خالی بماند")


# --------------------------------------------------------------------------- #
# پیکربندی                                                                    #
# --------------------------------------------------------------------------- #
def _parse_auto_open_statuses(value) -> list[int]:
    """Return the decision statuses which may open a barrier automatically.

    Old barrier configurations do not contain this field; their safe legacy
    behaviour is status 1 (allowed) only.  Invalid or empty policies are
    rejected instead of silently broadening access.
    """
    if value is None:
        return [1]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError("فهرست وضعیت‌های بازشدن خودکار خالی است")
        if raw.startswith("["):
            try:
                value = json.loads(raw)
            except Exception:
                raise ValueError("فهرست وضعیت‌های بازشدن خودکار خوانا نیست") from None
        else:
            value = [part.strip() for part in raw.split(",") if part.strip()]
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        raise ValueError("وضعیت‌های بازشدن خودکار باید یک فهرست باشند")
    statuses: set[int] = set()
    for item in value:
        if isinstance(item, bool):
            raise ValueError("وضعیت boolean برای بازشدن خودکار معتبر نیست")
        if isinstance(item, float) and item.is_integer():
            item = int(item)
        raw_status = str(item).strip()
        if raw_status not in ("0", "1", "2"):
            raise ValueError("فقط وضعیت‌های ۰ (غیرمجاز)، ۱ (مجاز) و ۲ (ثبت‌نشده) مجاز هستند")
        statuses.add(int(raw_status))
    if not statuses:
        raise ValueError("حداقل یک وضعیت برای بازشدن خودکار انتخاب کنید")
    return sorted(statuses)


def sanitize_barriers(raw) -> list[dict]:
    """فهرست راهبندها را از JSON تمیز و اعتبارسنجی می‌کند؛ خطا → ValueError فارسی."""
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except Exception:
            raise ValueError("فهرست راهبندها خوانا نیست (متن تنظیمات خراب است)") from None
    else:
        data = raw
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError("فهرست راهبندها باید یک فهرست باشد")
    if len(data) > _MAX_BARRIERS:
        raise ValueError(f"حداکثر {_MAX_BARRIERS} راهبند می‌توان تعریف کرد")
    out: list[dict] = []
    seen: set[str] = set()
    port_channels: dict[str, list[str]] = {}
    for i, b in enumerate(data):
        if not isinstance(b, dict):
            raise ValueError("مشخصات یکی از راهبندها معتبر نیست")
        bid = str(b.get("id") or f"b{i + 1}").strip()[:24]
        bid = re.sub(r"[^A-Za-z0-9_-]", "-", bid).strip("-") or f"b{i + 1}"
        if bid in seen:
            raise ValueError("شناسهٔ راهبندها تکراری است")
        seen.add(bid)
        name = str(b.get("name") or f"راهبند {i + 1}").strip()[:40]
        port = normalize_port(b.get("port") or "")[:32]
        if not port:
            raise ValueError(f"پورت «{name}» خالی است — COMx یا SIM بنویسید")
        channel = normalize_channel(b.get("channel", b.get("ch", "")))
        port_channels.setdefault(port, []).append(channel)
        try:
            baud = int(b.get("baud") or 115200)
        except (TypeError, ValueError):
            baud = 115200
        if baud not in BAUDS:
            baud = 115200
        cams: list[int] = []
        for c in b.get("cameras") or []:
            try:
                ci = int(c)
            except (TypeError, ValueError):
                continue
            if 0 < ci < 100000 and ci not in cams:
                cams.append(ci)
        fb_raw = b.get("feedback", True)
        feedback = str(fb_raw).lower() not in ("0", "false", "no", "off") if not isinstance(fb_raw, bool) else fb_raw
        # v1.21.0 — تأیید پروتکل/سیم‌کشی: تا وقتی این گزینه روشن نشده، فرمان واقعی ارسال نمی‌شود
        arm_raw = b.get("armed", False)
        armed = arm_raw if isinstance(arm_raw, bool) else str(arm_raw).lower() in ("1", "true", "yes", "on")
        # حالت پله‌ای (تک‌شستی): یک کنتاکت مشترک START؛ هر پالس یک مرحله جلو می‌رود
        # (باز ← توقف ← بسته ← توقف …). فریمور آردوینو باید STEP_MODE=true و رله روی D12 باشد.
        step_raw = b.get("step", b.get("step_mode", False))
        step = step_raw if isinstance(step_raw, bool) else str(step_raw).lower() in ("1", "true", "yes", "on")
        # جهت بازشدن خودکار: فقط ورود / فقط خروج / هر دو (پیش‌فرض: هر دو = رفتار قبلی)
        dir_raw = str(b.get("open_direction") or "both").strip().lower()
        open_direction = dir_raw if dir_raw in ("entry", "exit") else "both"
        # Which decision statuses may trigger this barrier automatically.  The
        # default is deliberately fail-closed for configurations written before
        # this option existed.
        status_raw = b.get("auto_open_statuses", [1])
        try:
            auto_open_statuses = _parse_auto_open_statuses(status_raw)
        except ValueError:
            # A damaged setting must never broaden access.  Falling back to the
            # same safe policy as an old configuration keeps the barrier usable.
            auto_open_statuses = [1]
        out.append({"id": bid, "name": name, "port": port, "channel": channel, "baud": baud,
                    "cameras": cams, "feedback": bool(feedback), "armed": bool(armed),
                    "step": bool(step), "open_direction": open_direction,
                    "auto_open_statuses": auto_open_statuses})
    # v1.26.0 — یک پورت COM می‌تواند دو راهبند داشته باشد، ولی فقط با کانال‌های A و B
    # (هاب پورت مشترک). ترکیب «بدون کانال + کانال» یا دو کانال یکسان، پورت را قفل می‌کند.
    for port, chans in port_channels.items():
        if len(chans) < 2:
            continue
        if port.upper() == "SIM" and "" in chans:
            continue
        if "" in chans:
            raise ValueError(
                f"پورت {port} برای دو راهبند استفاده شده — یا برای هر راهبند یک آردوینو/پورت جدا بگذارید، "
                "یا برای آردوینوی مشترک در هر دو ردیف کانال A و B را انتخاب کنید")
        if len(set(chans)) != len(chans):
            raise ValueError(f"دو راهبند روی پورت {port} کانال یکسان دارند — یکی را A و دیگری را B کنید")
    return out


def _int_setting(st: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(float(str(st.get(key, default)).strip()))))
    except Exception:
        return default


# --------------------------------------------------------------------------- #
# انتقال‌ها (فقط از داخل ترد کنترلر صدا زده می‌شوند)                          #
# --------------------------------------------------------------------------- #
def _strip_channel(rep, channel: str) -> str:
    """پیشوند کانال را از پاسخ برمی‌دارد: «A:OK» → «OK» (برای فریمور تک‌کاناله هم کار می‌کند)."""
    text = str(rep or "").strip()
    if channel and text[:len(channel) + 1].upper() == f"{channel}:".upper():
        return text[len(channel) + 1:].strip()
    return text


class _SerialTransport:
    """رابط سریال به ماژول رله/آردوینو — پروتکل خطی بالا.

    v1.26.0: اگر `channel` داده شود، فرمان‌ها با پیشوند کانال (A:/B:) فرستاده می‌شوند و
    پاسخ هم با همان پیشوند برمی‌گردد؛ این کلاس خودش یک پورت فیزیکی را باز می‌کند، پس
    برای اشتراک پورت از `_SerialBus` استفاده می‌شود.
    """

    SETTLE_S = 2.0   # آردوینو با باز شدن پورت ری‌ست می‌شود؛ باید بوت شود

    def __init__(self, port: str, baud: int):
        self.port = normalize_port(port)
        self.baud = baud
        self._ser = None
        self.last_error = ""
        self.last_ok = 0.0
        self.channels_supported = 1      # از فرمان INFO خوانده می‌شود (۱ = تک‌کاناله)
        self.firmware = ""

    @property
    def connected(self) -> bool:
        return self._ser is not None

    def connect(self) -> bool:
        if self._ser is not None:
            return True
        self.last_error = ""
        try:
            import serial  # pyserial
        except Exception:
            self.last_error = "کتابخانهٔ pyserial نصب نیست — run.bat را دوباره اجرا کنید تا نصب شود"
            return False
        try:
            self._ser = serial.Serial(self.port, self.baud, timeout=0.4, write_timeout=1.0,
                                      rtscts=False, dsrdtr=False)
        except Exception as exc:
            self._ser = None
            low = str(exc).lower()
            if any(w in low for w in ("access", "denied", "permission", "busy", "in use")):
                self.last_error = (f"پورت {self.port} در اختیار برنامهٔ دیگری است — "
                                   "برنامه‌ای را که پورت را باز کرده ببندید")
            elif any(w in low for w in ("not exist", "cannot find", "file not found", "filenotfound",
                                        "no such", "could not open port")):
                self.last_error = (f"پورت {self.port} پیدا نشد — کابل USB و شمارهٔ COM را "
                                   "در Device Manager بررسی کنید")
            else:
                self.last_error = f"اتصال به پورت {self.port} برقرار نشد — {exc}"
            return False
        # صبر تا بوت آردوینو بعد از ری‌ست، سپس دست‌دادن PING/PONG
        time.sleep(self.SETTLE_S)
        try:
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()
        except Exception:
            pass
        if not self._handshake():
            self.last_error = (f"رابط روی {self.port} پاسخ نمی‌دهد — فریمور "
                               "barrier-arduino.ino روی آردوینو نصب نیست یا سرعت ارتباط ۱۱۵۲۰۰ نیست")
            self._drop()
            return False
        info = self.info()
        self.firmware = str(info.get("fw") or "")
        self.channels_supported = max(1, int(info.get("ch") or 1))
        self.last_error = ""
        return True

    def _handshake(self) -> bool:
        for _ in range(4):
            if self._ser is None:
                return False
            rep = self._cmd("PING", timeout=0.6, tries=1)
            if rep and rep.upper().startswith("PONG"):
                return True
            time.sleep(0.3)
        return False

    def _cmd(self, line: str, timeout: float = 1.2, tries: int = 2, channel: str = "") -> Optional[str]:
        for attempt in range(max(1, tries)):
            if self._ser is None:
                return None    # v1.21.0: اتصال فقط از حلقهٔ اصلی/دکمهٔ اتصال — نه پنهانی وسط فرمان
            try:
                wire = f"{channel}:{line}" if channel else line
                self._ser.write((wire + "\n").encode("ascii", "ignore"))
                self._ser.flush()
                buf = b""
                end = time.time() + timeout
                while time.time() < end:
                    chunk = self._ser.read(64)
                    if chunk:
                        buf += chunk
                        if b"\n" in buf:
                            break
                    elif buf:
                        break
                text = buf.decode("ascii", "ignore").strip()
                if text:
                    self.last_ok = time.time()
                    return text.splitlines()[-1]
            except Exception as exc:
                self.last_error = f"خطای ارتباط سریال روی {self.port} — {exc}"
                self._drop()
                return None
            if attempt + 1 < tries:
                time.sleep(0.15)
        return None

    def _drop(self) -> None:
        try:
            if self._ser is not None:
                self._ser.close()
        except Exception:
            pass
        self._ser = None

    def disconnect(self) -> None:
        self._drop()

    def pulse(self, action: str, pulse_ms: int, channel: str = "") -> bool:
        rep = self._cmd(f"{action} {int(pulse_ms)}", channel=channel)
        # فریمور در حالت پله‌ای هنگام مشغول‌بودن توالی قبلی BUSY می‌دهد (پالس شروع نشده است)؛
        # تا پایان توالی قبلی صبر و دوباره تلاش کن تا پالس دومِ توقف+معکوس گم نشود.
        waited = 0.0
        limit = (2.0 * int(pulse_ms) / 1000.0) + 1.5
        while rep and _strip_channel(rep, channel).startswith("BUSY") and waited < limit:
            time.sleep(0.35)
            waited += 0.35
            rep = self._cmd(f"{action} {int(pulse_ms)}", tries=1, channel=channel)
        if rep and _strip_channel(rep, channel).startswith("BUSY"):
            self.last_error = "رابط راهبند مشغول است (BUSY) — فرمان ارسال نشد؛ دوباره تلاش کنید"
            return False
        return bool(rep and _strip_channel(rep, channel).startswith("OK"))

    def feedback(self, channel: str = "") -> Optional[tuple[bool, bool]]:
        rep = self._cmd("STATE", timeout=0.8, tries=1, channel=channel)
        if not rep:
            return None
        parts = _strip_channel(rep, channel).replace(",", " ").split()
        # پاسخ مورد انتظار: STATE <green> <red>
        try:
            gi = parts.index("STATE")
            g, r = int(parts[gi + 1]), int(parts[gi + 2])
            return bool(g), bool(r)
        except Exception:
            return None

    def ping(self) -> bool:
        """تست ارتباط بدون فرمان: فقط PING/PONG (بوم حرکت نمی‌کند)."""
        rep = self._cmd("PING", timeout=1.0, tries=1)
        return bool(rep and rep.upper().startswith("PONG"))

    def info(self) -> dict:
        """مشخصات فریمور: نسخه، تعداد کانال‌ها، حالت پله‌ای (فرمان INFO)."""
        out = {"fw": "", "ch": 1, "step": False}
        rep = self._cmd("INFO", timeout=0.8, tries=1)
        if not rep:
            return out
        for token in str(rep).split():
            if "=" not in token:
                continue
            key, value = token.split("=", 1)
            key = key.upper()
            if key == "FW":
                out["fw"] = value
            elif key == "CH":
                try:
                    out["ch"] = max(1, int(value))
                except (TypeError, ValueError):
                    pass
            elif key == "STEP_MODE":
                out["step"] = str(value).strip() == "1"
        return out

    def close(self) -> None:
        self._drop()


class _SimTransport:
    """بوم مجازی برای تست و آموزش — حرکت با سرعت واقعی برد (~۱۰ ثانیه) و در حالت تست سریع‌تر."""

    TRAVEL_S = 3.0

    def __init__(self):
        self.last_error = ""
        self.last_ok = time.time()
        self._connected = True
        self._pos = 0.0       # 0 = بسته، 1 = کاملاً باز
        self._target = 0.0
        self._ts = time.time()
        self._last_dir = 1    # آخرین جهت حرکت (+۱ بازشونده، ‎-۱ بسته‌شونده) — برای شبیه‌سازی STEP

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self) -> bool:
        self._connected = True
        self.last_ok = time.time()
        return True

    def _advance(self) -> None:
        now = time.time()
        dt = now - self._ts
        self._ts = now
        if dt <= 0:
            return
        step = dt / self.TRAVEL_S
        if self._pos < self._target:
            self._pos = min(self._target, self._pos + step)
            self._last_dir = 1
        elif self._pos > self._target:
            self._pos = max(self._target, self._pos - step)
            self._last_dir = -1

    def pulse(self, action: str, pulse_ms: int) -> bool:
        if not self._connected:
            return False
        self._advance()
        if action == "OPEN":
            self._target = 1.0
            self._last_dir = 1
        elif action == "CLOSE":
            self._target = 0.0
            self._last_dir = -1
        elif action == "STOP":
            self._target = self._pos
        elif action == "STEP":
            # ورودی تک‌شستی برد واقعی: در حرکت → توقف؛ ساکن در انتها → حرکت به سمت مقابل؛
            # ساکن در میانه (بعد از توقف) → معکوسِ آخرین جهت حرکت.
            if self._pos != self._target:
                self._target = self._pos
            elif self._pos >= 0.999:
                self._target = 0.0
                self._last_dir = -1
            elif self._pos <= 0.001:
                self._target = 1.0
                self._last_dir = 1
            elif self._last_dir > 0:
                self._target = 0.0
                self._last_dir = -1
            else:
                self._target = 1.0
                self._last_dir = 1
        self.last_ok = time.time()
        return True

    def feedback(self) -> Optional[tuple[bool, bool]]:
        if not self._connected:
            return None
        self._advance()
        self.last_ok = time.time()
        green = self._pos >= 0.999
        return green, not green

    def ping(self) -> bool:
        if not self._connected:
            return False
        self.last_ok = time.time()
        return True

    def disconnect(self) -> None:
        self._connected = False

    def close(self) -> None:
        self._connected = False


class _SerialBus:
    """v1.26.0 — یک پورت COM مشترک بین یک یا دو کانال (دو راهبند روی یک آردوینو).

    پورت فیزیکی فقط یک‌بار باز می‌شود (هر باز شدن = ری‌ست آردوینو و ۲ ثانیه صبر) و
    همهٔ فرمان‌ها با یک قفل سریالی می‌شوند؛ فرمان هر کانال با پیشوند A:/B: می‌رود.
    """

    def __init__(self, port: str, baud: int):
        self.port = normalize_port(port)
        self.baud = int(baud or 115200)
        self._lock = threading.RLock()
        self._t = _SerialTransport(self.port, self.baud)
        self._channels: set[str] = set()

    # -- نمای وضعیت (همان چیزی که کنترلر از transport انتظار دارد) --
    @property
    def connected(self) -> bool:
        return self._t.connected

    @property
    def last_error(self) -> str:
        return self._t.last_error

    @last_error.setter
    def last_error(self, value: str) -> None:
        self._t.last_error = str(value or "")

    @property
    def last_ok(self) -> float:
        return self._t.last_ok

    @property
    def channels_supported(self) -> int:
        return self._t.channels_supported

    # -- چرخهٔ اتصال --
    def attach(self, channel: str) -> bool:
        with self._lock:
            if not self._t.connected:
                if not self._t.connect():
                    return False
            if channel and self._t.channels_supported < 2:
                self._t.last_error = (
                    "فریمور آردوینو تک‌کاناله است — یا فریمور barrier-arduino.ino نسخهٔ ۲ "
                    "(دوکاناله) را Upload کنید، یا این راهبند را «بدون کانال» بگذارید تا "
                    "روی آردوینو/پورت اختصاصی خودش کار کند")
                return False
            self._channels.add(channel)
            return True

    def detach(self, channel: str) -> None:
        with self._lock:
            self._channels.discard(channel)
            if not self._channels:
                self._t.disconnect()

    # -- فرمان‌ها --
    def pulse(self, channel: str, action: str, pulse_ms: int) -> bool:
        # قفل تا پایان توالی پالس نگه داشته می‌شود (شامل تلاش‌های BUSY) تا فرمان دو کانال
        # روی سیم قاطی نشود؛ در بدترین حالت (BUSY) پرس‌وجوی وضعیت کانال دیگر ~۲ ثانیه
        # عقب می‌افتد که برای ماشین‌حالت بوم بی‌خطر است.
        with self._lock:
            return bool(self._t.pulse(action, pulse_ms, channel=channel))

    def feedback(self, channel: str):
        with self._lock:
            return self._t.feedback(channel=channel)

    def ping(self) -> bool:
        with self._lock:
            return bool(self._t.ping())

    def info(self) -> dict:
        with self._lock:
            return self._t.info()

    def close(self) -> None:
        with self._lock:
            self._channels.clear()
            self._t.close()


_BUSES: dict[tuple[str, int], _SerialBus] = {}
_BUSES_LOCK = threading.Lock()


def _bus_for(port, baud: int) -> _SerialBus:
    key = (normalize_port(port), int(baud or 115200))
    with _BUSES_LOCK:
        bus = _BUSES.get(key)
        if bus is None:
            bus = _SerialBus(key[0], key[1])
            _BUSES[key] = bus
        return bus


class _ChannelLink:
    """نمای یک کانال (A/B) از یک پورت مشترک؛ هم‌رفتار با بقیهٔ transportها."""

    def __init__(self, bus: _SerialBus, channel: str):
        self._bus = bus
        self.channel = normalize_channel(channel)
        self._local_error = ""
        self._attached = False

    @property
    def connected(self) -> bool:
        # پورت باز بودن کافی نیست: این کانال باید واقعاً به هاب وصل شده باشد
        # (مثلاً فریمور تک‌کاناله اجازهٔ کانال B نمی‌دهد)
        return self._bus.connected and bool(self.channel) and self._attached

    @property
    def last_error(self) -> str:
        return self._local_error or self._bus.last_error

    @last_error.setter
    def last_error(self, value: str) -> None:
        self._local_error = str(value or "")

    @property
    def last_ok(self) -> float:
        return self._bus.last_ok

    @property
    def channels_supported(self) -> int:
        return self._bus.channels_supported

    def connect(self) -> bool:
        self._local_error = ""
        ok = bool(self._bus.attach(self.channel))
        self._attached = ok
        return ok

    def disconnect(self) -> None:
        self._attached = False
        self._bus.detach(self.channel)

    def pulse(self, action: str, pulse_ms: int) -> bool:
        return self._bus.pulse(self.channel, action, pulse_ms)

    def feedback(self):
        return self._bus.feedback(self.channel)

    def ping(self) -> bool:
        return self._bus.ping()

    def info(self) -> dict:
        return self._bus.info()

    def close(self) -> None:
        self._attached = False
        self._bus.detach(self.channel)


def _make_transport(cfg: dict):
    if str(cfg.get("port", "")).strip().upper() == "SIM":
        return _SimTransport()
    port = cfg.get("port")
    baud = int(cfg.get("baud") or 115200)
    channel = normalize_channel(cfg.get("channel", ""))
    if channel:
        return _ChannelLink(_bus_for(port, baud), channel)
    return _SerialTransport(port, baud)


# --------------------------------------------------------------------------- #
# کنترلر یک راهبند                                                            #
# --------------------------------------------------------------------------- #
class BarrierController:
    """ماشین وضعیت یک بوم: unknown/closed/opening/open/closing/fault."""

    def __init__(self, cfg: dict, common: dict, errlog):
        self.id = cfg["id"]
        self.name = cfg["name"]
        self.cfg = cfg
        self.cameras = list(cfg.get("cameras") or [])
        self.feedback_enabled = bool(cfg.get("feedback", True))
        self.step_mode = bool(cfg.get("step", False))   # تک‌شستی پله‌ای: یک رله، هر پالس یک مرحله
        self.channel = normalize_channel(cfg.get("channel", ""))   # v1.26.0 — کانال A/B روی آردوینوی مشترک
        _od = str(cfg.get("open_direction") or "both").strip().lower()
        self.open_direction = _od if _od in ("entry", "exit") else "both"   # جهت بازشدن خودکار
        try:
            self.auto_open_statuses = tuple(_parse_auto_open_statuses(cfg.get("auto_open_statuses", [1])))
        except ValueError:
            # Directly constructed controllers must also fail safe.  Normal
            # settings are normalized to [1] by sanitize_barriers above.
            self.auto_open_statuses = (1,)
        self._step_initial_sync = True   # اولین همگام‌سازی وضعیت (قرمزِ تنها = بسته) فقط در شروع کار
        self.pulse_ms = int(common.get("pulse_ms", 700))
        self.close_delay_s = float(common.get("close_delay_s", 10))
        self.travel_timeout_s = float(common.get("travel_timeout_s", 25))
        self.errlog = errlog
        self._transport = _make_transport(cfg)
        self._is_sim = isinstance(self._transport, _SimTransport)
        # زمان اسمی حرکت بوم: از شبیه‌ساز (3s) یا پیش‌فرض واقعی برد (~10s)؛
        # با هر بازشدنِ موفق از روی فیدبک سبز، به مقدار واقعیِ مشاهده‌شده به‌روز می‌شود.
        self._nominal_travel = float(getattr(self._transport, "TRAVEL_S", 0) or 10.0)
        self._motion_started = 0.0
        self._pending = None                  # فرمانِ منتظرِ فاصلهٔ مجاز پالس
        self._q: queue.Queue = queue.Queue()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._state = "unknown"
        self.armed = bool(cfg.get("armed", False))   # v1.21.0 — تأیید پروتکل/سیم‌کشی برای فرمان واقعی
        self._manual_hold = False                    # قطع دستی: اتصال مجدد خودکار انجام نشود
        self._last_ok = 0.0
        self._ever_connected = False
        self._last_cmd: dict = {}
        self._status = {"state": "unknown", "connected": False, "fault": "", "error": ""}
        self._fault = ""
        self._deadline = 0.0
        self._close_at = 0.0
        self._last_pulse_ts = 0.0
        self._reopen_loops = 0
        self._both_off_since = 0.0
        self._comm_fails = 0
        self._comm_warned = False
        self._last_change_ts = time.time()
        self._status = self._status_snapshot()

    # -- API عمومی (از هر تردی قابل صدا زدن؛ فقط صف پر می‌کند) --
    def request_open(self, source: str = "") -> None:
        self._q.put(("OPEN", source))

    def request_close(self, source: str = "") -> None:
        self._q.put(("CLOSE", source))

    def request_stop(self, source: str = "") -> None:
        self._q.put(("STOP", source))

    def can_control(self) -> bool:
        """کنترل واقعی فقط وقتی پروتکل/سیم‌کشی تأیید شده باشد؛ شبیه‌ساز همیشه مجاز است."""
        return bool(self._is_sim or self.armed)

    def request_connect(self, wait: bool = False, timeout: float = 8.0):
        ev = threading.Event() if wait else None
        self._q.put(("CONNECT", ev))
        if ev is not None:
            ev.wait(timeout)
        return self.status() if wait else None

    def request_disconnect(self, wait: bool = False, timeout: float = 3.0):
        ev = threading.Event() if wait else None
        self._q.put(("DISCONNECT", ev))
        if ev is not None:
            ev.wait(timeout)
        return self.status() if wait else None

    def request_test(self, timeout: float = 7.0) -> dict:
        box: dict = {"_ev": threading.Event()}
        self._q.put(("TEST", box))
        box["_ev"].wait(timeout)
        out = {k: v for k, v in box.items() if k != "_ev"}
        if "ok" not in out:
            return {"ok": False, "ping": False,
                    "error": "پاسخ تست نرسید — ترد راهبند در دسترس نیست"}
        return out

    def status(self) -> dict:
        with self._lock:
            s = dict(self._status)
        s.update({"id": self.id, "name": self.name, "cameras": list(self.cameras),
                  "feedback": self.feedback_enabled, "port": self.cfg.get("port"),
                  "channel": self.channel,
                  "armed": bool(self.armed), "step": bool(self.step_mode),
                  "open_direction": self.open_direction,
                  "auto_open_statuses": list(self.auto_open_statuses),
                  "manual_hold": bool(self._manual_hold)})
        return s

    def signature(self) -> tuple:
        return (self.cfg.get("port"), self.cfg.get("channel", ""), self.cfg.get("baud"), tuple(self.cameras),
                self.feedback_enabled, self.pulse_ms, self.close_delay_s,
                self.travel_timeout_s, self.name, self.step_mode)   # جهت و سیاست وضعیت‌ها زنده به‌روز می‌شوند (بدون ری‌استارت اتصال)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._loop, name=f"barrier-{self.id}", daemon=True)
        self._thread.start()
        self.errlog.add("راهبند", f"راهبند «{self.name}» فعال شد",
                        f"پورت {self._port_label()}", code="barrier", severity="info")

    def shutdown(self) -> None:
        self._stop_ev.set()
        if self._thread:
            self._thread.join(timeout=3)
        try:
            self._transport.close()
        except Exception:
            pass

    # -- داخلی --
    def _port_label(self) -> str:
        """برچسب اتصال برای پیام‌ها: «COM5» یا «COM5 · کانال A»."""
        port = str(self.cfg.get("port") or "")
        return f"{port} · کانال {self.channel}" if self.channel else port

    def _transport_error(self) -> str:
        return str(getattr(self._transport, "last_error", "") or "")

    def _status_snapshot(self) -> dict:
        last_ok = max(float(self._last_ok or 0.0),
                      float(getattr(self._transport, "last_ok", 0.0) or 0.0))
        return {"state": self._state,
                "connected": bool(getattr(self._transport, "connected", False)),
                "fault": self._fault, "error": self._transport_error(),
                "armed": bool(self.armed), "sim": bool(self._is_sim),
                "last_ok": _fmt_ts(last_ok), "last_ok_ts": round(last_ok, 3),
                "manual_hold": bool(self._manual_hold),
                "last_cmd": dict(self._last_cmd)}

    def _set_state(self, state: str, fault: str = "") -> None:
        if state != self._state or fault != self._fault:
            self._state = state
            self._fault = fault
            self._last_change_ts = time.time()
        snap = self._status_snapshot()
        with self._lock:
            self._status = snap

    def _sync_status_conn(self) -> None:
        snap = self._status_snapshot()
        with self._lock:
            self._status = snap

    def _fail(self, title: str, detail: str = "", code: str = "barrier") -> None:
        self._set_state("fault", title)
        self._close_at = 0.0
        self.errlog.add("راهبند", title, detail or f"راهبند «{self.name}»", code=code)

    def _gap_blocked(self, now: float) -> bool:
        return now - self._last_pulse_ts < _MIN_PULSE_GAP_S

    def _expected_travel(self) -> float:
        """مدت مورد انتظار حرکت (با حاشیه) — سقفش مهلت حرکتِ تنظیم‌شده است."""
        return max(2.0, min(float(self.travel_timeout_s), self._nominal_travel * 1.3 + 1.0))

    def _do_pulse(self, action: str, now: float, force: bool = False) -> bool:
        if not self.can_control():
            return False
        if not force and self._gap_blocked(now):
            return False
        ok = False
        try:
            ok = bool(self._transport.pulse(action, self.pulse_ms))
        except Exception:
            ok = False
        if ok:
            self._last_pulse_ts = now
            self._comm_fails = 0
            self._comm_warned = False
            self._last_ok = now
        return ok

    def _arm_close(self, now: float) -> None:
        self._close_at = now + self.close_delay_s if self.close_delay_s > 0 else 0.0

    def _source_fa(self, source: str) -> str:
        s = str(source or "")
        if s.startswith("plate:"):
            return f"پلاک مجاز {s.split(':', 1)[1]}"
        if s == "decision":
            return "بازشدن خودکار"
        if s.startswith("decision:"):
            parts = s.split(":", 2)
            label = {"0": "غیرمجاز", "1": "مجاز", "2": "ثبت‌نشده"}.get(parts[1], "نامشخص")
            detail = f"بازشدن خودکار برای وضعیت {label}"
            if len(parts) == 3 and parts[2]:
                detail += f" — پلاک {parts[2]}"
            return detail
        if s == "manual":
            return "فرمان دستی اپراتور"
        if s == "auto-close":
            return "بستن خودکار پس از عبور"
        return s or "فرمان خودکار"

    # ── حالت پله‌ای (تک‌شستی): یک کنتاکت START مشترک؛ هر پالس STEP یک مرحله جلو می‌رود ──
    # نرم‌افزار بر اساس وضعیت فعلی تصمیم می‌گیرد چند پالس لازم است:
    #   بسته → OPEN: یک پالس | باز → CLOSE: یک پالس | در حال حرکت → STOP: یک پالس
    #   در حال بسته‌شدن → OPEN یا در حال بازشدن → CLOSE: دو پالس (اول توقف، بعد حرکت معکوس)
    #   ساکن (باز/بسته) → STOP: هیچ پالس (پالس اضافه در حالت پله‌ای حرکت را شروع می‌کند!)
    #   وضعیت نامشخص/خطا → هیچ پالس (فرمان نسبی بدون دانستن وضعیت خطرناک است؛ اول همگام‌سازی)
    def _step_wait_release(self) -> None:
        """صبر تا توالی خودکار قبلی در فریمور کاملاً تمام شده باشد.

        فریمور برای هر STEP به مدت 2×pulse + 300ms بین دو تلاش مشغول است و وسط آن
        پاسخ BUSY می‌دهد؛ پس فاصلهٔ بین دو پالس باید کل این مدت + حاشیه باشد،
        وگرنه پالس دومِ توالیِ توقف+معکوس با BUSY رد می‌شد."""
        busy_s = (2.0 * self.pulse_ms / 1000.0) + 0.3
        wait = (self._last_pulse_ts + busy_s + 0.4) - time.time()
        if wait > 0:
            time.sleep(wait)

    def _step_pulse_once(self) -> bool:
        self._step_wait_release()
        ok = self._do_pulse("STEP", time.time(), force=True)
        if ok:
            self._step_initial_sync = False
        return ok

    def _step_sequence(self, count: int, final_state: str, action: str, source: str,
                       now: float, detail: str = "") -> bool:
        """یک یا دو پالس STEP پشت‌سرهم و ثبت وضعیت نهایی. بین دو پالس کنتاکت آزاد می‌شود."""
        for i in range(count):
            if not self._step_pulse_once():
                err = self._transport_error() or "ارتباط با ماژول راهبند قطع است"
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                                  "ok": False, "error": err}
                if count > 1 and i > 0:
                    self._set_state("unknown")   # پالس اول (توقف) رفت ولی دومی نرسید: وضعیت نامشخص
                else:
                    self._sync_status_conn()
                self.errlog.add(
                    "راهبند", f"فرمان پله‌ای «{self.name}» ارسال نشد",
                    f"{err} — در حالت پله‌ای فریمور آردوینو باید STEP_MODE=true و رله روی D12 باشد",
                    code="barrier")
                return False
            if i == 0 and count > 1:
                self._set_state("unknown")       # بین توقف و حرکت معکوس، وضعیت موقتاً نامشخص است
        self._last_cmd = {"action": action, "source": source, "ts": round(now, 3), "ok": True}
        self._set_state(final_state)
        self._motion_started = time.time()
        self._deadline = self._motion_started + (self.travel_timeout_s if self.feedback_enabled
                                                 and final_state == "opening"
                                                 else self._expected_travel())
        self._close_at = 0.0
        self._reopen_loops = 0 if final_state == "closing" else self._reopen_loops
        self.errlog.add("راهبند", f"فرمان پله‌ای «{self.name}» ارسال شد",
                        detail or self._source_fa(source), code="barrier", severity="info")
        return True

    def _step_blocked(self, action: str, source: str, now: float) -> None:
        """در حالت پله‌ای با وضعیت نامشخص/خطا پالس کورکورانه نمی‌فرستیم."""
        self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                          "ok": False, "blocked": True}
        self._sync_status_conn()
        self.errlog.add(
            "راهبند", f"فرمان {action} «{self.name}» در حالت پله‌ای ارسال نشد",
            "وضعیت بوم نامشخص است و پالس پله‌ای بدون دانستن وضعیت ممکن است برعکس عمل کند؛ "
            "با ریموت یک‌بار بوم را کاملاً باز کنید تا با فیدبک سبز همگام شود",
            code="barrier", severity="warn")

    def _handle_cmd_step(self, action: str, source: str, now: float) -> None:
        st = self._state
        if action == "STOP":
            if st in ("opening", "closing"):
                if self._step_pulse_once():
                    self._last_cmd = {"action": action, "source": source,
                                      "ts": round(now, 3), "ok": True}
                    self._set_state("unknown")
                    self._close_at = 0.0
                    self._deadline = 0.0
                    self.errlog.add("راهبند", f"توقف پله‌ای «{self.name}»",
                                    self._source_fa(source), code="barrier", severity="info")
                else:
                    self._last_cmd = {"action": action, "source": source,
                                      "ts": round(now, 3), "ok": False}
                    self._sync_status_conn()
                    self.errlog.add("راهبند", f"فرمان توقف «{self.name}» ارسال نشد",
                                    self._transport_error() or "ارتباط با ماژول راهبند قطع است",
                                    code="barrier")
            else:
                # بوم ساکن است؛ در حالت پله‌ای پالس توقف، حرکت را شروع می‌کند — پس هیچ پالسی نمی‌فرستیم
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                                  "ok": True, "noop": True}
                self._sync_status_conn()
            return
        if action not in ("OPEN", "CLOSE"):
            return
        if st in ("unknown", "fault"):
            if st == "unknown" and self._step_initial_sync and not self.feedback_enabled:
                st = "closed"   # بدون فیدبک، فرض شروع کار: بوم بسته است (اولین پالس OPEN آن را حرکت می‌دهد)
            else:
                self._step_blocked(action, source, now)
                return
        if action == "OPEN":
            if st == "open":
                self._arm_close(now)   # خودروی بعدی: تایمر بستن از نو (بدون پالس اضافه!)
                return
            if st == "opening":
                return
            if self._gap_blocked(now):
                self._pending = (action, source)
                return
            if st == "closed":
                self._step_sequence(1, "opening", action, source, now)
            elif st == "closing":
                self._step_sequence(2, "opening", action, source, now,
                                    detail=f"توقف و بازشدن دوباره — {self._source_fa(source)}")
        else:  # CLOSE
            if st in ("closed", "closing"):
                return
            if self._gap_blocked(now):
                self._pending = (action, source)
                return
            if st == "open":
                self._step_sequence(1, "closing", action, source, now)
            elif st == "opening":
                self._step_sequence(2, "closing", action, source, now,
                                    detail=f"توقف و بسته‌شدن — {self._source_fa(source)}")

    def _handle_cmd(self, action: str, source: str, now: float) -> None:
        st = self._state
        title = {"OPEN": "بازشدن", "CLOSE": "بستن", "STOP": "توقف"}.get(action, action)
        if not self.can_control():
            # v1.21.0 — ایمنی: تا تأیید پروتکل و سیم‌کشی، هیچ فرمان واقعی ارسال نمی‌شود
            self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                              "ok": False, "blocked": True}
            self._sync_status_conn()
            self.errlog.add("راهبند", f"فرمان {title} «{self.name}» ارسال نشد",
                            "کنترل واقعی فعال نیست — در تنظیمات راهبند گزینهٔ «تأیید پروتکل و سیم‌کشی» را روشن و ذخیره کنید",
                            code="barrier", severity="warn")
            return
        if self.step_mode:
            self._handle_cmd_step(action, source, now)
            return
        if action == "OPEN":
            if st == "open":
                self._arm_close(now)          # خودروی بعدی: تایمر بستن از نو
                return
            if st == "opening":
                return                        # همین حالا در حال بازشدن است — فرمان تکراری ارسال نمی‌شود
            if self._gap_blocked(now):
                self._pending = ("OPEN", source)   # پشت فاصلهٔ پالس صف می‌شود، گم نمی‌شود
                return
            if self._do_pulse("OPEN", now):
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3), "ok": True}
                self._set_state("opening")
                self._motion_started = now
                self._deadline = now + (self.travel_timeout_s if self.feedback_enabled
                                        else self._expected_travel())
                self._close_at = 0.0
                if st == "fault":
                    self._reopen_loops = 0
                self.errlog.add("راهبند", f"فرمان بازشدن «{self.name}» ارسال شد",
                                self._source_fa(source), code="barrier", severity="info")
            elif not self._is_sim:
                err = self._transport_error() or "ارتباط با ماژول راهبند قطع است"
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                                  "ok": False, "error": err}
                self._sync_status_conn()
                self.errlog.add("راهبند", f"فرمان بازشدن «{self.name}» ارسال نشد",
                                err, code="barrier")
        elif action == "CLOSE":
            if st in ("closed", "closing"):
                return                        # جلوگیری از فرمان تکراری بستن
            if self._gap_blocked(now):
                self._pending = ("CLOSE", source)
                return
            if self._do_pulse("CLOSE", now):
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3), "ok": True}
                self._set_state("closing")
                self._motion_started = now
                self._deadline = now + self._expected_travel()
                self._close_at = 0.0
                self.errlog.add("راهبند", f"فرمان بستن «{self.name}» ارسال شد",
                                self._source_fa(source), code="barrier", severity="info")
            elif not self._is_sim:
                err = self._transport_error() or "ارتباط با ماژول راهبند قطع است"
                self._last_cmd = {"action": action, "source": source, "ts": round(now, 3),
                                  "ok": False, "error": err}
                self._sync_status_conn()
                self.errlog.add("راهبند", f"فرمان بستن «{self.name}» ارسال نشد",
                                err, code="barrier")
        elif action == "STOP":
            ok = self._do_pulse("STOP", now, force=True)   # توقف اضطراری منتظر فاصلهٔ پالس نمی‌ماند
            self._last_cmd = {"action": action, "source": source, "ts": round(now, 3), "ok": bool(ok)}
            if ok or self._is_sim:
                self._set_state("unknown")
                self._close_at = 0.0
                self._deadline = 0.0
                self.errlog.add("راهبند", f"توقف دستی «{self.name}»", self._source_fa(source),
                                code="barrier", severity="info")
            else:
                self._sync_status_conn()
                self.errlog.add("راهبند", f"فرمان توقف «{self.name}» ارسال نشد",
                                self._transport_error() or "ارتباط با ماژول راهبند قطع است",
                                code="barrier")

    def _on_feedback(self, green: bool, red: bool, now: float) -> None:
        self._both_off_since = 0.0
        st = self._state
        if green:
            if st == "open":
                return
            was_opening = st == "opening"
            was_closing_reopen = st == "closing"
            if was_opening and self._motion_started:
                dur = now - self._motion_started
                if 0.5 < dur < max(2.0, float(self.travel_timeout_s)):
                    self._nominal_travel = dur     # یادگیری زمان واقعی حرکت این بوم
            self._set_state("open")
            self._deadline = 0.0
            if was_closing_reopen:
                self._reopen_loops += 1
                if self._reopen_loops > 6:
                    self._fail("بوم «%s» مکرراً باز می‌شود" % self.name,
                               "فتوسل یا مانع حرکت بوم را برمی‌گرداند؛ مسیر بوم را بررسی کنید",
                               code="barrier_motion")
                    return
            if was_opening or was_closing_reopen:
                self._arm_close(now)
            return
        # سبز خاموش: یا بسته است یا در حرکت
        if st == "open":
            # بوم از حالت کاملاً باز خارج شد (بسته‌شدن دستی/برق) — در حال بسته‌شدن فرض کن
            self._set_state("closing")
            self._deadline = now + self._expected_travel()
            self._close_at = 0.0
        elif st == "unknown":
            if self.step_mode and not self._step_initial_sync:
                # حالت پله‌ای: قرمزِ تنها بعد از توقف می‌تواند «ایستاده در میانه» باشد؛
                # بسته فرضش نمی‌کنیم تا فرمان پله‌ای برعکس عمل نکند (همگام‌سازی با سبز انجام می‌شود).
                return
            # بعد از توقف دستی، قرمزِ تنها یعنی بسته است (فرض زمانی).
            # اما «خطا» با فیدبک عادی پاک نمی‌شود — فقط فرمان تازه یا رسیدن واقعی به انتها آن را برمی‌دارد.
            self._set_state("closed")
            self._step_initial_sync = False
            self._reopen_loops = 0
        # opening/closing: منتظر مهلت می‌مانیم

    def _tick_timers(self, now: float) -> None:
        st = self._state
        if self.feedback_enabled:
            if st == "opening" and self._deadline and now > self._deadline:
                self._fail(f"بوم «{self.name}» باز نشد",
                           "فیدبک «باز کامل» (سبز) در مهلت نرسید؛ فتوسل، لیمیت‌سوئیچ و موتور را بررسی کنید",
                           code="barrier_motion")
            elif st == "closing" and self._deadline and now > self._deadline:
                # بسته‌شدن مستقیم فیدبک ندارد (قرمز یعنی بسته یا در حرکت) — با تایمر فرض می‌شود بسته
                self._set_state("closed")
                self._reopen_loops = 0
                self._deadline = 0.0
        else:
            # بدون بازخورد: زمان‌های اسمی حرکت (~۱۰ ثانیه) وضعیت را جلو می‌برند
            nominal = 10.0
            if st == "opening" and self._deadline and now > self._deadline:
                self._set_state("open")
                self._deadline = 0.0
                self._arm_close(now)
            elif st == "closing" and self._deadline and now > self._deadline:
                self._set_state("closed")
                self._deadline = 0.0
        if st == "open" and self._close_at and now >= self._close_at:
            self._close_at = 0.0
            self._handle_cmd("CLOSE", "auto-close", now)

    def _handle_connect(self, ev) -> None:
        self._manual_hold = False
        if self._is_sim:
            self._transport.connect()
            self._last_ok = time.time()
            self._ever_connected = True
            self._sync_status_conn()
            self.errlog.add("راهبند", f"اتصال راهبند «{self.name}» برقرار شد",
                            "پورت شبیه‌ساز (SIM)", code="barrier", severity="info")
        else:
            ok = bool(self._transport.connect())
            if ok:
                self._comm_fails = 0
                self._comm_warned = False
                self._last_ok = time.time()
                self._ever_connected = True
                self._sync_status_conn()
                self.errlog.add("راهبند", f"اتصال راهبند «{self.name}» برقرار شد",
                                f"پورت {self._port_label()}", code="barrier", severity="info")
            else:
                self._sync_status_conn()
                self.errlog.add("راهبند", f"اتصال به راهبند «{self.name}» برقرار نشد",
                                self._transport_error() or f"پورت {self._port_label()}",
                                code="barrier", severity="warn")
        if ev is not None:
            ev.set()

    def _handle_disconnect(self, ev) -> None:
        # v1.21.0 — قطع اتصال هرگز فرمانی نمی‌فرستد و وضعیت به «نامشخص» می‌رود
        self._manual_hold = True
        self._pending = None
        self._close_at = 0.0
        self._deadline = 0.0
        self._comm_fails = 0
        self._comm_warned = False
        try:
            self._transport.disconnect()
        except Exception:
            pass
        if self._state != "fault":
            self._set_state("unknown")
        else:
            self._sync_status_conn()
        self.errlog.add("راهبند", f"اتصال راهبند «{self.name}» قطع شد",
                        "قطع دستی از تنظیمات — هیچ فرمانی ارسال نمی‌شود",
                        code="barrier", severity="info")
        if ev is not None:
            ev.set()

    def _handle_test(self, box) -> None:
        """تست ارتباط بدون باز/بسته‌کردن بوم: فقط PING/PONG و خواندن STATE."""
        res = {"ok": False, "ping": False, "feedback": None, "error": "",
               "state": self._state, "connected": False}
        try:
            if self._manual_hold:
                self._manual_hold = False
            if not self._transport.connected:
                self._transport.connect()
            res["connected"] = bool(self._transport.connected)
            if not res["connected"]:
                res["error"] = self._transport_error() or "ارتباط برقرار نیست"
            elif not self._transport.ping():
                res["ping"] = False
                res["error"] = ("رابط به PING پاسخ نداد — فریمور barrier-arduino.ino روی برد نصب نیست "
                                "یا سرعت ارتباط (baud) درست نیست")
            elif self.feedback_enabled:
                fb = self._transport.feedback()
                if fb is None:
                    res["error"] = "پاسخ STATE نیامد — سیم‌کشی بازخورد فلاشر را بررسی کنید"
                else:
                    res["ok"] = True
                    res["ping"] = True
                    res["feedback"] = [bool(fb[0]), bool(fb[1])]
                    self._last_ok = time.time()
                    self._ever_connected = True
                    self._sync_status_conn()
            else:
                res["ok"] = True
                res["ping"] = True
                self._last_ok = time.time()
                self._ever_connected = True
                self._sync_status_conn()
        except Exception as exc:
            res["error"] = f"خطای تست ارتباط — {exc}"
        res["last_ok"] = _fmt_ts(max(float(self._last_ok or 0.0),
                                     float(getattr(self._transport, "last_ok", 0.0) or 0.0)))
        res["last_ok_ts"] = round(float(self._last_ok or 0.0), 3)
        res["state"] = self._state
        if not self._transport.connected:
            self._sync_status_conn()
        if res["ok"]:
            self.errlog.add("راهبند", f"تست ارتباط «{self.name}» موفق بود",
                            "PING/PONG و STATE پاسخ داد — فرمانی به بوم ارسال نشد",
                            code="barrier", severity="info")
        else:
            self.errlog.add("راهبند", f"تست ارتباط «{self.name}» ناموفق بود",
                            res["error"], code="barrier", severity="warn")
        box.update(res)
        ev = box.get("_ev")
        if ev is not None:
            ev.set()

    def _loop(self) -> None:
        last_poll = 0.0
        last_try_connect = 0.0
        while not self._stop_ev.is_set():
            now = time.time()
            # فرمان‌های صف
            try:
                while True:
                    action, payload = self._q.get_nowait()
                    if action == "CONNECT":
                        self._handle_connect(payload)
                    elif action == "DISCONNECT":
                        self._handle_disconnect(payload)
                    elif action == "TEST":
                        self._handle_test(payload)
                    else:
                        self._handle_cmd(action, payload, now)
            except queue.Empty:
                pass
            # فرمانِ صف‌شده پشت فاصلهٔ پالس
            if self._pending is not None and not self._gap_blocked(now):
                _act, _src = self._pending
                self._pending = None
                self._handle_cmd(_act, _src, now)
            # اتصال/اتصال مجدد خودکار (بعد از قطع کابل) — تا وقتی کاربر دستی قطع نکرده
            if not self._transport.connected and not self._manual_hold:
                if self._is_sim:
                    self._transport.connect()
                    self._sync_status_conn()
                elif now - last_try_connect >= _RECONNECT_S:
                    last_try_connect = now
                    had = self._ever_connected
                    if self._transport.connect():
                        self._comm_fails = 0
                        self._comm_warned = False
                        self._last_ok = now
                        if had:
                            self.errlog.add("راهبند", f"ارتباط با راهبند «{self.name}» دوباره برقرار شد",
                                            f"پورت {self._port_label()}", code="barrier", severity="info")
                        self._ever_connected = True
                    self._sync_status_conn()
            # بازخورد
            if self.feedback_enabled and now - last_poll >= _POLL_S and self._transport.connected:
                last_poll = now
                fb = None
                try:
                    fb = self._transport.feedback()
                except Exception:
                    fb = None
                if fb is None:
                    self._comm_fails += 1
                    self._sync_status_conn()
                    if self._comm_fails >= 6 and not self._is_sim:
                        # ۶ بار پشت‌سرهم پاسخ نیامد: اتصال را رها کن تا از نو وصل شود
                        if self._transport.connected:
                            self._transport.disconnect()
                        if not self._transport_error():
                            try:
                                self._transport.last_error = ("رابط به فرمان‌ها پاسخ نمی‌دهد — "
                                                             "کابل USB و برق آردوینو را بررسی کنید")
                            except Exception:
                                pass
                        # v1.21.0 — قطع ارتباط: وضعیت «نامشخص» (نه باز/بسته) و لغو هر فرمان معلق
                        self._pending = None
                        self._close_at = 0.0
                        self._deadline = 0.0
                        if self._state != "fault":
                            self._set_state("unknown")
                        else:
                            self._sync_status_conn()
                        if not self._comm_warned:
                            self._comm_warned = True
                            err = self._transport_error()
                            detail = ((err + " — ") if err else "") + \
                                "کابل USB/سریال و پورت COM را بررسی کنید؛ سامانه بدون راهبند به تشخیص ادامه می‌دهد"
                            self.errlog.add("راهبند", f"ارتباط با رابط راهبند «{self.name}» قطع شد",
                                            detail, code="barrier")
                else:
                    self._comm_fails = 0
                    self._comm_warned = False
                    self._last_ok = now
                    self._ever_connected = True
                    self._sync_status_conn()
                    green, red = fb
                    if not green and not red:
                        if not self._both_off_since:
                            self._both_off_since = now
                        elif now - self._both_off_since > 10 and self._state != "fault":
                            self._fail(f"بازخورد نامعتبر «{self.name}»",
                                       "هر دو چراغ فلاشر خاموش است؛ سیم‌کشی فلاشر/ورودی‌ها را بررسی کنید (یا بازخورد را در تنظیمات خاموش کنید)",
                                       code="barrier_motion")
                    else:
                        self._on_feedback(green, red, now)
            self._tick_timers(now)
            self._stop_ev.wait(0.1)


# --------------------------------------------------------------------------- #
# مدیریت همهٔ راهبندها                                                         #
# --------------------------------------------------------------------------- #
class BarrierManager:
    def __init__(self, db, errlog):
        self.db = db
        self.errlog = errlog
        self._lock = threading.Lock()
        self._controllers: dict[str, BarrierController] = {}
        self._by_camera: dict[int, BarrierController] = {}
        self._enabled = False

    def _common(self, st: dict) -> dict:
        return {
            "pulse_ms": _int_setting(st, "barrier_pulse_ms", 700, 150, 3000),
            "close_delay_s": _int_setting(st, "barrier_close_delay_s", 10, 0, 300),
            "travel_timeout_s": _int_setting(st, "barrier_travel_timeout_s", 25, 5, 120),
        }

    def apply_settings(self) -> None:
        """تنظیمات جاری را با کنترلرهای در حال اجرا هم‌گام می‌کند (بدون ری‌استارت بی‌مورد)."""
        try:
            st = self.db.settings()
        except Exception:
            return
        enabled = str(st.get("barrier_enabled", "0")) == "1"
        try:
            desired = sanitize_barriers(st.get("barriers_json") or "[]") if enabled else []
        except ValueError as exc:
            desired = []
            self.errlog.add("راهبند", "تنظیمات راهبند خوانده نشد", str(exc), code="barrier", severity="warn")
        common = self._common(st)
        with self._lock:
            self._enabled = enabled
            keep = {}
            for cfg in desired:
                sig_new = (cfg["port"], cfg.get("channel", ""), cfg["baud"], tuple(cfg["cameras"]), cfg["feedback"],
                           common["pulse_ms"], common["close_delay_s"], common["travel_timeout_s"], cfg["name"],
                           bool(cfg.get("step", False)))   # open_direction: به‌روزرسانی زنده، خارج از امضا
                old = self._controllers.get(cfg["id"])
                if old is not None and old.signature() == sig_new:
                    old.armed = bool(cfg.get("armed", False))   # v1.21.0 — بدون قطع اتصال
                    old.open_direction = str(cfg.get("open_direction") or "both")   # جهت: زنده، بدون ری‌استارت
                    old.auto_open_statuses = tuple(cfg.get("auto_open_statuses") or [1])  # سیاست وضعیت‌ها هم زنده
                    keep[cfg["id"]] = old
                    continue
                if old is not None:
                    old.shutdown()
                ctl = BarrierController(cfg, common, self.errlog)
                ctl.start()
                keep[cfg["id"]] = ctl
            for bid, old in self._controllers.items():
                if bid not in keep:
                    old.shutdown()
            self._controllers = keep
            self._by_camera = {}
            for ctl in keep.values():
                for cid in ctl.cameras:
                    self._by_camera[int(cid)] = ctl

    def on_decision(self, camera_id, direction, allowed, plate: str = "",
                    status: Optional[int] = None) -> None:
        """Apply this barrier's automatic-open policy to one confirmed decision.

        The server supplies the real decision ``status``: 0 denied, 1 allowed,
        2 unregistered.  For compatibility, the third positional argument may
        still be the old boolean ``allowed``; a false legacy call remains a
        no-op because it cannot distinguish denied from unregistered plates.
        New callers may also pass 0/1/2 directly as that positional argument.
        """
        if camera_id is None:
            return
        try:
            cid = int(camera_id)
        except (TypeError, ValueError):
            return
        with self._lock:
            ctl = self._by_camera.get(cid)
        if ctl is None:
            return
        if status is None:
            if isinstance(allowed, bool):
                if not allowed:
                    return
                status = 1
            else:
                # Also accept the new status as the third positional argument.
                status = allowed
        try:
            parsed_status = _parse_auto_open_statuses(status)
        except ValueError:
            return
        if len(parsed_status) != 1:
            return
        status = parsed_status[0]
        # When both forms are supplied, do not let contradictory values turn a
        # denied/unregistered decision into an allowed one (or vice versa).
        if isinstance(allowed, bool) and bool(allowed) != (status == 1):
            return
        if status not in getattr(ctl, "auto_open_statuses", (1,)):
            return
        # جهت بازشدن: اگر راهبند روی فقط ورود/فقط خروج تنظیم شده، خوانش جهت مخالف را باز نمی‌کند.
        # جهت نامشخص یا both (دوربین دوجهته با جهت نامعلوم) مثل قبل باز می‌کند.
        want = str(getattr(ctl, "open_direction", "both") or "both").strip().lower()
        got = str(direction or "").strip().lower()
        if want in ("entry", "exit") and got in ("entry", "exit") and got != want:
            return
        if status == 1:
            source = f"plate:{plate}" if plate else "decision"
        else:
            source = f"decision:{status}:{plate}" if plate else f"decision:{status}"
        ctl.request_open(source)

    def manual(self, barrier_id: str, action: str) -> dict:
        with self._lock:
            ctl = self._controllers.get(barrier_id)
        if ctl is None:
            raise KeyError(barrier_id)
        if action not in ("open", "close", "stop"):
            raise ValueError(action)
        if not ctl.can_control():
            self.errlog.add("راهبند", f"فرمان دستی «{ctl.name}» ارسال نشد",
                            "کنترل واقعی فعال نیست — گزینهٔ «تأیید پروتکل و سیم‌کشی» را در تنظیمات روشن کنید",
                            code="barrier", severity="warn")
            raise PermissionError("کنترل واقعی این راهبند فعال نیست — در تنظیمات، گزینهٔ «تأیید پروتکل و سیم‌کشی» را روشن و ذخیره کنید")
        if action == "open":
            ctl.request_open("manual")
        elif action == "close":
            ctl.request_close("manual")
        elif action == "stop":
            ctl.request_stop("manual")
        else:
            raise ValueError(action)
        time.sleep(0.15)
        return ctl.status()

    def status_all(self) -> list[dict]:
        with self._lock:
            ctls = list(self._controllers.values())
        return [c.status() for c in ctls]

    def _ctl_for(self, barrier_id: str) -> BarrierController:
        with self._lock:
            ctl = self._controllers.get(barrier_id)
        if ctl is None:
            raise KeyError(barrier_id)
        return ctl

    def status(self, barrier_id: str) -> dict:
        return self._ctl_for(barrier_id).status()

    def connect(self, barrier_id: str) -> dict:
        """اتصال دستی به یک راهبند مشخص (بدون ارسال فرمان به بوم)."""
        return self._ctl_for(barrier_id).request_connect(wait=True)

    def disconnect(self, barrier_id: str) -> dict:
        """قطع دستی اتصال یک راهبند (بدون ارسال فرمان؛ اتصال مجدد خودکار خاموش می‌شود)."""
        return self._ctl_for(barrier_id).request_disconnect(wait=True)

    def test(self, barrier_id: str) -> dict:
        """تست ارتباط بدون باز/بسته‌کردن راهبند (فقط PING/PONG و STATE)."""
        return self._ctl_for(barrier_id).request_test()

    def available_ports(self) -> list[dict]:
        """پورت‌های COM موجود + تشخیص USB/Arduino برای نمایش و انتخاب در تنظیمات."""
        out: list[dict] = []
        seen: set[str] = set()
        try:
            from serial.tools import list_ports
            for p in list_ports.comports():
                dev = normalize_port(getattr(p, "device", "") or "")
                if not dev or dev in seen:
                    continue
                seen.add(dev)
                desc = str(getattr(p, "description", "") or "")
                mfg = str(getattr(p, "manufacturer", "") or "")
                prod = str(getattr(p, "product", "") or "")
                hwid = str(getattr(p, "hwid", "") or "")
                vid = getattr(p, "vid", None)
                pid = getattr(p, "pid", None)
                blob = " ".join([desc, mfg, prod, hwid]).lower()
                arduino = any(w in blob for w in (
                    "arduino", "ch340", "ch341", "usb serial", "usb-serial", "wch",
                    "ftdi", "cp210", "silabs", "prolific", "atmel", "atmega"))
                usb = bool(vid) or ("usb" in hwid.lower()) or ("vid:" in hwid.lower())
                extra = mfg if mfg and mfg.lower() not in desc.lower() else ""
                label = " — ".join(x for x in (desc or prod or dev, extra) if x) or dev
                out.append({"port": dev, "description": desc or dev, "label": label,
                            "manufacturer": mfg, "product": prod, "hwid": hwid,
                            "vid": vid, "pid": pid, "is_usb": bool(usb),
                            "is_arduino": bool(arduino)})
        except Exception:
            pass
        out.sort(key=lambda x: (0 if x.get("is_arduino") else 1,
                                0 if x.get("is_usb") else 1, x.get("port", "")))
        return out

    def health_summary(self) -> dict:
        rows = self.status_all()
        return {"enabled": bool(self._enabled), "total": len(rows),
                "connected": sum(1 for r in rows if r.get("connected")),
                "faults": sum(1 for r in rows if r.get("state") == "fault"),
                "barriers": [{"id": r["id"], "name": r["name"], "state": r["state"]} for r in rows]}

    def pause_all(self) -> None:
        """نگهداشت آپدیت: همهٔ راهبندها خاموش (بدون پالس)؛ apply_settings آنها را بازمی‌گرداند."""
        self.shutdown()

    def shutdown(self) -> None:
        with self._lock:
            ctls = list(self._controllers.values())
            self._controllers = {}
            self._by_camera = {}
        for c in ctls:
            try:
                c.shutdown()
            except Exception:
                pass
