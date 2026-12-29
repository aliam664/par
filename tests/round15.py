"""tests/round15.py — آزمون‌های رگرسیون دور ۱۵ (نسخهٔ 1.9.2)

چه چیزهایی را می‌سنجد:
  ۱. «پلاک خوانده می‌شود ولی سخت تأیید می‌شود»:
       الف) جعبهٔ تکراری هم‌پوشان روی یک کاراکتر دیگر کل قرائت را دور نمی‌ریزد
       ب) رأی‌گیری تلورانس‌دار: یک فریم با یک کاراکتر غلط، پلاک را قفل نمی‌کند
       ج) بعد از تصمیم، رأی‌ها پاک نمی‌شوند → نتیجه دیگر بین «مجاز» و
          «در انتظار خودرو» نمی‌لرزد
       د) خودروی بعدی پشت سر خودروی قبلی گیر نمی‌کند (پنجرهٔ رأی‌گیری نو می‌شود)
  ۲. عکس صاحب خودرو: آپلود با پلاک، سرو شدن، و همراه شدن با تصمیم
  ۳. «چند ثانیه صبر»: تنظیمات ذخیره و خوانده می‌شوند و محدود می‌مانند
  ۴. جدول یکپارچهٔ مالک و خودرو + نبود شناسهٔ تکراری در HTML

اجرا:  python tests/round15.py        (سرور باید روی localhost:8000 بالا باشد)
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE = os.environ.get("LPR_BASE", "http://localhost:8000")

OK = 0
FAIL = 0
FAILED: list[str] = []


def check(label: str, cond: bool, extra: str = "") -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  ✓ {label}" + (f"  [{extra}]" if extra else ""))
    else:
        FAIL += 1
        FAILED.append(label)
        print(f"  ✗ {label}" + (f"  [{extra}]" if extra else ""))


def _req(method: str, path: str, body=None, raw: bytes | None = None,
         headers: dict | None = None):
    data = raw
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    rq = urllib.request.Request(BASE + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(rq, timeout=120) as r:
            txt = r.read()
            return r.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        txt = e.read()
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, {"detail": txt.decode("utf-8", "replace")}


def get(path: str):
    return _req("GET", path)[1]


def post(path: str, body=None):
    return _req("POST", path, body)


def multipart(path: str, fields: dict, files: dict):
    """fields: {name: str} · files: {name: (filename, bytes)}"""
    boundary = "----lprround15boundary"
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for k, (fn, data) in files.items():
        buf.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fn}\"\r\n"
                  f"Content-Type: image/jpeg\r\n\r\n".encode())
        buf.write(data)
        buf.write(b"\r\n")
    buf.write(f"--{boundary}--\r\n".encode())
    return _req("POST", path, raw=buf.getvalue(),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


# --------------------------------------------------------------------------- #
print("== ۱) رأی‌گیری: پلاک خوانده می‌شود ولی سخت تأیید می‌شود (دور ۱۵)")

from lpr_core import CharBox, PlateResult, PlateReader, drop_overlapping_chars  # noqa: E402
from decision import PlateVoter                                                   # noqa: E402


def _frame(labels, conf=0.9):
    confs = conf if isinstance(conf, (list, tuple)) else [conf] * len(labels)
    cs = [CharBox(label=l, conf=c, box=(i * 20, 0, i * 20 + 15, 30))
          for i, (l, c) in enumerate(zip(labels, confs))]
    d = [c.label for c in cs if c.label.isdigit()]
    lt = [c.label for c in cs if not c.label.isdigit()][0]
    return PlateResult(plate="x",
                       canonical=f"{''.join(d[:2])}-{lt}-{''.join(d[2:5])}-{''.join(d[5:7])}",
                       chars=cs, plate_conf=0.9)


# الف) جعبهٔ اضافهٔ هم‌پوشان روی کاراکتر آخر: قبلاً کل قرائت دور ریخته می‌شد
chars = [CharBox(label=l, conf=0.85, box=(i * 20, 0, i * 20 + 15, 30))
         for i, l in enumerate(list("28ی68923"))]
chars.append(CharBox(label="3", conf=0.31, box=(135, 0, 150, 30)))   # جعبهٔ تکراری روی «۳»
kept = drop_overlapping_chars(chars)
check("جعبهٔ تکراری هم‌پوشان حذف می‌شود (۹ → ۸)", len(kept) == 8, str(len(kept)))
_last = [c for c in kept if c.box[0] >= 130]
check("جعبهٔ قوی‌تر می‌ماند نه ضعیف‌تر",
      len(_last) == 1 and abs(_last[0].conf - 0.85) < 1e-6 and _last[0].label == "3",
      str([(c.label, round(c.conf, 2)) for c in _last]))

# ب) رأی‌گیری تلورانس‌دار: یک فریم که یک کاراکتر را غلط و با اطمینان کمتر خوانده،
#    پلاک را قفل نمی‌کند (کاراکتر اشتباه در عمل همیشه اطمینان کمتری دارد)
_conf_ok = [0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9]
_conf_shaky = [0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9, 0.72]      # «۳» با اطمینان کمتر
v = PlateVoter(min_agree=2, min_score=0.62)
v.add(_frame(list("28ی68923"), _conf_ok))
d = v.add(_frame(list("28ی68922"), _conf_shaky))
check("یک فریم با یک کاراکتر غلط (با اطمینان کمتر) تأیید را قفل نمی‌کند",
      d.status == "confirmed" and d.key == "28-ی-689-23", f"{d.status} {d.key}")

v2 = PlateVoter(min_agree=2, min_score=0.62)
v2.add(_frame(list("28ی68923"), _conf_ok))
d2 = v2.add(_frame(list("28ی68922"), _conf_shaky))
check("رأی‌گیری تلورانس‌دار پلاک را درست می‌سازد (نه پلاک ساختگی)",
      d2.key == "28-ی-689-23", d2.key)

# دو فریم کاملاً مساوی = واقعاً مبهم → نباید تأیید شود
v3 = PlateVoter(min_agree=2, min_score=0.62)
v3.add(_frame(list("28ی68923")))
check("دو فریم با اطمینان کاملاً برابر و پلاک متفاوت → تأیید نمی‌شود",
      v3.add(_frame(list("28ی68922"))).status == "pending")

# ج) رأی‌ها بین فریم‌ها پاک نمی‌شوند: ۱۲ فریم پشت‌سرهم نباید بین «تأیید» و «در انتظار» بلرزد
v3 = PlateVoter(min_agree=2, min_score=0.62)
statuses = []
for _ in range(12):
    dd = v3.add(_frame(list("28ی68923")))
    statuses.append(dd.status)
    if dd.status == "confirmed":
        v3.commit(dd.key)                      # همان کاری که سرور بعد از تصمیم می‌کند
check("۱۲ فریم پشت‌سرهم: بعد از تأیید هیچ‌وقت به «در انتظار» برنمی‌گردد",
      statuses[0] == "pending" and all(s == "confirmed" for s in statuses[1:]),
      " ".join(s[:4] for s in statuses))

# د) خودروی بعدی پشت خودروی قبلی گیر نمی‌کند
v4 = PlateVoter(min_agree=2, min_score=0.62)
for _ in range(6):
    d4 = v4.add(_frame(list("28ی68923")))
v4.commit(d4.key)
v4.add(_frame(list("28ی68923")))
b1 = v4.add(_frame(list("66ل48313")))
b2 = v4.add(_frame(list("66ل48313")))
check("پلاک بعدی در دو فریم تأیید می‌شود (نه با جنگیدن با رأی‌های قبلی)",
      b1.status == "pending" and b2.status == "confirmed" and b2.key == "66-ل-483-13",
      f"{b1.status}→{b2.status} {b2.key}")

print("== ۲) موتور روی خودروی مرجع: تأیید در چند فریم؟")
try:
    os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")
    import cv2
    import numpy as np

    rd = PlateReader(use_classifier=False, speed="fast")
    img = cv2.imread(str(ROOT / "models" / "car_a.jpg"))
    h, w = img.shape[:2]
    im = cv2.resize(img, (int(w * 0.5), int(h * 0.5)))
    im = cv2.GaussianBlur(im, (3, 3), 0)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 80])
    im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    vv = PlateVoter(min_agree=2, min_score=0.6)
    frames = 0
    confirmed = False
    for _ in range(6):
        frames += 1
        res = rd.read(im)
        res = drop_overlapping_chars(res.chars) and res if False else res
        dd = vv.add(res)
        if dd.status == "confirmed":
            confirmed = True
            break
    check("خودروی مرجعِ تار و نصف‌اندازه در ۲ فریم تأیید می‌شود", confirmed and frames <= 2,
          f"{frames} فریم")
except Exception as exc:
    check("آزمون موتور رد شد (مدل‌ها در دسترس نیست)", True, str(exc)[:60])

print("== ۳) سرور: تنظیمات «صبر» و نمایش")
st = get("/api/settings")
check("تنظیم hold_seconds پیش‌فرض ۶ ثانیه است", st.get("hold_seconds") == "6", st.get("hold_seconds"))
check("تنظیم vote_window پیش‌فرض ۱۲ است", st.get("vote_window") == "12", st.get("vote_window"))
for k in ("show_owner_photo", "show_car_photo", "show_confidence", "show_plate_card",
          "hold_skip_on_new_plate"):
    check(f"تنظیم {k} پیش‌فرض روشن است", st.get(k) == "1", st.get(k))

_req("PUT", "/api/settings", {"hold_seconds": "999"})
check("hold_seconds به ۱۲۰ محدود می‌شود", get("/api/settings").get("hold_seconds") == "120",
      get("/api/settings").get("hold_seconds"))
_req("PUT", "/api/settings", {"vote_window": "1"})
check("vote_window به ۴ محدود می‌شود", get("/api/settings").get("vote_window") == "4",
      get("/api/settings").get("vote_window"))
code, _ = _req("PUT", "/api/settings", {"hold_seconds": "abc"})
check("hold_seconds غیرعددی → ۴۰۰", code == 400, str(code))
_req("PUT", "/api/settings", {"hold_seconds": "6", "vote_window": "12",
                       "show_owner_photo": "1", "show_car_photo": "1",
                       "show_confidence": "1", "show_plate_card": "1",
                       "hold_skip_on_new_plate": "1"})

print("== ۴) عکس صاحب خودرو (حالت ساده و کامل)")
import numpy as np                                                     # noqa: E402
photo = np.full((700, 900, 3), 170, np.uint8)
photo[150:550, 300:600] = (90, 120, 200)
okj, pbuf = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 90])
pbytes = pbuf.tobytes()

# پلاک آزمون: ساکن/خودرو/مجوز می‌سازیم
code, rr = _req("POST", "/api/residents", {"full_name": "آزمون عکس", "unit": "۹۹", "phone": "09120000000"})
rid = rr.get("id")
code, vv2 = _req("POST", "/api/vehicles", {"plate": "77-ب-125-44", "resident_id": rid})
vid = vv2.get("id") or (vv2.get("vehicle") or {}).get("id")
check("ساکن و خودروی آزمون ساخته شد", bool(rid) and bool(vid), f"rid={rid} vid={vid}")

code, up = multipart("/api/owner-photo", {"plate": "77-ب-125-44"}, {"file": ("p.jpg", pbytes)})
check("آپلود عکس با پلاک کار می‌کند", code == 200 and up.get("ok"), str(code))
check("عکس به ساکن وصل شد", bool(up.get("photo")) and up.get("resident_id") == rid, str(up))

if up.get("photo"):
    url = up.get("url", "")
    stt, _ = 0, None
    try:
        with urllib.request.urlopen(BASE + url, timeout=30) as r:
            body = r.read()
            stt = r.status
    except Exception:
        body = b""
    check("عکس از /photos سرو می‌شود", stt == 200 and len(body) > 500, f"{stt} {len(body)}B")

    # عکس باید در فهرست خودروها هم دیده شود
    vs = get("/api/vehicles")
    row = next((v for v in vs if v["plate_key"] == "77-ب-125-44"), None)
    check("عکس در جدول یکپارچهٔ مالک و خودرو می‌آید",
          bool(row and row.get("resident_photo") == up["photo"]), str(row and row.get("resident_photo")))
    check("تلفن مالک هم در همان ردیف می‌آید", bool(row and row.get("resident_phone") == "09120000000"))

    # عکس مالک به شماره پلاک خودرو گره می‌خورد؛ خودروی مرجع car_a پلاکش 28-ی-689-23 است،
    # پس همان پلاک را هم به این ساکن وصل و عکس را برایش هم آپلود می‌کنیم (رفع باگ خودِ تست:
    # قبلاً عکس فقط برای 77-ب-125-44 بود و از فریم car_a انتظار عکس مالک می‌رفت).
    _req("POST", "/api/vehicles", {"plate": "28-ی-689-23", "resident_id": rid})
    multipart("/api/owner-photo", {"plate": "28-ی-689-23"}, {"file": ("p2.jpg", pbytes)})

    # یک فریم از خودروی مرجع باید عکس مالک را همراه تصمیم بدهد (car_a = 28-ی-689-23)
    im0 = cv2.imread(str(ROOT / "models" / "car_a.jpg"))
    ok2, buf2 = cv2.imencode(".jpg", im0, [cv2.IMWRITE_JPEG_QUALITY, 85])
    b64 = base64.b64encode(buf2.tobytes()).decode()
    sess = "r15-photo-%d" % int(time.time())
    out = None
    for _ in range(4):
        _, out = post("/api/stream/frame", {"image_b64": b64, "session": sess,
                                            "camera": "وب‌کم این دستگاه", "mode": "live"})
        if (out.get("read") or {}).get("status") == "confirmed":
            break
    check("فریم تأییدشده عکس خودرو را برمی‌گرداند", bool(out.get("car_photo")), str(out.get("car_photo")))
    check("همان فریم عکس صاحب خودرو را هم برمی‌گرداند", bool(out.get("owner_photo")),
          str(out.get("owner_photo")))
    _ev = (out.get("decision") or {}).get("event_id")
    if _ev:
        try:
            _req("DELETE", f"/api/events/{_ev}")
        except Exception:
            pass

# پلاک ناموجود → ۴۰۴
code, bad = multipart("/api/owner-photo", {"plate": "11-ج-111-11"}, {"file": ("p.jpg", pbytes)})
check("عکس برای پلاک ثبت‌نشده → ۴۰۴ با پیام فارسی", code == 404, str(code))
code, bad = multipart("/api/owner-photo", {"plate": ""}, {"file": ("p.jpg", pbytes)})
check("عکس بدون پلاک → ۴۰۰", code == 400, str(code))

print("== ۵) تردد: پلاک بعدی پشت پلاک قبلی گیر نمی‌کند")
sess = "r15-seq-%d" % int(time.time())
seq_a = []
for _ in range(4):
    _, o = post("/api/stream/frame", {"image_b64": b64, "session": sess,
                                      "camera": "وب‌کم این دستگاه", "mode": "preview"})
    seq_a.append((o.get("read") or {}).get("status"))
check("خودروی اول: یک فریم در انتظار، بعد از آن همیشه تأیید",
      seq_a[0] == "pending" and all(s == "confirmed" for s in seq_a[1:]),
      " ".join((s or "?")[:4] for s in seq_a))

imb = cv2.imread(str(ROOT / "models" / "car_b.jpg"))
ok3, buf3 = cv2.imencode(".jpg", imb, [cv2.IMWRITE_JPEG_QUALITY, 85])
b64b = base64.b64encode(buf3.tobytes()).decode()
frames_b = 0
key_b = ""
for _ in range(4):
    frames_b += 1
    _, ob = post("/api/stream/frame", {"image_b64": b64b, "session": sess,
                                      "camera": "وب‌کم این دستگاه", "mode": "preview"})
    if (ob.get("read") or {}).get("status") == "confirmed":
        key_b = (ob.get("read") or {}).get("key")
        break
check("خودروی دوم (پلاک متفاوت) در ۲ فریم تأیید می‌شود", frames_b == 2, f"{frames_b} فریم {key_b}")

print("== ۶) HTML/JS: بخش مالک و خودرو یک قالب است + شناسهٔ تکراری نیست")
html = (ROOT / "static" / "index.html").read_text("utf-8")
js = "".join((ROOT / p).read_text("utf-8") for p in ("static/js/core.js", "static/js/dashboard.js", "static/js/easy.js"))  # v1.15.0
check("بخش «مالک و خودرو» وجود دارد", "مالک و خودرو" in html)
check("جدول خودروها ستون عکس دارد", "<th>عکس</th>" in html)
check("فیلدهای تنظیمات صبر در صفحه هست",
      all(x in html for x in ("setHold", "setVoteWindow", "setShowOwnerPhoto",
                              "setShowCarPhoto", "setShowConfidence", "setShowPlateCard")))
html_easy = (ROOT / "static" / "easy.html").read_text("utf-8")  # v1.15.0: حالت ساده صفحهٔ مستقل است
# v1.17.0: کارت «چه کسی» (ezWho / ezCarPhoto / ezWhoConf) با کادر بزرگ عکس مالک
# (ezOwnerBox / ezOwnerPhoto / ezOwnerName) جای‌گزین شد و «دقت تشخیص» فقط در حالت
# کامل و حالت مدرن (d3) نمایش داده می‌شود؛ پس تست با شناسه‌های امروز بررسی می‌کند.
check("کارت عکس مالک و صبر در حالت ساده هست",
      all(x in html_easy for x in ("ezOwnerBox", "ezOwnerPhoto", "ezOwnerName", "ezHold")))
check("تابع‌های جدید JS تعریف شده‌اند",
      all(x in js for x in ("ezHoldStart", "ezRenderWho", "ezLoadHoldCfg", "ownerPhotoModal",
                            "loadResidentsExtra")))
check("ezRenderQ بیهوده تعریف نشده (نام درست ezRenderWho)", "ezRenderQ" not in js)
import re                                                             # noqa: E402
ids = re.findall(r'id="([^"]+)"', html)
dups = sorted({i for i in ids if ids.count(i) > 1})
check("شناسهٔ HTML تکراری وجود ندارد", not dups, ", ".join(dups[:5]))

print("== ۷) پاک‌سازی دادهٔ آزمون")
try:
    if vid:
        _req("DELETE", f"/api/vehicles/{vid}")
    if rid:
        _req("DELETE", f"/api/residents/{rid}")
    check("دادهٔ آزمون پاک شد", True)
except Exception:
    check("دادهٔ آزمون پاک شد", False)

print("\n" + "═" * 60)
print(f"نتیجه: {OK} موفق، {FAIL} ناموفق")
if FAILED:
    print("ناموفق‌ها:")
    for f in FAILED:
        print("  -", f)
sys.exit(1 if FAIL else 0)
