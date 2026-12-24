#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DeviceScanner — برنامهٔ مستقل اسکن دستگاه‌های شبکه و پورت‌های USB/COM

یک برنامهٔ جدا از سامانهٔ تشخیص پلاک است و هیچ فایلی از آن را تغییر نمی‌دهد.
فقط کتابخانهٔ استاندارد پایتون استفاده می‌شود (نیازی به نصب هیچ بسته‌ای نیست).

چه کار می‌کند
------------
۱) شبکهٔ محلی را پیدا می‌کند (مثلاً 192.168.1.0/24) و دستگاه‌های زنده را می‌یابد
   (پینگ + کش ARP + تست اتصال TCP).
۲) روی هر دستگاه زنده، اثر انگشت می‌گیرد: پورت‌های باز، صفحهٔ وب (عنوان/سرور)،
   پروتکل ONVIF (استاندارد کشف دوربین‌ها) و RTSP؛ و نوع دستگاه را حدس می‌زند:
   دوربین/NVR داهوا، هایک‌ویژن، روتر، کامپیوتر و…
۳) اگر NVR داهوا پیدا شد و نام کاربری/رمز دادید (اختیاری، مثل ابزار IP Finder)،
   کانال‌های فعال پشت NVR را یکی‌یکی تست می‌کند و برای هر کانال آدرس آمادهٔ
   کپی در برنامهٔ تشخیص پلاک می‌سازد. رمز شما ذخیره نمی‌شود (مگر خودتان در
   گزارش با گزینهٔ embed به‌صورت لینک بخواهید).
۴) پورت‌های سریال و USB ویندوز را لیست می‌کند: COM1/COM5/COM6 و… با نام چیپ
   مبدل (CH340، FTDI، CP210x و…) و شناسهٔ سخت‌افزاری VID/PID — برای پیدا کردن
   مبدل USB راهبند. حالت فقط-خواندنی است: هیچ فرمانی ارسال نمی‌شود.
۵) گزارش سه‌تایی می‌سازد: متن ساده، صفحهٔ HTML فارسی و JSON؛
   و حالت پایش (watch) دارد که قطع/وصل دستگاه‌ها را خبر می‌دهد.

تغییرات نسخهٔ ۱.۱.۰
-------------------
• شمارش کانال‌های NVR موازی (۸ نخ) و پشتیبانی از فریمورهای با شماره‌گذاری صفرمبنای کانال.
• انتخاب بهترین نتیجهٔ وب بین چند پورت (برند/عنوان/سرور) + پشتیبانی از HTTPS پورت ۴۴۳.
• کشف سریع‌تر هاست (پورت‌های کمتر در مرحلهٔ اول) و تشخیص «فقط در کش ARP» به‌عنوان دستگاه خاموش احتمالی.
• اصلاح پرامپت رمز: یوزر پیش‌فرضِ داده‌شده حفظ می‌شود؛ برای هایک‌ویژن هم پرسیده می‌شود.
• جدول سازندهٔ MAC فقط موارد مطمئن؛ نام دستگاه سریال از کلید والد رجیستری هم خوانده می‌شود.
• خروجی کنسول UTF-8 مطمئن روی ویندوز و انتخاب آی‌پی کارت اصلی برای بازهٔ پیش‌فرض و ONVIF.

اجرا در ویندوز (دابل‌کلیک روی run-scanner.bat) یا:
    python device-scanner.py
    python device-scanner.py --network 192.168.1.0/24 --user admin --pass YOURPASS
    python device-scanner.py --watch 60

فقط روی شبکه‌ای اجرا کنید که مال خودتان است یا اجازه دارید آن را اسکن کنید.
اسکن عمداً ملایم طراحی شده (timeout کوتاه و سقف تعداد هاست) تا به دستگاه‌ها فشار نیاید.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import getpass
import hashlib
import html
import ipaddress
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VERSION = "1.1.0"

PROBE_PORTS = [80, 443, 554, 8000, 8080, 8554, 37777, 21, 22, 23, 53, 135, 445, 631, 9100, 8888, 10000]
HTTP_PORTS = [80, 443, 8080, 8000, 8888, 10000]
DISCOVERY_PORTS = [80, 443, 554, 37777, 8000, 8080]  # مرحلهٔ اولِ «زنده است؟» — سریع و سبک
DA_OPEN_PORT = 37777  # پورت اختصاصی سرویس داهوا

# نگاشت VID:PID -> نام چیپ مبدل USB به سریال (مشهورها)
KNOWN_CHIPS = {
    (0x1A86, 0x7523): "CH340 (WCH USB-Serial)",
    (0x1A86, 0x7522): "CH341 (WCH)",
    (0x1A86, 0x7521): "CH340 (WCH)",
    (0x1A86, 0x55D4): "CH9102 (WCH)",
    (0x1A86, 0x5523): "CH340 (WCH)",
    (0x0403, 0x6001): "FTDI FT232",
    (0x0403, 0x6010): "FTDI FT2232",
    (0x0403, 0x6014): "FTDI FT232H",
    (0x0403, 0x6015): "FTDI FT231X",
    (0x10C4, 0xEA60): "CP210x (Silicon Labs)",
    (0x10C4, 0xEA80): "CP210x (Silicon Labs)",
    (0x067B, 0x2303): "PL2303 (Prolific)",
    (0x2341, 0x0043): "Arduino Uno (CDC)",
    (0x2341, 0x0001): "Arduino (CDC)",
}

# پیشوند MAC -> سازنده (فقط موارد مطمئن و مشهور)
# فقط پیشوندهای مطمئن؛ سازندهٔ قطعی دستگاه از روی اثر انگشت سرویس‌ها مشخص می‌شود،
# نه از روی MAC. مورد نامطمئن عمداً در جدول نیست تا گزارش گمراه نکند.
MAC_VENDORS = {
    "00E04C": "Realtek",
    "080027": "VirtualBox",
    "005056": "VMware",
    "000C29": "VMware",
    "525400": "QEMU/KVM",
    "50C7BF": "TP-Link",
    "2C3A8A": "Dahua",
    "4419B6": "Hikvision",
}


def mac_vendor(mac):
    if not mac:
        return ""
    key = mac.replace(":", "").replace("-", "").upper()[:6]
    return MAC_VENDORS.get(key, "")


def now_local():
    return datetime.datetime.now().astimezone()


def say(msg=""):
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# شبکهٔ محلی و کشف هاست
# --------------------------------------------------------------------------- #
def local_ipv4s():
    ips = set()
    try:
        ips.update(a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except Exception:
        pass
    try:  # آی‌پی خروجی به اینترنت = آی‌پی کارت اصلی
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    ips.discard("127.0.0.1")
    return sorted(ips)


def primary_ip():
    """آی‌پی کارت اصلی (همان که ترافیک اینترنتی از آن می‌رود)؛ اگر نشد، اولین آی‌پی."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    ips = local_ipv4s()
    return ips[0] if ips else None


def primary_network():
    ip = primary_ip()
    if ip:
        try:
            return ipaddress.ip_network("%s/24" % ip, strict=False), ip
        except Exception:
            pass
    return ipaddress.ip_network("192.168.1.0/24"), None


def tcp_open(ip, port, timeout=0.35):
    try:
        with socket.create_connection((str(ip), int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def ping_one(ip, timeout_s=0.6):
    ip = str(ip)
    try:
        if sys.platform.startswith("win"):
            cmd = ["ping", "-n", "1", "-w", str(int(timeout_s * 1000)), ip]
        else:
            cmd = ["ping", "-c", "1", "-W", str(timeout_s), ip]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout_s + 3)
        out = (r.stdout or b"").decode("utf-8", "ignore").upper()
        return r.returncode == 0 and ("TTL=" in out or "TTL" in out)
    except Exception:
        return False


def parse_arp_output(text):
    """خروجی arp -a ویندوز و لینوکس -> {ip: mac} (هر خط: اولین IP و اولین MAC همان خط)"""
    out = {}
    ip_re = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
    mac_re = re.compile(r"[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}")
    for line in (text or "").splitlines():
        ipm = ip_re.search(line)
        macm = mac_re.search(line)
        if ipm and macm:
            out[ipm.group(0)] = macm.group(0).replace("-", ":").upper()
    return out


def arp_table():
    try:
        r = subprocess.run(["arp", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
        return parse_arp_output((r.stdout or b"").decode("utf-8", "ignore"))
    except Exception:
        return {}


def default_gateway():
    try:
        if sys.platform.startswith("win"):
            r = subprocess.run(["route", "print", "-4"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
            text = (r.stdout or b"").decode("utf-8", "ignore")
            for line in text.splitlines():
                p = line.split()
                if len(p) >= 3 and p[0] == "0.0.0.0" and p[1] == "0.0.0.0":
                    return p[2]
        else:
            r = subprocess.run(["ip", "route"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
            m = re.search(r"default via (\d+(?:\.\d+){3})", (r.stdout or b"").decode("utf-8", "ignore"))
            if m:
                return m.group(1)
    except Exception:
        pass
    return None


def discover_hosts(net, use_ping=True, timeout=0.35, workers=48):
    hosts = [str(h) for h in net.hosts()]
    alive = {}  # ip -> {"via": set()}
    lock = threading.Lock()

    def mark(ip, how):
        with lock:
            alive.setdefault(ip, {"via": set()})["via"].add(how)

    if use_ping:
        def _ping(ip):
            if ping_one(ip):
                mark(ip, "ping")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(_ping, hosts))

    probe_timeout = min(timeout, 0.3)
    def _probe(ip):
        for port in DISCOVERY_PORTS:
            if tcp_open(ip, port, probe_timeout):
                mark(ip, "tcp:%d" % port)
                return
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(_probe, hosts))

    arp = arp_table()  # بعد از پینگ/پروب، کش ARP پر شده و MACها را می‌دهد
    for ip in hosts:
        if ip in alive:
            alive[ip]["mac"] = arp.get(ip, "")
    for ip, mac in arp.items():
        try:
            if ipaddress.ip_address(ip) in net:
                alive.setdefault(ip, {"via": set()})
                alive[ip]["via"].add("arp-cache")
                alive[ip]["mac"] = mac
        except Exception:
            pass
    return alive


# --------------------------------------------------------------------------- #
# اثر انگشت دستگاه
# --------------------------------------------------------------------------- #
def port_scan(ip, ports, timeout=0.4):
    opened = []
    def _check(p):
        return p if tcp_open(ip, p, timeout) else None
    with ThreadPoolExecutor(max_workers=24) as ex:
        for r in ex.map(_check, ports):
            if r:
                opened.append(r)
    return sorted(opened)


def http_fingerprint(ip, port, timeout=2.0):
    # پورت ۴۴۳ = نسخهٔ امن وب دوربین‌ها؛ گواهی خودامضاست و فقط برای خواندن عنوان/سرور نادیده گرفته می‌شود.
    scheme = "https" if int(port) == 443 else "http"
    url = "%s://%s:%d/" % (scheme, ip, port)
    req = urllib.request.Request(url, headers={"User-Agent": "DeviceScanner/%s" % VERSION})
    try:
        handlers = [urllib.request.ProxyHandler({})]  # LAN مستقیم، بدون پراکسی
        if scheme == "https":
            handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
        opener = urllib.request.build_opener(*handlers)
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(12000).decode("utf-8", "ignore")
            server = resp.headers.get("Server", "") or ""
            status = resp.status
    except Exception as e:
        return {"port": port, "error": str(e)[:120]}
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    title = re.sub(r"\s+", " ", m.group(1)).strip()[:160] if m else ""
    low = (title + " " + server + " " + body[:4000]).lower()
    brand = ""
    for name, keys in (("Dahua", ["dahua"]), ("Hikvision", ["hikvision"]),
                       ("Axis", ["axis"]), ("Reolink", ["reolink"]),
                       ("TP-Link", ["tp-link", "tplink", "archer"]),
                       ("D-Link", ["d-link", "dlink"]), ("Uniview", ["uniview", "unv"]),
                       ("Netgear", ["netgear"]), ("Asus", ["asus", "rt-ac", "rt-ax"])):
        if any(k in low for k in keys):
            brand = name
            break
    return {"port": port, "status": status, "server": server, "title": title, "brand": brand}


def rtsp_options(ip, port=554, timeout=2.0):
    url = "rtsp://%s:%d/" % (ip, port)
    req = ("OPTIONS %s RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: DeviceScanner\r\n\r\n" % url).encode()
    try:
        with socket.create_connection((str(ip), int(port)), timeout=timeout) as s:
            s.sendall(req)
            data = s.recv(4096).decode("utf-8", "ignore")
    except Exception as e:
        return {"error": str(e)[:120]}
    headers = {}
    for line in data.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return {"status_line": data.splitlines()[0] if data else "",
            "server": headers.get("server", ""), "public": headers.get("public", "")}


ONVIF_PROBE = """<?xml version="1.0" encoding="UTF-8"?>
<Envelope xmlns="http://www.w3.org/2003/05/soap-envelope" xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
<Header><MessageID>uuid:{uuid}</MessageID><To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</To><Action>http://schemas.xmlsoap.org/ws/2004/08/addressing/action</Action></Header>
<Body><Probe><Types><dn:NetworkVideoTransmitter/></Types></Probe></Body>
</Envelope>"""


def _localname(tag):
    return tag.rsplit("}", 1)[-1]


def parse_onvif_response(xml_bytes):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml_bytes)
    xaddrs, types, scopes = [], [], ""
    for el in root.iter():
        ln = _localname(el.tag)
        if ln == "XAddrs" and el.text:
            xaddrs = el.text.split()
        elif ln == "Types" and el.text:
            types = el.text.split()
        elif ln == "Scopes" and el.text:
            scopes = el.text.strip()
    ip = urllib.parse.urlparse(xaddrs[0]).hostname if xaddrs else ""
    return {"ip": ip, "xaddrs": xaddrs, "types": types, "scopes": scopes[:300]}


def onvif_discover(seconds=4.0, local_ip=None, broadcast_ip=None):
    found = {}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except Exception:
            pass
        if local_ip:
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ip))
            except Exception:
                pass
        try:
            s.bind(("", 3702))
        except OSError:
            try:
                s.bind(("", 0))  # پورت ۳۷۰۲ اشغال است؟ روی پورت آزاد گوش می‌دهیم؛ جواب‌ها یونیکست برمی‌گردند
            except OSError:
                s.close()
                return found
        probe = ONVIF_PROBE.format(uuid=str(uuid.uuid4())).encode()
        s.sendto(probe, ("239.255.255.250", 3702))
        if broadcast_ip:  # پشتیبان: برادکست محلی برای دستگاه‌هایی که مولتی‌کست را نمی‌گیرند
            try:
                s.sendto(probe, (str(broadcast_ip), 3702))
            except OSError:
                pass
        s.settimeout(0.5)
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                data, addr = s.recvfrom(65536)
            except socket.timeout:
                continue
            except Exception:
                break
            try:
                info = parse_onvif_response(data)
            except Exception:
                continue
            ip = info.get("ip") or addr[0]
            info["from"] = addr[0]
            found[ip] = info
        s.close()
    except Exception:
        pass
    return found


def classify(sig):
    """sig: dict سیگنال‌ها -> (kind فارسی, brand, نشانه‌ها)"""
    signs = []
    ports = set(sig.get("ports", []))
    http = sig.get("http") or {}
    title = (http.get("title") or "").lower()
    server = (http.get("server") or "").lower()
    rtsp = sig.get("rtsp") or {}
    rtsp_server = (rtsp.get("server") or "").lower()
    brand = http.get("brand") or ""
    onvif = sig.get("onvif") or {}
    text_all = " ".join([title, server, rtsp_server, str(onvif.get("types", "")), str(onvif.get("scopes", ""))]).lower()
    for kw, name in (("dahua", "Dahua"), ("hikvision", "Hikvision"), ("axis", "Axis"),
                     ("reolink", "Reolink"), ("uniview", "Uniview"), ("tp-link", "TP-Link")):
        if kw in text_all and not brand:
            brand = name
    if DA_OPEN_PORT in ports:
        signs.append("پورت اختصاصی داهوا 37777 باز است")
        brand = brand or "Dahua"
    if 8000 in ports and not brand:
        signs.append("پورت ۸۰۰۰ باز است (در بعضی DVR/NVRها رایج است؛ به‌تنهایی برند را ثابت نمی‌کند)")
    if "dahua" in text_all:
        signs.append("صفحه/سرویس خود را داهوا معرفی می‌کند")
    if "hikvision" in text_all:
        signs.append("صفحه/سرویس خود را هایک‌ویژن معرفی می‌کند")
    if onvif:
        signs.append("به درخواست ONVIF جواب داده است")
    if rtsp.get("server") or rtsp.get("public"):
        signs.append("سرویس RTSP دارد")
    if sig.get("is_gateway"):
        signs.append("دروازهٔ پیش‌فرض شبکه است")
    if 9100 in ports or 631 in ports:
        signs.append("پورت چاپگر (9100/631) باز است")
    if {135, 445} <= ports:
        signs.append("نشانه‌های کامپیوتر ویندوزی (135/445)")

    if brand in ("Dahua", "Hikvision") and (onvif or rtsp.get("server") or DA_OPEN_PORT in ports):
        return ("دوربین / NVR", brand, signs)
    if brand in ("Dahua", "Hikvision", "Axis", "Reolink", "Uniview"):
        return ("دوربین / NVR", brand, signs)
    if onvif or rtsp.get("server"):
        return ("دوربین / دستگاه تصویری", brand or "نامشخص", signs)
    if sig.get("is_gateway") or brand in ("TP-Link", "D-Link", "Netgear", "Asus"):
        return ("روتر / دروازه شبکه", brand or "نامشخص", signs)
    if 9100 in ports or 631 in ports:
        return ("چاپگر", brand, signs)
    if {135, 445} <= ports:
        return ("کامپیوتر", brand, signs)
    if ports:
        return ("دستگاه شبکه", brand, signs)
    return ("نامشخص", brand, signs)


CAMERA_KINDS = ("دوربین / NVR", "دوربین / دستگاه تصویری")


def ready_links(brand, ip, channel, user, secret):
    """لینک‌های آماده برای هر کانال؛ secret یا رمز واقعی است یا PASSWORD (پیش‌فرض)."""
    cred = "%s:%s@" % (user, secret)
    links = []
    if brand == "Hikvision":
        main_ch = (channel - 1) * 100 + 101
        links.append(("RTSP اصلی", "rtsp://%s%s:554/Streaming/Channels/%d" % (cred, ip, main_ch)))
        links.append(("RTSP فرعی", "rtsp://%s%s:554/Streaming/Channels/%d" % (cred, ip, main_ch + 1)))
    elif brand == "Dahua":
        links.append(("RTSP فرعی (پیشنهادی)", "rtsp://%s%s:554/cam/realmonitor?channel=%d&subtype=1" % (cred, ip, channel)))
        links.append(("RTSP اصلی", "rtsp://%s%s:554/cam/realmonitor?channel=%d&subtype=0" % (cred, ip, channel)))
        links.append(("عکس (snapshot)", "http://%s%s/cgi-bin/snapshot.cgi?channel=%d" % (cred, ip, channel)))
        links.append(("ویدیو MJPEG در مرورگر", "http://%s%s/cgi-bin/mjpg/video.cgi?channel=%d&subtype=1" % (cred, ip, channel)))
    else:
        links.append(("RTSP (قالب عمومی)", "rtsp://%s%s:554/" % (cred, ip)))
        links.append(("RTSP کانال %d (داهوا)", "rtsp://%s%s:554/cam/realmonitor?channel=%d&subtype=1" % (cred, ip, channel)))
    return links


# --------------------------------------------------------------------------- #
# شمارش کانال‌های پشت NVR (فقط وقتی کاربر رمز می‌دهد)
# --------------------------------------------------------------------------- #
def _opener_with_auth(ip, port, user, password):
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, "http://%s:%d/" % (ip, port), user, password)
    pm.add_password(None, "http://%s/" % ip, user, password)
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPDigestAuthHandler(pm),
        urllib.request.HTTPBasicAuthHandler(pm))


def _dahua_snapshot_once(opener, ip, http_port, cgi_channel, timeout):
    url = "http://%s:%d/cgi-bin/snapshot.cgi?channel=%d" % (ip, http_port, cgi_channel)
    req = urllib.request.Request(url, headers={"User-Agent": "DeviceScanner/%s" % VERSION})
    try:
        with opener.open(req, timeout=timeout) as resp:
            head = resp.read(64)
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if resp.status == 200 and (ctype.startswith("image/") or head[:2] == b"\xff\xd8"):
                return True
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return "auth"
    except Exception:
        pass
    return False


def dahua_active_channels(ip, http_port, user, password, max_ch=32, timeout=1.6):
    """کانال‌های فعال را با snapshot.cgi تست می‌کند (موازی، حداکثر ۸ نخ).

    خروجی: (channels, auth_failed, offset)
      channels: [{"n": شمارهٔ RTSP, "cgi": شمارهٔ CGI}, ...]
      بعضی فریمورها شمارهٔ CGI را از صفر می‌دهند؛ اگر با شماره‌گذاری از یک چیزی
      پیدا نشد، از صفر هم امتحان می‌شود و offset=1 برمی‌گردد تا لینک RTSP درست ساخته شود.
    رمز اشتباه (401) جدا گزارش می‌شود و همان‌جا متوقف می‌شود.
    """
    opener = _opener_with_auth(ip, http_port, user, password)

    def scan(cgi_numbers):
        state = {"auth": False}

        def one(ch):
            if state["auth"]:
                return ch, False
            r = _dahua_snapshot_once(opener, ip, http_port, ch, timeout)
            if r == "auth":
                state["auth"] = True
                return ch, False
            return ch, r is True

        active = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            for ch, ok in ex.map(one, cgi_numbers):
                if ok:
                    active.append(ch)
        return sorted(active), state["auth"]

    active, auth_failed = scan(range(1, max_ch + 1))
    offset = 0
    if not active and not auth_failed:
        active0, auth_failed = scan(range(0, max_ch))
        if active0:
            active, offset = active0, 1
    channels = [{"n": c + offset, "cgi": c} for c in active]
    return channels, auth_failed, offset


def hikvision_channels(ip, http_port, user, password, timeout=2.0):
    opener = _opener_with_auth(ip, http_port, user, password)
    url = "http://%s:%d/ISAPI/System/Video/inputs/channels" % (ip, http_port)
    req = urllib.request.Request(url, headers={"User-Agent": "DeviceScanner/%s" % VERSION})
    with opener.open(req, timeout=timeout) as resp:
        data = resp.read(60000)
    import xml.etree.ElementTree as ET
    root = ET.fromstring(data)
    chans = []
    for el in root.iter():
        if _localname(el.tag) == "Channel":
            cid = el.get("id") or ""
            name = ""
            for sub in el.iter():
                if _localname(sub.tag) == "name" and sub.text:
                    name = sub.text.strip()
                    break
            if cid.isdigit():
                chans.append({"n": int(cid), "name": name})
    return chans


# --------------------------------------------------------------------------- #
# پورت‌های سریال و USB
# --------------------------------------------------------------------------- #
def chip_name(vid, pid):
    if vid is None:
        return ""
    return KNOWN_CHIPS.get((vid, pid), "")


def _vid_pid_from_path(path):
    m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", path or "", re.I)
    if m:
        return int(m.group(1), 16), int(m.group(2), 16)
    return None, None


def enumerate_serial_windows():
    import winreg
    records = {}  # COMx -> record

    def base_rec(com):
        return records.setdefault(com.upper(), {"com": com.upper(), "desc": "", "chip": "",
                                                "vid_pid": "", "instance": "", "via": ""})

    # ۱) نقشهٔ مستقیم COMها
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            i = 0
            while True:
                try:
                    name, data, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if re.fullmatch(r"COM\d+", name or ""):
                    rec = base_rec(name)
                    rec["via"] = str(data)
    except Exception:
        pass

    # ۲) قدم‌زدن در Enum\USB و Enum\FTDIBUS برای PortName و VID/PID و نام دستگاه
    def walk(key, path, depth, inherited_desc=""):
        if depth > 5:
            return
        # مقادیر همین کلید
        vals = {}
        try:
            i = 0
            while True:
                try:
                    n, v, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                vals[n] = v
        except Exception:
            pass
        def _clean(v):
            return v.lstrip("@").split(";")[-1].strip() if isinstance(v, str) else ""
        own_desc = _clean(vals.get("FriendlyName") or vals.get("DeviceDesc") or vals.get("Mfg") or "")
        effective_desc = own_desc or inherited_desc
        port = vals.get("PortName")
        if isinstance(port, str) and re.fullmatch(r"COM\d+", port or ""):
            rec = base_rec(port)
            vid, pid = _vid_pid_from_path(path)
            if effective_desc and not rec.get("desc"):
                rec["desc"] = effective_desc
            if vid is not None:
                rec["vid_pid"] = "%04X:%04X" % (vid, pid)
                rec["chip"] = chip_name(vid, pid)
                rec["instance"] = path
        # زیرکلیدها
        try:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(key, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(key, sub) as sk:
                        walk(sk, path + "\\" + sub, depth + 1, effective_desc)
                except Exception:
                    continue
        except Exception:
            pass

    for root_name in (r"SYSTEM\CurrentControlSet\Enum\USB", r"SYSTEM\CurrentControlSet\Enum\FTDIBUS"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_name) as k:
                walk(k, root_name, 0)
        except Exception:
            continue
    return sorted(records.values(), key=lambda r: int(r["com"][3:]) if r["com"][3:].isdigit() else 999)


def enumerate_usb_summary_windows(limit=80):
    """خلاصهٔ دستگاه‌های USB (نام + VID/PID) از رجیستری — حداکثر limit مورد."""
    import winreg
    out, seen = [], set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB") as root:
            i = 0
            while len(out) < limit:
                try:
                    vidkey = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                vid, pid = _vid_pid_from_path(vidkey)
                if vid is None:
                    continue
                try:
                    with winreg.OpenKey(root, vidkey) as vk:
                        j = 0
                        while len(out) < limit:
                            try:
                                inst = winreg.EnumKey(vk, j)
                            except OSError:
                                break
                            j += 1
                            full = vidkey + "\\" + inst
                            if full in seen:
                                continue
                            seen.add(full)
                            desc = ""
                            try:
                                with winreg.OpenKey(vk, inst) as ik:
                                    for vn in ("FriendlyName", "DeviceDesc", "Mfg"):
                                        try:
                                            v = winreg.QueryValueEx(ik, vn)[0]
                                            if isinstance(v, str) and v.strip():
                                                desc = v.lstrip("@").split(";")[-1].strip()
                                                break
                                        except OSError:
                                            continue
                            except Exception:
                                pass
                            out.append({"vid_pid": "%04X:%04X" % (vid, pid), "chip": chip_name(vid, pid), "desc": desc})
                            if len(out) >= limit:
                                break
                except Exception:
                    continue
    except Exception:
        pass
    return out


def enumerate_serial_linux():
    recs = []
    for pat, label in (("/dev/ttyUSB*", "USB-Serial"), ("/dev/ttyACM*", "USB-CDC")):
        for p in sorted(Path("/").glob(pat.lstrip("/"))):
            recs.append({"com": str(p), "desc": label, "chip": "", "vid_pid": "", "instance": "", "via": ""})
    byid = Path("/dev/serial/by-id")
    if byid.is_dir():
        for link in sorted(byid.iterdir()):
            try:
                target = str(link.resolve())
            except Exception:
                continue
            for r in recs:
                if target.endswith("/" + Path(r["com"]).name):
                    r["desc"] = link.name
    return recs


def enumerate_serial():
    if sys.platform.startswith("win"):
        return enumerate_serial_windows()
    return enumerate_serial_linux()


def enumerate_usb_summary():
    if sys.platform.startswith("win"):
        return enumerate_usb_summary_windows()
    return []


def serial_open_test(com):
    """فقط باز و بسته می‌کند؛ هیچ داده‌ای نمی‌فرستد. خالی بودن پورت را چک می‌کند."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            GENERIC_RW = 0xC0000000
            handle = kernel32.CreateFileW("\\\\.\\" + com, GENERIC_RW, 0, None, 3, 0, None)
            INVALID = ctypes.c_void_p(-1).value
            if handle and handle != INVALID:
                kernel32.CloseHandle(handle)
                return "آزاد است (برنامهٔ دیگری بازش نکرده)"
            err = ctypes.get_last_error()
            if err == 5:
                return "اشغال است (احتمالاً برنامه/سرویس دیگری بازش کرده)"
            if err in (2, 1167):
                return "یافت نشد (ممکن است دستگاه جدا شده باشد)"
            return "خطای ویندوز %d" % err
        except Exception as e:
            return "تست ممکن نشد: %s" % e
    try:
        fd = os.open(com, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        os.close(fd)
        return "آزاد است (برنامهٔ دیگری بازش نکرده)"
    except OSError as e:
        if e.errno == 16:
            return "اشغال است (احتمالاً برنامهٔ دیگری بازش کرده)"
        return "تست ممکن نشد: %s" % e


# --------------------------------------------------------------------------- #
# گزارش‌ها
# --------------------------------------------------------------------------- #
def build_result(args, net, devices, serials, usb_summary, gateway):
    return {
        "tool": "DeviceScanner",
        "version": VERSION,
        "generated_at": now_local().isoformat(timespec="seconds"),
        "host": {
            "hostname": socket.gethostname(),
            "ips": local_ipv4s(),
            "os": platform.platform(),
        },
        "network": str(net),
        "gateway": gateway,
        "devices": devices,
        "serial_ports": serials,
        "usb_summary": usb_summary,
    }


def device_link_groups(dev, user, secret):
    """لینک‌های آماده به‌صورت ساخت‌یافته: [(عنوان گروه|None, [(برچسب, url), ...]), ...]"""
    brand = dev.get("brand", "")
    ip = dev["ip"]
    groups = []
    chans = dev.get("channels") or []
    if chans:
        for ch in chans:
            n = ch["n"] if isinstance(ch, dict) else ch
            groups.append(("کانال %d" % n, ready_links(brand, ip, n, user, secret)))
    elif dev.get("kind") in CAMERA_KINDS:
        groups.append((None, ready_links(brand, ip, 1, user, secret)))
    return groups


def device_links_text(dev, user, secret):
    lines = []
    for title, links in device_link_groups(dev, user, secret):
        if title:
            lines.append("  %s:" % title)
        indent = "    " if title else "  "
        for label, url in links:
            lines.append("%s%-24s %s" % (indent, label + ":", url))
    return lines


def render_txt(result, user, secret_for_links):
    L = []
    L.append("=== DeviceScanner v%s — %s ===" % (VERSION, result["generated_at"]))
    L.append("شبکه/رایانه: %s | %s" % (", ".join(result["host"]["ips"]), result["host"]["hostname"]))
    L.append("بازهٔ اسکن‌شده: %s | دروازه: %s" % (result["network"], result["gateway"] or "-"))
    L.append("")
    L.append("[دستگاه‌های شبکه] (%d مورد)" % len(result["devices"]))
    for d in result["devices"]:
        L.append("- %s  %s" % (d["ip"], d.get("mac") or ""))
        L.append("    نوع: %s | برند احتمالی: %s | وضعیت: %s" % (d.get("kind"), d.get("brand") or "-", "زنده"))
        if d.get("vendor_mac"):
            L.append("    سازنده از روی MAC: %s" % d["vendor_mac"])
        if d.get("open_ports"):
            L.append("    پورت‌های باز: %s" % ", ".join(str(p) for p in d["open_ports"]))
        h = d.get("http") or {}
        if h.get("title") or h.get("server"):
            L.append("    وب: %s | Server: %s" % (h.get("title") or "-", h.get("server") or "-"))
        if d.get("signs"):
            L.append("    نشانه‌ها: %s" % "؛ ".join(d["signs"]))
        if d.get("channels_note"):
            L.append("    %s" % d["channels_note"])
        L.extend(device_links_text(d, user, secret_for_links))
    L.append("")
    L.append("[پورت‌های USB / سریال] (%d مورد)" % len(result["serial_ports"]))
    for s in result["serial_ports"]:
        parts = [s["com"]]
        if s.get("desc"):
            parts.append(s["desc"])
        if s.get("vid_pid"):
            parts.append("VID/PID %s" % s["vid_pid"])
        if s.get("chip"):
            parts.append("چیپ: %s" % s["chip"])
        L.append("- " + " | ".join(parts))
        if s.get("open_test"):
            L.append("    تست باز بودن: %s" % s["open_test"])
        if s.get("barrier_candidate"):
            L.append("    *** کاندیدای مبدل سریال راهبند — برای تشخیص قطعی: کابل USB راهبند را یک بار جدا کنید و دوباره اسکن بگیرید؛ پورتی که ناپدید شد همان راهبند است.")
    if result.get("usb_summary"):
        L.append("")
        L.append("[خلاصهٔ USB] (%d مورد)" % len(result["usb_summary"]))
        for u in result["usb_summary"][:40]:
            L.append("- %s %s %s" % (u["vid_pid"], u.get("chip") or "", u.get("desc") or ""))
    return "\n".join(L) + "\n"


def render_html(result, user, secret_for_links):
    def e(x):
        return html.escape(str(x or ""))
    rows = []
    for d in result["devices"]:
        parts = []
        for gtitle, glinks in device_link_groups(d, user, secret_for_links):
            if gtitle:
                parts.append("<b>%s</b>" % e(gtitle))
            for lbl, url in glinks:
                parts.append("%s<br><code dir='ltr'>%s</code>" % (e(lbl), e(url)))
        links = "<br>".join(parts)
        rows.append(
            "<tr><td dir='ltr'>%s</td><td>%s<br><small dir='ltr'>%s</small></td><td>%s / %s</td>"
            "<td dir='ltr'>%s</td><td>%s</td><td>%s</td></tr>" % (
                e(d["ip"]), e(d.get("mac") or "-"), e(d.get("vendor_mac") or ""),
                e(d.get("kind")), e(d.get("brand") or "-"),
                ", ".join(str(p) for p in d.get("open_ports") or []),
                e("؛ ".join(d.get("signs") or [])), links or "-"))
    srows = []
    for s in result["serial_ports"]:
        srows.append("<tr><td dir='ltr'>%s</td><td>%s</td><td dir='ltr'>%s</td><td>%s%s</td><td>%s</td></tr>" % (
            e(s["com"]), e(s.get("desc") or "-"), e(s.get("vid_pid") or "-"),
            e(s.get("chip") or ""),
            " <b>(کاندیدای راهبند)</b>" if s.get("barrier_candidate") else "",
            e(s.get("open_test") or "-")))
    doc = """<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش اسکن دستگاه‌ها</title>
<style>body{font-family:Tahoma,sans-serif;background:#f4f6f8;color:#1c2733;margin:24px}
h1{font-size:20px} h2{font-size:16px;margin-top:28px}
table{border-collapse:collapse;background:#fff;width:100%%;font-size:13px}
th,td{border:1px solid #d5dce3;padding:7px 9px;vertical-align:top;text-align:right}
th{background:#e9eef3} code{font-family:Consolas,monospace;font-size:11px;direction:ltr;unicode-bidi:embed}
.meta{color:#5a6b7a;font-size:12px}</style></head><body>
<h1>گزارش اسکن دستگاه‌ها — DeviceScanner v%s</h1>
<p class="meta">زمان: %s | شبکه: <span dir="ltr">%s</span> | رایانه: %s (%s) | دروازه: <span dir="ltr">%s</span></p>
<h2>دستگاه‌های شبکه (%d)</h2>
<table><tr><th>IP</th><th>MAC</th><th>نوع / برند</th><th>پورت‌های باز</th><th>نشانه‌ها</th><th>لینک‌های آماده</th></tr>
%s</table>
<h2>پورت‌های USB / سریال (%d)</h2>
<table><tr><th>پورت</th><th>نام دستگاه</th><th>VID/PID</th><th>چیپ</th><th>تست باز بودن</th></tr>
%s</table>
</body></html>""" % (
        VERSION, e(result["generated_at"]), e(result["network"]),
        e(result["host"]["hostname"]), e(", ".join(result["host"]["ips"])),
        e(result["gateway"] or "-"), len(result["devices"]), "".join(rows),
        len(result["serial_ports"]), "".join(srows))
    return doc


def write_reports(result, out_dir, user, secret_for_links):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "scan-report.txt").write_text(render_txt(result, user, secret_for_links), encoding="utf-8-sig")
    (out_dir / "scan-report.html").write_text(render_html(result, user, secret_for_links), encoding="utf-8")
    (out_dir / "scan-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_dir


# --------------------------------------------------------------------------- #
# پایش دوره‌ای (watch)
# --------------------------------------------------------------------------- #
def beep():
    try:
        if sys.platform.startswith("win"):
            import winsound
            winsound.Beep(880, 350)
        else:
            sys.stdout.write("\a")
            sys.stdout.flush()
    except Exception:
        pass


def watch_loop(args, devices, serials, out_dir):
    interval = max(2, int(args.watch or 0))
    targets = {}
    for d in devices:
        if d.get("kind") in CAMERA_KINDS or d.get("is_gateway"):
            targets[d["ip"]] = bool(d.get("open_ports"))
    com_set = set(s["com"] for s in serials)
    log_path = out_dir / "watch.log"
    say("\n[watch] پایش شروع شد (هر %d ثانیه) — Ctrl+C برای توقف. مسیر لاگ: %s" % (interval, log_path))
    try:
        while True:
            time.sleep(interval)
            stamp = now_local().strftime("%Y-%m-%d %H:%M:%S")
            changes = []
            for ip in list(targets):
                up = any(tcp_open(ip, p, 0.8) for p in PROBE_PORTS[:6])
                if up != targets[ip]:
                    targets[ip] = up
                    changes.append("دستگاه %s %s" % (ip, "وصل شد" if up else "قطع شد"))
            try:
                now_coms = set(s["com"] for s in enumerate_serial())
            except Exception:
                now_coms = com_set
            for c in sorted(now_coms - com_set):
                changes.append("پورت سریال %s ظاهر شد" % c)
            for c in sorted(com_set - now_coms):
                changes.append("پورت سریال %s ناپدید شد (اگر کابل راهبند را کشیدید، همین نشانهٔ راهبند است)" % c)
            com_set = now_coms
            for ch in changes:
                line = "[%s] هشدار: %s" % (stamp, ch)
                say(line)
                beep()
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            if not changes:
                say("[%s] watch: همهٔ دستگاه‌های پایش‌شده سر جایشان هستند." % stamp)
    except KeyboardInterrupt:
        say("\n[watch] متوقف شد.")


# --------------------------------------------------------------------------- #
# اصلی
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="DeviceScanner — scan LAN devices/cameras and USB/COM ports (standalone, stdlib only)")
    ap.add_argument("--network", help="بازهٔ اسکن، مثلاً 192.168.1.0/24 (پیش‌فرض: خودکار)")
    ap.add_argument("--user", help="نام کاربری NVR برای شمارش کانال‌ها (مثلاً admin)")
    ap.add_argument("--pass", dest="nvr_pass", help="رمز NVR (اگر داده نشود، در اجرای دستی پرسیده می‌شود)")
    ap.add_argument("--no-login", action="store_true", help="نپرسیدن رمز NVR")
    ap.add_argument("--channels", type=int, default=32, help="حداکثر کانال برای تست روی NVR (پیش‌فرض 32)")
    ap.add_argument("--timeout", type=float, default=0.35, help="مهلت اتصال هر پورت (ثانیه)")
    ap.add_argument("--no-ping", action="store_true", help="بدون پینگ (فقط تست TCP و ARP)")
    ap.add_argument("--no-onvif", action="store_true", help="بدون کشف ONVIF")
    ap.add_argument("--no-open-test", action="store_true", help="بدون تست بازکردن پورت سریال")
    ap.add_argument("--extra-ports", help="پورت‌های اضافه برای اسکن، مثلاً 18080,18081")
    ap.add_argument("--embed-pass", action="store_true", help="گنجاندن رمز واقعی در لینک‌های گزارش (پیش‌فرض: PASSWORD)")
    ap.add_argument("--out", help="پوشهٔ خروجی گزارش (پیش‌فرض: scan-reports/<زمان>)")
    ap.add_argument("--watch", type=int, default=0, help="پایش دوره‌ای هر این‌قدر ثانیه (0 = خاموش)")
    ap.add_argument("--force-large", action="store_true", help="اجازهٔ اسکن بازهٔ بزرگ‌تر از /22")
    args = ap.parse_args(argv)

    if sys.platform.startswith("win"):
        try:
            os.system("chcp 65001 >nul")
        except Exception:
            pass

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    say("DeviceScanner v%s" % VERSION)
    say("If Windows Firewall asks, click Allow.\n")

    # [1] کارت‌های شبکه
    say("[1/5] کارت‌های شبکه")
    my_ips = local_ipv4s()
    for ip in my_ips:
        say("  %s" % ip)
    if args.network:
        try:
            net = ipaddress.ip_network(args.network, strict=False)
        except Exception as e:
            say("آدرس شبکه نامعتبر است: %s" % e)
            return 2
    else:
        net, my_primary_ip = primary_network()
    if args.network:
        my_primary_ip = primary_ip()
    n_hosts = net.num_addresses - 2 if net.prefixlen < 31 else net.num_addresses
    if n_hosts > 1024 and not args.force_large:
        say("بازهٔ %s بزرگ است (%d هاست). برای ایمنی اول یک بازهٔ کوچک‌تر (/24 یا کمتر) اسکن کنید، یا با --force-large ادامه دهید." % (net, n_hosts))
        return 2
    say("  بازهٔ انتخاب‌شده: %s" % net)

    extra_ports = []
    if args.extra_ports:
        for piece in args.extra_ports.replace(";", ",").split(","):
            piece = piece.strip()
            if piece.isdigit():
                extra_ports.append(int(piece))
    scan_ports = sorted(set(PROBE_PORTS) | set(extra_ports))

    # [2] جستجوی دستگاه‌ها
    say("\n[2/5] جستجوی دستگاه‌ها (حدود ۱۰ ثانیه)…")
    alive = discover_hosts(net, use_ping=not args.no_ping, timeout=args.timeout)
    gateway = default_gateway()
    say("  %d هاست زنده پیدا شد." % len(alive))

    # ONVIF
    onvif = {}
    if not args.no_onvif:
        onvif = onvif_discover(seconds=4.0, local_ip=my_primary_ip,
                               broadcast_ip=net.broadcast_address if net.prefixlen < 31 else None)
        for ip in onvif:
            alive.setdefault(ip, {"via": set(), "mac": ""})["via"].add("onvif")

    # [3] بررسی آدرس‌ها
    say("\n[3/5] بررسی %d آدرس زنده…" % len(alive))
    devices = []
    for ip in sorted(alive, key=lambda x: ipaddress.ip_address(x)):
        info = alive[ip]
        ports = port_scan(ip, scan_ports)
        http = {}
        http_candidates = [p for p in HTTP_PORTS if p in ports]
        http_candidates += [p for p in ports if p not in HTTP_PORTS
                            and p not in (554, 37777, 21, 22, 23, 53, 135, 445, 631, 9100)]
        best_http, best_score = {}, -1
        for p in http_candidates:
            cand = http_fingerprint(ip, p)
            score = (3 if cand.get("brand") else 0) + (1 if cand.get("title") else 0) + (1 if cand.get("server") else 0)
            if score > best_score:
                best_http, best_score = cand, score
            if cand.get("brand"):
                break
        http = best_http
        rtsp = rtsp_options(ip, 554) if 554 in ports else {}
        rtsp_port = 554 if 554 in ports else None
        if not rtsp.get("server") and not rtsp.get("public"):
            for p in extra_ports:  # تست RTSP روی پورت سفارشی — قبل از طبقه‌بندی تا نوع درست شود
                if p in ports:
                    r = rtsp_options(ip, p)
                    if r.get("server") or r.get("public"):
                        rtsp, rtsp_port = r, p
                        break
        sig = {"ports": ports, "http": http, "rtsp": rtsp, "onvif": onvif.get(ip),
               "is_gateway": (ip == gateway)}
        kind, brand, signs = classify(sig)
        seen_via = sorted(info.get("via") or [])
        if seen_via == ["arp-cache"] and not ports:
            kind = "دستگاه قدیمی در کش ARP (احتمالاً خاموش)"
            signs = signs + ["فقط در کش ARP دیده شده؛ پینگ و پورت جواب نداده است"]
        dev = {
            "ip": ip, "mac": info.get("mac", ""), "vendor_mac": mac_vendor(info.get("mac", "")),
            "is_self": ip in my_ips, "is_gateway": ip == gateway, "seen_via": seen_via,
            "open_ports": ports, "http": http, "rtsp": rtsp, "rtsp_port": rtsp_port,
            "onvif": onvif.get(ip), "kind": kind, "brand": brand, "signs": signs,
            "channels": [], "channels_note": "",
        }
        devices.append(dev)
        say("  %s  %s/%s" % (ip, kind, brand))

    # ورود به NVR (مثل IP Finder) — پسورد اختیاری و هرگز ذخیره نمی‌شود
    nvr_user = args.user or ("admin" if args.nvr_pass else "")
    nvr_pass = args.nvr_pass or ""
    dahua_devs = [d for d in devices if d.get("brand") == "Dahua"]
    hik_devs = [d for d in devices if d.get("brand") == "Hikvision"]
    login_devs = [(d, "Dahua NVR") for d in dahua_devs] + [(d, "Hikvision") for d in hik_devs]
    if login_devs and not nvr_pass and not args.no_login and sys.stdin.isatty():
        say("\nCameras behind an NVR are hidden. To list them, enter the NVR login.")
        say("(Press Enter with an empty password to skip. The password is NOT saved.)")
        for d, label in login_devs:
            say("  %s  %s" % (d["ip"], label))
        default_user = args.user or "admin"
        try:
            entered = input("Username [%s]:" % default_user).strip()
            nvr_user = entered or default_user
            nvr_pass = getpass.getpass("Password:")
        except (EOFError, KeyboardInterrupt):
            nvr_user, nvr_pass = "", ""

    if dahua_devs and nvr_user and nvr_pass:
        for d in dahua_devs:
            http_port = (d.get("http") or {}).get("port") or (80 if 80 in d["open_ports"] else 80)
            try:
                chans, auth_failed, offset = dahua_active_channels(d["ip"], http_port, nvr_user, nvr_pass, max_ch=args.channels)
            except Exception as e:
                d["channels_note"] = "شمارش کانال‌ها ممکن نشد: %s" % str(e)[:120]
                continue
            if auth_failed:
                d["channels_note"] = "رمز NVR رد شد (401) — کانال‌ها شمارش نشدند."
            else:
                d["channels"] = chans
                _note = "کانال‌های فعال پشت NVR: %s" % (", ".join(str(c["n"]) for c in chans) or "هیچ‌کدام روی تست snapshot جواب ندادند")
                if offset:
                    _note += " (شماره‌گذاری کانال در این مدل از صفر است؛ شماره‌های بالا به شمارهٔ RTSP برگردانده شده‌اند)"
                d["channels_note"] = _note
    elif dahua_devs and nvr_user and not nvr_pass:
        for d in dahua_devs:
            d["channels_note"] = "رمز NVR داده نشد؛ کانال‌های پشت NVR شمارش نشدند (شبکهٔ داخلی NVR)."

    if hik_devs and nvr_user and nvr_pass:
        for d in hik_devs:
            http_port = (d.get("http") or {}).get("port") or 80
            try:
                chans = hikvision_channels(d["ip"], http_port, nvr_user, nvr_pass)
                if chans:
                    d["channels"] = chans
                    d["channels_note"] = "کانال‌ها از ISAPI: %s" % ", ".join(str(c["n"]) for c in chans)
            except Exception:
                pass

    # [4] پورت‌های USB / COM
    say("\n[4/5] پورت‌های USB / COM")
    try:
        serials = enumerate_serial()
    except Exception as e:
        serials = []
        say("  خواندن پورت‌های سریال ممکن نشد: %s" % e)
    for s in serials:
        desc_l = (s.get("desc") or "").lower()
        s["barrier_candidate"] = any(k in desc_l for k in ("serial", "ch340", "ch341", "ftdi", "cp210", "pl2303", "usb-serial", "usb serial")) or bool(s.get("chip"))
        if not args.no_open_test and sys.platform.startswith("win"):
            s["open_test"] = serial_open_test(s["com"])
        elif not args.no_open_test:
            s["open_test"] = serial_open_test(s["com"])
        line = "  %s" % s["com"]
        if s.get("desc"):
            line += "     %s" % s["desc"]
        if s.get("vid_pid"):
            line += "  [%s]" % s["vid_pid"]
        if s.get("chip"):
            line += "  %s" % s["chip"]
        say(line)
    usb_summary = []
    try:
        usb_summary = enumerate_usb_summary()
    except Exception:
        usb_summary = []

    # [5] گزارش
    result = build_result(args, net, devices, serials, usb_summary, gateway)
    secret_for_links = nvr_pass if (args.embed_pass and nvr_pass) else "PASSWORD"
    link_user = nvr_user or "USER"
    if args.out:
        out_dir = Path(args.out)
    else:
        stamp = now_local().strftime("%Y%m%d-%H%M%S")
        out_dir = Path("scan-reports") / ("scan-%s" % stamp)
    write_reports(result, out_dir, link_user, secret_for_links)

    say("\n[5/5] گزارش")
    say("  دستگاه شبکه: %d | پورت سریال: %d | NVR داهوا: %d" % (
        len(devices), len(serials), len(dahua_devs)))
    for d in dahua_devs:
        if d.get("channels"):
            say("  %s: کانال‌های فعال %s" % (d["ip"], ", ".join(str(c["n"]) for c in d["channels"])))
    if serials:
        cand = [s["com"] for s in serials if s.get("barrier_candidate")]
        if cand:
            say("  کاندیدای مبدل راهبند: %s (برای تشخیص قطعی کابل USB راهبند را یک بار جدا و دوباره اسکن کنید)" % ", ".join(cand))
    say("  فایل‌ها: %s" % out_dir.resolve())
    say("  - scan-report.txt / scan-report.html / scan-result.json")
    if dahua_devs and not secret_for_links == "PASSWORD":
        pass

    if args.watch and args.watch > 0:
        watch_loop(args, devices, serials, out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
