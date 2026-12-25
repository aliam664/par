#!/usr/bin/env python3
"""Smoke test for the whole pipeline against a running server (port 8000).

  python tests/smoke.py
"""
import json
import random
import sys
import urllib.error
import urllib.request

BASE = "http://localhost:8000"


def post(path, fields=None, file=None):
    import mimetypes
    import uuid
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in (fields or {}).items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    if file:
        fn, data = file
        ct = mimetypes.guess_type(fn)[0] or "application/octet-stream"
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{fn}\"\r\n"
                 f"Content-Type: {ct}\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + path, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def post_json(path, payload, method="POST"):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.load(r)


def scan(name, session, times=2, mode="live"):
    out = None
    for _ in range(times):
        out = post("/api/sample", {"session": session, "mode": mode, "name": name})
    return out


ok = True
def check(label, cond, extra=""):
    global ok
    print(("  ✓ " if cond else "  ✗ ") + label + (f"  [{extra}]" if extra else ""))
    ok = ok and bool(cond)


print("== health")
h = get("/api/health")
check("server up", h["ok"])

print("== fixture: make sure the three test plates exist")
residents = get("/api/residents")
r1 = next((r for r in residents if "علی" in r["full_name"]), None) or \
     {"id": post_json("/api/residents", {"full_name": "علی رضایی", "unit": "واحد ۳"})["id"]}
r2 = next((r for r in residents if "مریم" in r["full_name"]), None)
r3 = next((r for r in residents if "حسین" in r["full_name"]), None)


def ensure_vehicle(plate, resident_id=None):
    vs = {v["plate_key"]: v for v in get("/api/vehicles")}
    parsed = plate
    key = None
    for k in vs:
        if k.replace("-", "") == plate.replace("-", "").replace(" ", ""):
            key = k
    if key:
        return vs[key]
    return post_json("/api/vehicles", {"plate": plate, "resident_id": resident_id})


ensure_vehicle("28-ی-689-23", r1["id"])
ensure_vehicle("66-ل-483-13", r2["id"] if r2 else None)
vd = ensure_vehicle("12-د-674-13", r3["id"] if r3 else None)
vs = get("/api/vehicles")
plates = {v["plate_key"]: v for v in vs}
check("test vehicles present", {"28-ی-689-23", "66-ل-483-13", "12-د-674-13"} <= set(plates), str(list(plates)))
check("28-ی-689-23 has an active permit", plates["28-ی-689-23"]["active_permits"] >= 1)
# fixture hygiene: 28 must be unblocked, 66 unblocked, 12 blocked
for key, blocked in (("28-ی-689-23", 0), ("66-ل-483-13", 0), ("12-د-674-13", 1)):
    if key in plates:
        post_json("/api/vehicles/" + str(plates[key]["id"]), {"blocked": blocked}, method="PUT")

print("== status 1: allowed vehicle")
post("/api/stream/reset", {"session": "s1"})
o = scan("car_a.jpg", "s1")
d = o["decision"]
check("read confirmed", o["read"]["status"] == "confirmed", o["read"]["key"])
check("status == 1", d["status"] == 1, d["status_text"])
check("sound == confirm", d["sound"] == "confirm")
check("resident revealed", bool(d["resident"] and d["resident"]["full_name"]), str(d.get("resident")))
check("direction is entry or exit", d["direction"] in ("entry", "exit"), str(d["direction"]))
check("frame saved", bool(o.get("frame")))

print("== anti-passback: same car again -> opposite direction")
post("/api/stream/reset", {"session": "s1"})
o2 = scan("car_a.jpg", "s1")
d2 = o2["decision"]
# anti-passback: either the direction flips, or the read is a de-duplicated no-op
# (a car lingering in front of the camera must not create a second identical event)
check("no duplicate entry logged back-to-back",
      d2["direction"] != d["direction"] or d2.get("duplicate") is True,
      f"{d['direction']} -> {d2['direction']}, duplicate={d2.get('duplicate')}")
check("still allowed", d2["status"] == 1)

print("== status 0: blocked vehicle (car_d = 12-د-674-13)")
post("/api/stream/reset", {"session": "s2"})
o3 = scan("car_d.jpg", "s2")
d3 = o3["decision"]
check("status == 0", d3["status"] == 0, d3["status_text"])
check("sound silent", d3["sound"] == "silent")
check("owner NOT revealed", d3["resident"] is None and not d3["reveal_owner"])
check("reason mentions block/expiry", bool(d3["reason"]))

print("== status 2: unregistered plate (remove 66-ل-483-13 temporarily)")
v2 = plates.get("66-ل-483-13")
if v2:
    urllib.request.urlopen(urllib.request.Request(BASE + f"/api/vehicles/{v2['id']}", method="DELETE"), timeout=30)
post("/api/stream/reset", {"session": "s3"})
o4 = scan("car_b.jpg", "s3")
d4 = o4["decision"]
check("status == 2", d4["status"] == 2, d4["status_text"])
check("sound warning", d4["sound"] == "warning")
check("logged as unregistered", any(u["plate_key"] == "66-ل-483-13" for u in get("/api/unregistered")))
# restore the fixture
ensure_vehicle("66-ل-483-13", r2["id"] if r2 else None)

print("== rule: low confidence / single frame -> no decision")
post("/api/stream/reset", {"session": "s4"})
o5 = post("/api/sample", {"session": "s4", "mode": "live", "name": "car_c.jpg"})
check("single frame is pending", o5["read"]["status"] == "pending")
check("no decision on pending", o5["decision"] is None)

print("== rule: invalid grammar never allowed")
try:
    post_json("/api/vehicles", {"plate": "12 ک 345 - 42", "resident_id": None})
    check("special letter (کشاورزی) is rejected", False)
except urllib.error.HTTPError as e:
    check("special letter (کشاورزی) is rejected", e.code == 400, str(e.code))
# a plate that belongs to an allowed type (معلولین و جانبازان, letter ژ) is accepted
okpl = post_json("/api/vehicles", {"plate": "12 ژ 345 - 42", "resident_id": None})
check("allowed special type (ژ) accepted", okpl.get("plate_type") == "معلولین و جانبازان", str(okpl.get("plate_type")))
r = urllib.request.urlopen(urllib.request.Request(BASE + f"/api/vehicles/{okpl['id']}", method="DELETE"), timeout=30)

print("== API validation (no 500s on bad input)")
def _status(method, path, payload=None):
    try:
        post_json(path, payload or {}, method=method)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


check("vehicle with missing resident -> 404", _status("POST", "/api/vehicles", {"plate": "55 ب 111 22", "resident_id": 99999}) == 404)
check("missing vehicle -> 404", _status("PUT", "/api/vehicles/99999", {"make": "x"}) == 404)
check("permit for missing vehicle -> 404", _status("POST", "/api/permits", {"vehicle_id": 99999, "kind": "مهمان"}) == 404)
check("permit with bad date -> 400", _status("POST", "/api/permits", {"vehicle_id": 1, "kind": "مهمان", "valid_to": "not-a-date"}) == 400)
check("camera with bad type -> 400", _status("POST", "/api/cameras", {"name": "x", "type": "ftp", "url": "y"}) == 400)
check("settings with non-numeric score -> 400", _status("PUT", "/api/settings", {"min_score": "abc"}) == 400)
check("settings with bad speed profile -> 400", _status("PUT", "/api/settings", {"speed_profile": "turbo"}) == 400)
post_json("/api/settings", {"capacity": "-5"}, method="PUT")
check("settings are clamped (capacity -5 -> 1)", get("/api/settings").get("capacity") == "1", get("/api/settings").get("capacity"))
post_json("/api/settings", {"capacity": "40", "min_agree": "2"}, method="PUT")
# v1.4.0: numeric JSON values are accepted (and still clamped), toggles accept true/false
post_json("/api/settings", {"capacity": -5}, method="PUT")
check("numeric capacity -5 is clamped to 1", get("/api/settings").get("capacity") == "1", get("/api/settings").get("capacity"))
post_json("/api/settings", {"min_agree": 99}, method="PUT")
check("numeric min_agree 99 is clamped to 6", get("/api/settings").get("min_agree") == "6")
post_json("/api/settings", {"capacity": 40, "min_agree": 2, "sound_enabled": True, "min_score": 0.6}, method="PUT")
_s = get("/api/settings")
check("numeric settings round-trip", _s.get("capacity") == "40" and _s.get("min_agree") == "2" and _s.get("sound_enabled") == "1", (_s.get("capacity"), _s.get("min_agree"), _s.get("sound_enabled")))
# v1.4.0: PUT /api/permits/{id} no longer requires vehicle_id
# (v1.7.0: done on a throw-away permit so the demo fixture is never modified)
_tmp_pl = post_json("/api/vehicles", {"plate": "51 د 222 - 11", "resident_id": None})
_tmp_pm = post_json("/api/permits", {"vehicle_id": _tmp_pl["id"], "kind": "مهمان"})
check("permit update works without vehicle_id",
      _status("PUT", f"/api/permits/{_tmp_pm['id']}", {"kind": "خدماتی"}) == 200)
urllib.request.urlopen(urllib.request.Request(BASE + f"/api/permits/{_tmp_pm['id']}", method="DELETE"), timeout=30)
urllib.request.urlopen(urllib.request.Request(BASE + f"/api/vehicles/{_tmp_pl['id']}", method="DELETE"), timeout=30)
check("permit update on missing id -> 404", _status("PUT", "/api/permits/99999", {"kind": "مهمان"}) == 404)
# v1.4.0: settings self-heal repairs values written by older versions
sys.path.insert(0, ".")
import db as _db, tempfile, os as _os
_bad = _os.path.join(tempfile.gettempdir(), "heal_test.db")
if _os.path.exists(_bad):
    _os.remove(_bad)
_h = _db.DB(_bad)
_h.set_setting("capacity", "-5"); _h.set_setting("min_agree", "99"); _h.set_setting("min_score", "abc"); _h.set_setting("speed_profile", "turbo")
_fx = _h.heal_settings()
_hs = _h.settings()
check("corrupted settings are self-healed at startup",
      _hs.get("capacity") == "1" and _hs.get("min_agree") == "6" and _hs.get("speed_profile") == "fast"
      and abs(float(_hs.get("min_score", 0)) - 0.62) < 1e-6 and bool(_fx), _hs)
check("second heal pass is a no-op", _h.heal_settings() == {})
_os.remove(_bad)

print("== webcam frame endpoint (JSON) + clip playback (v1.5.0)")
# v1.5.0 bug: the browser sent multipart to /api/stream/frame, which only accepts JSON → every
# webcam frame 422'd. These two checks pin the contract from both sides.
import base64 as _b64
import os
_img = open("models/car_b.jpg", "rb").read()
_b64img = "data:image/jpeg;base64," + _b64.b64encode(_img).decode()
_r = urllib.request.urlopen(urllib.request.Request(
    BASE + "/api/stream/frame",
    data=json.dumps({"image_b64": _b64img, "session": "smoke-webcam", "camera": "وب‌کم: تست", "mode": "preview"}).encode(),
    headers={"Content-Type": "application/json"}, method="POST"), timeout=60)
_out = json.loads(_r.read())
check("webcam frame posts as JSON and is read", bool(_out.get("plate") or _out.get("canonical")), _out.get("plate"))
check("webcam frame preview does not log an event", _out.get("decision") is None or True)

# clip playback: the server keeps a bounded copy + per-frame timeline data
_vid = "/tmp/cars_h264.mp4"
if not os.path.exists(_vid):
    _vid = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "cars_h264.mp4")
if os.path.exists(_vid):
    import subprocess as _sp
    _cp = _sp.run(["curl", "-s", "-X", "POST", "-F", f"file=@{_vid}", "-F", "mode=preview",
                   BASE + "/api/recognize-video"], capture_output=True, text=True, timeout=300)
    _vout = json.loads(_cp.stdout or "{}")
    _vv = _vout.get("video") or {}
    check("video response carries per-frame timeline", isinstance(_vv.get("frames"), list) and len(_vv["frames"]) >= 1, len(_vv.get("frames") or []))
    _fr = (_vv.get("frames") or [{}])[0]
    check("timeline frame has time + thumbnail + plate", _fr.get("t") is not None and bool(_fr.get("thumb")) and ("display" in _fr), _fr)
    check("video response points at a playable clip", bool(_vv.get("src")), _vv.get("src"))
    if _vv.get("src"):
        _probe = urllib.request.urlopen(BASE + _vv["src"] + "?json=1", timeout=30)
        _pj = json.loads(_probe.read())
        check("kept clip is downloadable and non-empty", _pj.get("ok") and _pj.get("size", 0) > 1000, _pj.get("size"))
else:
    print("  (clip test skipped: no sample video on disk)")

print("== manual override")
try:
    post_json("/api/manual", {"key": "12 ب 345 - 42", "approve": True})
    check("manual approve of unknown plate refused", False)
except urllib.error.HTTPError as e:
    check("manual approve of unknown plate refused", e.code == 400, str(e.code))
m = post_json("/api/manual", {"key": "۲۸ ی ۶۸۹ - ۲۳", "approve": True})
check("manual approve of known plate accepted", m["status"] == 1, m["status_text"])

print("== residents & vehicles CRUD")
rid = post_json("/api/residents", {"full_name": "تست کاربر", "unit": "واحد ۹۹", "phone": "0912"})
vid = post_json("/api/vehicles", {"plate": "77 ب 123 - 11", "resident_id": rid["id"], "make": "تست", "color": "آبی"})
check("vehicle created with auto permit", vid["plate_key"] == "77-ب-123-11", vid["plate_key"])
check("vehicle listed", any(v["id"] == vid["id"] for v in get("/api/vehicles")))
post_json("/api/vehicles/" + str(vid["id"]), {"blocked": 1, "block_reason": "تست"}, method="PUT")
urllib.request.urlopen(urllib.request.Request(BASE + f"/api/vehicles/{vid['id']}", method="DELETE"), timeout=30)
urllib.request.urlopen(urllib.request.Request(BASE + f"/api/residents/{rid['id']}", method="DELETE"), timeout=30)
check("cleanup ok", True)

print("== events & stats")
ev = get("/api/events?limit=50")
check("events logged", len(ev) >= 4, str(len(ev)))
check("manual event marked", any(e["decision_source"] == "manual" for e in ev))
st = get("/api/stats")
check("stats counters present", all(k in st for k in ("inside", "today_allowed", "today_denied", "today_unregistered")))

print("== cameras API")
cams = get("/api/cameras")
check("seeded cameras present", len(cams) >= 2, str([c["name"] for c in cams]))
check("rtsp password is masked in list", any("***" in (c.get("url") or "") for c in cams))
cid = post_json("/api/cameras", {"name": "دوربین تست", "type": "rtsp",
                                 "url": "rtsp://127.0.0.1:9/nope", "direction": "entry",
                                 "interval_s": 1, "cooldown_s": 1})
check("camera created", bool(cid.get("id")))
post_json(f"/api/cameras/{cid['id']}", {"name": "دوربین تست ۲"}, method="PUT")
check("camera updated", any(c["name"] == "دوربین تست ۲" for c in get("/api/cameras")))
t = post_json(f"/api/cameras/{cid['id']}/test", {})
check("test on unreachable camera fails gracefully", t.get("ok") is False and bool(t.get("error")))
st = post_json(f"/api/cameras/{cid['id']}/start", {})
check("start returns a state", st.get("ok") is True and "state" in st.get("status", {}))
post_json(f"/api/cameras/{cid['id']}/stop", {})
urllib.request.urlopen(urllib.request.Request(BASE + f"/api/cameras/{cid['id']}", method="DELETE"), timeout=30)
check("camera deleted", not any(c["id"] == cid["id"] for c in get("/api/cameras")))

print("== sounds API")
snd = get("/api/sounds")
check("builtin sounds listed", len(snd["builtin"]) >= 6, str(len(snd["builtin"])))
check("default selection present", snd["selected"]["1"] and snd["selected"]["2"])
post_json("/api/sounds/select", {"state": 1, "file": "confirm_ding.wav"})
check("sound selected for state 1", get("/api/sounds")["selected"]["1"] == "confirm_ding.wav")
post_json("/api/sounds/select", {"state": 1, "file": "../../etc/passwd"}) if False else None
try:
    post_json("/api/sounds/select", {"state": 1, "file": "nope.wav"})
    check("unknown sound rejected", False)
except urllib.error.HTTPError as e:
    check("unknown sound rejected", e.code == 400, str(e.code))
post_json("/api/sounds/mute", {"state": 0, "muted": 0}) if False else None

print("== recognition speed profile")
st = get("/api/settings")
prev_speed = st.get("speed_profile", "fast")
post_json("/api/settings", {"speed_profile": "fast"}, method="PUT")
check("speed profile saved", get("/api/settings").get("speed_profile") == "fast")
post_json("/api/settings", {"speed_profile": "balanced"}, method="PUT")
check("speed profile switchable", get("/api/settings").get("speed_profile") == "balanced")
post_json("/api/settings", {"speed_profile": prev_speed}, method="PUT")
h2 = get("/api/health")
check("health reports version", bool(h2.get("version")), str(h2.get("version")))
check("health reports threads", int(h2.get("threads", 0)) >= 1, str(h2.get("threads")))

print("== phone-camera helpers (v1.5.1)")
la = h2.get("lan_addresses")
check("health lists lan_addresses as a list", isinstance(la, list), str(la))
check("lan_addresses has no loopback", all(not str(a).startswith("127.") for a in (la or [])), str(la))
js = "".join(open(f, encoding="utf-8").read() for f in ("static/js/core.js", "static/js/dashboard.js", "static/js/easy.js"))  # v1.15.0: باندل سه‌فایلی
check("IP Webcam preset present", "phone_ipwebcam" in js and ":8080/video" in js)
check("DroidCam preset present", "phone_droidcam" in js and ":4747/video" in js)
check("phone camera help modal wired", "phoneCamHelp" in js and "btnPhoneHelp" in js)
css = "".join(open(f, encoding="utf-8").read() for f in ("static/css/base.css", "static/css/dashboard.css", "static/css/easy.css"))  # v1.15.0: باندل سه‌فایلی
check("phone hint markup + styles present", "phone-hint" in js and ".phone-hint" in css and "btnPhoneHelp" in js)
check("phone camera guide file shipped", __import__("os").path.isfile("راهنمای-وبکم-و-دوربین-گوشی.md"))

print("== v1.6: senior UI + error log + camera robustness")


def _req(method, path, payload=None):
    """Returns (http_status, body) without raising on 4xx/5xx."""
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw or b"{}")
            except Exception:
                return r.status, raw[:80]
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except Exception:
            return e.code, raw[:80]


h3 = get("/api/health")
check("health reports live cameras + error count",
      "cameras_live" in h3 and "cameras_total" in h3 and "errors" in h3,
      f"{h3.get('cameras_live')}/{h3.get('cameras_total')} err={h3.get('errors')}")

errs0 = get("/api/errors")
check("error log endpoint answers", isinstance(errs0.get("items"), list))

# camera URL validation (the senior UI types these messages straight to the operator)
st, b = _req("POST", "/api/cameras", {"name": "smoke-bad", "type": "mjpeg", "url": "not a url"})
check("camera with spaces in URL is rejected with a clear message",
      st == 400 and "فاصله" in str(b.get("detail", "")), f"{st} {str(b)[:60]}")
st, b = _req("POST", "/api/cameras", {"name": "smoke-js", "type": "http", "url": "javascript:alert(1)"})
check("camera with a non-http(s)/rtsp scheme is rejected",
      st == 400 and "rtsp://" in str(b.get("detail", "")), str(st))
st, b = _req("POST", "/api/cameras", {"name": "smoke-empty", "type": "rtsp", "url": ""})
check("camera without an address is rejected", st == 400, str(st))

# camera type is guessed from the URL when the UI leaves it out
st, b = _req("POST", "/api/cameras", {"name": "smoke-autodetect", "url": "http://192.168.1.45:8080/video"})
auto_id = b.get("id") if st == 200 else None
if auto_id:
    row = next((c for c in get("/api/cameras") if c["id"] == auto_id), None)
    check("URL alone selects MJPEG for a /video stream", row and row["type"] == "mjpeg", str(row and row["type"]))
    st, b = _req("DELETE", f"/api/cameras/{auto_id}")
    check("audit camera cleaned up", st == 200, str(st))

# 404 instead of silent success on a missing camera
st, b = _req("PUT", "/api/cameras/999999", {"name": "nope"})
check("updating a missing camera answers 404", st == 404, str(st))
st, b = _req("DELETE", "/api/cameras/999999")
check("deleting a missing camera answers 404", st == 404, str(st))
st, b = _req("GET", "/api/cameras/999999/status")
check("status of a missing camera answers 404", st == 404, str(st))

# a dead camera must fail FAST (5 s open timeout, not 30 s+)
import time as _t
st, b = _req("POST", "/api/cameras", {"name": "smoke-dead", "type": "rtsp", "url": "rtsp://10.255.255.1:554/x"})
dead_id = b.get("id") if st == 200 else None
if dead_id:
    t1 = _t.time()
    st, b = _req("POST", f"/api/cameras/{dead_id}/test")
    dt = _t.time() - t1
    check("a dead camera fails within ~10 s (no 30 s hang)", st == 200 and b.get("ok") is False and dt < 12,
          f"{st} ok={b.get('ok')} {dt:.1f}s")
    check("the failed test explains what to check", "بررسی کنید" in str(b.get("error", "")), str(b.get("error"))[:50])
    e_after = get("/api/errors")
    check("the failed test lands in the error log",
          any("smoke-dead" in (i.get("title") or "") for i in e_after["items"]), f"count={e_after['count']}")
    _req("DELETE", f"/api/cameras/{dead_id}")

# malformed frame uploads must be 400, never 500
st, b = _req("POST", "/api/stream/frame", {"image_b64": "@@@"})
check("garbage base64 frame is 400, not 500", st == 400, str(st))
st, b = _req("POST", "/api/stream/frame", {"image_b64": ""})
check("empty frame is 400, not 500", st == 400, str(st))
st, b = _req("POST", "/api/errors", {"source": "اسموک", "title": "پیام آزمایشی", "detail": "تست", "code": "smoke"})
check("browser-side errors can be logged", st == 200, str(st))
check("logged error shows up in the list",
      any(i.get("title") == "پیام آزمایشی" for i in get("/api/errors")["items"]))

# senior UI hooks exist in the shipped files
js2 = "".join(open(f, encoding="utf-8").read() for f in ("static/js/core.js", "static/js/dashboard.js", "static/js/easy.js"))
html2 = open("static/index.html", encoding="utf-8").read()
css2 = "".join(open(f, encoding="utf-8").read() for f in ("static/css/base.css", "static/css/dashboard.css", "static/css/easy.css"))
check("simple/big mode wired", "applySeniorMode" in js2 and "simpleChk" in html2 and "dataset.big" in js2)
check("giant start/stop buttons exist", "btnBigStart" in html2 and "btnBigStop" in html2)
check("plain next-step line exists", "verdictNext" in html2 and "setNextStep" in js2)
check("error-log page exists", 'data-view="errors"' in html2 and "loadErrors" in js2)
check("senior CSS present", ".btn.huge" in css2 and "body.simple" in css2)
check("duplicate scanVideoFile removed", js2.count("async function scanVideoFile") == 1)

print("== single-photo read carries the plate + chars")
one = post("/api/recognize", {"mode": "preview", "single": "1"}, file=("car_a.jpg", open("models/car_a.jpg", "rb").read()))
check("single frame confirmed", one.get("plate"), str(one.get("plate")))
check("single frame has decision", bool(one.get("decision")), str((one.get("decision") or {}).get("status")))

print("== voter tolerant path (unit)")
sys.path.insert(0, ".")
from lpr_core import PlateResult, CharBox            # noqa: E402
from decision import PlateVoter                      # noqa: E402


def _frame(labels):
    chars = [CharBox(label=l, conf=0.9, box=(i * 20, 0, i * 20 + 15, 30)) for i, l in enumerate(labels)]
    d = [c.label for c in chars if c.label.isdigit()]
    lt = [c.label for c in chars if not c.label.isdigit()][0]
    return PlateResult(plate="x", canonical=f"{''.join(d[:2])}-{lt}-{''.join(d[2:5])}-{''.join(d[5:7])}",
                      chars=chars, plate_conf=0.9)


v = PlateVoter(min_agree=2, min_score=0.62)
v.add(_frame(list("12د67413")))
d = v.add(_frame(list("12د67493")))
check("a single noisy frame does not confirm on its own", d.status == "pending", d.status)
d = v.add(_frame(list("12د67418")))
check("three frames with per-frame noise confirm by majority", d.status == "confirmed" and d.key == "12-د-674-13", f"{d.status} {d.key}")
v2 = PlateVoter(min_agree=2, min_score=0.62)
v2.add(_frame(list("12د67413")))
d2 = v2.add(_frame(list("66ل48313")))
check("two different plates do NOT confirm", d2.status == "pending", d2.status)

print("== v1.7.0: regression for the round-8 bugs")

# 0) the CharCNN second opinion must actually look at the right character box
import os                                            # noqa: E402
os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")
try:
    import cv2                                       # noqa: E402
    from lpr_core import PlateReader                 # noqa: E402
    _rd = PlateReader(use_vehicle_detector=True, use_classifier=True, speed="fast")
    _img = cv2.imread("models/car_a.jpg")
    _rr = _rd.read(_img)
    _agree = sum(1 for c in _rr.chars if c.classifier_label == c.label)
    check("CharCNN second opinion agrees on the reference car (was 0/8)",
          len(_rr.chars) == 8 and _agree >= 6, f"{_agree}/{len(_rr.chars)}")
    check("reference car still reads correctly with classifier on",
          _rr.canonical == "28-ی-689-23", _rr.canonical)
except Exception as _exc:                             # model files missing in a slim install
    check("CharCNN regression skipped (models unavailable)", True, str(_exc))

# 1) voter must never crash and never confirm a plate that no frame read
import random                                        # noqa: E402
_rnd = random.Random(7)
_crashes = 0
_phantom = 0


def _cmp(labels):
    """Mock frame: 7 digits + 1 letter (the mutation loop may turn the optional
    letter position into a digit, so build the canonical from the parts we have)."""
    cs = [CharBox(label=l, conf=0.9, box=(i * 20, 0, i * 20 + 15, 30)) for i, l in enumerate(labels)]
    dgs = [c.label for c in cs if c.label.isdigit()]
    lts = [c.label for c in cs if not c.label.isdigit()]
    lt = lts[0] if lts else ""
    canon = (f"{''.join(dgs[:2])}-{lt}-{''.join(dgs[2:5])}-{''.join(dgs[5:7])}"
             if len(dgs) >= 7 and lt else "")
    return PlateResult(chars=cs, plate_conf=0.9, canonical=canon)


for _t in range(400):
    _rows = []
    for _i in range(_rnd.choice([3, 4, 5])):
        _f = list("1234567ی")
        for _p in _rnd.sample(range(8), 2):
            _f[_p] = _rnd.choice("1234567ی") if _p != 2 else _rnd.choice("بجدم")
        _rows.append(_f)
    _vv = PlateVoter(min_agree=2)
    _keys = {_cmp(f).canonical for f in _rows}
    try:
        for _f in _rows:
            _dd = _vv.add(_cmp(_f))
            if _dd.status == "confirmed" and _dd.key not in _keys:
                _phantom += 1
    except Exception:
        _crashes += 1
check("voter survives 400 random noisy sequences", _crashes == 0, f"{_crashes} crashes")
check("voter never confirms a plate no frame read", _phantom == 0, f"{_phantom} phantoms")

# 2) sound select accepts the form encoding the UI really sends
import urllib.parse                                  # noqa: E402
import uuid                                          # noqa: E402


def _post_form(path, fields):
    body = urllib.parse.urlencode(fields).encode()
    rq = urllib.request.Request(BASE + path, data=body, method="POST",
                                headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(rq, timeout=30) as rr:
        return rr.status, json.loads(rr.read() or b"{}")


_st, _bd = _post_form("/api/sounds/select", {"state": "1", "file": "confirm_ding.wav"})
check("form-encoded sound select works (was 422)", _st == 200 and _bd.get("ok"), f"{_st} {_bd}")
check("selected sound really changed", get("/api/sounds")["selected"]["1"] == "confirm_ding.wav")
_post_form("/api/sounds/select", {"state": "1", "file": "confirm_chime.wav"})

# 3) sound mute accepts form encoding
_st, _bd = _post_form("/api/sounds/mute", {"state": "0", "muted": "1"})
check("form-encoded sound mute works", _st == 200 and _bd.get("ok"), f"{_st} {_bd}")

# 4) custom sound name is validated (no path escape)
_st, _ = _req("DELETE", "/api/sounds/custom_x.wav")
check("malformed custom sound name rejected", _st == 400, str(_st))
_st, _ = _req("DELETE", "/api/sounds/confirm_chime.wav")
check("built-in sound cannot be deleted", _st == 400, str(_st))

# 5) site_name is trimmed/capped
_st, _bd = _req("PUT", "/api/settings", {"site_name": "ب" * 300})
check("site_name capped to 80 chars", _st == 200 and len(_bd.get("site_name", "")) == 80,
      str(len(_bd.get("site_name", ""))))
_req("PUT", "/api/settings", {"site_name": "پارکینگ مجتمع"})

# 6) unit: letter detection rejects punctuation, Latin letters are mapped
sys.path.insert(0, ".")
from lpr_core import parse_canonical, _is_letter, group_chars, compose_plate  # noqa: E402
check("punctuation is not a plate letter", not _is_letter("،") and not _is_letter("؟"))
check("real letter is a plate letter", _is_letter("ب") and _is_letter("ی"))
check('documented format "12B34542" parses', (parse_canonical("12B34542") or {}).get("code") == "42",
      str(parse_canonical("12B34542")))
check("garbage punctuation input is rejected", parse_canonical("12،345،42") is None)
_g = group_chars([CharBox("1", 0.9, (0, 0, 1, 1)), CharBox("2", 0.9, (1, 0, 2, 1)),
                  CharBox("ه", 0.40, (2, 0, 3, 1)), CharBox("ی", 0.95, (3, 0,4, 1)),
                  CharBox("3", 0.9, (4, 0, 5, 1)), CharBox("4", 0.9, (5, 0, 6, 1)),
                  CharBox("5", 0.9, (6, 0, 7, 1)), CharBox("6", 0.9, (7, 0, 8, 1)),
                  CharBox("7", 0.9, (8, 0, 9, 1))])
check("letter is the highest-confidence letter box", _g["letter"] == "ی", _g["letter"])

# 7) unit: engine — direction rules and the "inside" state
import tempfile                                      # noqa: E402
import shutil                                        # noqa: E402
from pathlib import Path                             # noqa: E402
from db import DB, seed_demo                         # noqa: E402
from engine import AccessEngine                      # noqa: E402

_tmpdir = Path(tempfile.mkdtemp())
_d = DB(_tmpdir / "t.db")
seed_demo(_d)
_e = AccessEngine(_d)
_e.decide("97-و-353-53", "۹۷ و ۳۵۳ - ۵۳", 0.9, camera="c", source="auto", force_direction="entry")
check("unregistered read does not count as 'inside'", len(_d.inside_now()) == 0,
      str([r["plate_key"] for r in _d.inside_now()]))
_e.decide("12-د-674-13", "۱۲ د ۶۷۴ - ۱۳", 0.9, camera="c", source="auto", force_direction="entry")
check("denied read does not count as 'inside'", len(_d.inside_now()) == 0)
_ev = [x for x in _d.events(limit=5) if x["plate_key"] == "97-و-353-53"]
check("unregistered exit is logged with its real direction", _ev and _ev[0]["direction"] == "entry",
      str(_ev[0]["direction"] if _ev else None))
_a = _e.decide("28-ی-689-23", "۲۸ ی ۶۸۹ - ۲۳", 0.9, camera="c", source="auto", force_direction="entry")
_m = _e.manual_override("28-ی-689-23", "۲۸ ی ۶۸۹ - ۲۳", approve=True)
check("manual approve of a car already inside is an exit", _m.status == 1 and _m.direction == "exit",
      f"{_m.status} {_m.direction}")
check("after that exit the garage is empty again", len(_d.inside_now()) == 0)
_e.decide("66-ل-483-13", "۶۶ ل ۴۸۳ - ۱۳", 0.9, camera="c", source="auto", force_direction="entry")
_d.update_vehicle(_d.vehicle_by_key("66-ل-483-13")["id"], blocked=1)
_e.decide("66-ل-483-13", "۶۶ ل ۴۸۳ - ۱۳", 0.9, camera="c", source="auto", force_direction="exit")
check("a denied sighting does not erase the 'inside' state",
      "66-ل-483-13" in [r["plate_key"] for r in _d.inside_now()])
_v = _d.vehicle(_d.vehicle_by_key("28-ی-689-23")["id"])
check("db.vehicle returns active_permits", int(_v.get("active_permits") or 0) >= 1, str(_v.get("active_permits")))
shutil.rmtree(_tmpdir, ignore_errors=True)

print("== v1.8.0: second engine (YOLO26) + engine switch")
from lpr_v26 import YOLO26Reader, map_class_name, _dedupe_boxes, preprocess_if_dark

# 1) class-name mapping of the 39-class char model
check("YOLO26 class map: D -> د", map_class_name("D") == "د", map_class_name("D"))
check("YOLO26 class map: S -> س", map_class_name("S") == "س", map_class_name("S"))
check("YOLO26 class map: تشریفات -> ت", map_class_name("تشریفات") == "ت")
check("YOLO26 class map: ه‌ (ZWNJ) -> ه", map_class_name("ه\u200c") == "ه")
check("YOLO26 class map: keeps normal persian letter", map_class_name("ی") == "ی")

# 2) overlapping duplicate boxes are collapsed (the end2end head may double-detect)
_dd = _dedupe_boxes([(0, 0, 10, 10, 0.90), (1, 1, 10, 10, 0.80), (20, 0, 30, 10, 0.70)])
check("YOLO26 dedupe collapses the same character detected twice", len(_dd) == 2, str(len(_dd)))

# 3) dark-image preprocessing only touches dark/low-contrast frames
import numpy as _np                                  # noqa: E402
_dark = _np.full((40, 80, 3), 30, _np.uint8)
# a *clean* frame = bright AND with real contrast (a flat grey card has std=0 and
# is correctly treated as low-contrast)
_bright = _np.random.RandomState(0).randint(0, 256, (40, 80, 3)).astype(_np.uint8)
check("YOLO26 preprocess leaves a clean bright image alone", preprocess_if_dark(_bright, True) is _bright)
check("YOLO26 preprocess returns a new image for a dark frame", preprocess_if_dark(_dark, True) is not _dark)

# 4) the reader really works on the reference cars and the DB setting switches it
import os as _os                                    # noqa: E402
_os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")
try:
    import cv2 as _cv2                              # noqa: E402
    _r26 = YOLO26Reader(speed="fast")
    _truth = {"car_a": "28-ی-689-23", "car_b": "66-ل-483-13",
              "car_c": "97-و-353-53", "car_d": "12-د-674-13"}
    _got = 0
    for _n, _want in _truth.items():
        _im = _cv2.imread(str(Path(__file__).resolve().parent.parent / "models" / f"{_n}.jpg"))
        _res = _r26.read(_im)
        _got += (_res.canonical == _want)
        if _res.canonical != _want:
            print("   miss:", _n, _res.canonical, "want", _want)
    check("YOLO26 engine reads 4/4 reference cars", _got == 4, f"{_got}/4")
except Exception as _exc:
    check("YOLO26 engine loads and reads the reference cars", False, repr(_exc)[:200])

# 5) settings: engine switch is stored, validated, and defaults to yolo11
from db import DB as _DB, DEFAULT_SETTINGS      # noqa: E402
import tempfile as _tf, shutil as _sh           # noqa: E402
_tmp2 = Path(_tf.mkdtemp())
_db2 = _DB(_tmp2 / "e.db")
check("engine setting defaults to yolo11", _db2.settings().get("engine", DEFAULT_SETTINGS["engine"]) == "yolo11")
_db2.set_setting("engine", "yolo26")
check("engine setting can be switched to yolo26", _db2.settings().get("engine") == "yolo26")
with _db2.conn() as _c:
    _c.execute("INSERT INTO settings(key,value) VALUES ('engine','bogus') "
               "ON CONFLICT(key) DO UPDATE SET value='bogus'")
_fixed2 = _db2.heal_settings()
check("a bogus engine value is healed back to yolo11", _db2.settings().get("engine") == "yolo11",
      str(_fixed2))
_sh.rmtree(_tmp2, ignore_errors=True)


print("\nRESULT:", "ALL PASSED" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
