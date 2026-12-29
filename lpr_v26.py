"""
lpr_v26.py — موتور دوم تشخیص پلاک با YOLO26 (end2end، بدون NMS)

این ماژول «موتور جایگزین» است: همان قرارداد خروجی PlateResult را برمی‌گرداند
تا بتواند بدون تغییر در decision.py، engine.py، دیتابیس و رابط کاربری کنار
موتور فعلی (YOLO11) کار کند. انتخاب موتور با تنظیم «engine» در صفحهٔ تنظیمات
انجام می‌شود:  yolo11 (پیش‌فرض)  یا  yolo26.

تفاوت‌های موتور YOLO26 با موتور YOLO11 ما:
  * مدل «ماشین‌ها و پلاک‌ها» یک شبکهٔ ۲ کلاسه است: Car(0) / Plate(1)
  * مدل «کاراکترها» یک شبکهٔ ۳۹ کلاسه است (اعداد + حروف فارسی + D/S لاتین)
  * خروجی end2end است (head یک‌به‌یک، بدون نیاز به NMS)

اصلاحاتی که خودمان روی این موتور انجام داده‌ایم (نسبت به کد مرجع):
  1. نگاشت کامل ۳۹ کلاس:  D -> د ، S -> س ، «تشریفات» -> ت ، «ه\u200c» -> ه
  2. مرتب‌سازی کاراکترها بر اساس مرکز جعبه (نه لبهٔ چپ) و حذف جعبه‌های تکراری
     هم‌پوشان (چون head یک‌به‌یک گاهی دو جعبه برای یک کاراکتر می‌دهد)
  3. پیش‌پردازش سبک برای تصویر تاری/کم‌نور (CLAHE + unsharp) با قابلیت خاموش‌کردن
  4. فیلتر جعبه‌های خارج از کادر پلاک و جعبه‌های بسیار کوچک/بزرگ
  5. برگرداندن crop پلاک و جعبه‌ها با مختصات تصویر اصلی (برای ذخیرهٔ تصویر در DB)
  6. اعمال همان قواعد اطمینان و ساختار پلاک ایران (۲ رقم + حرف + ۳ رقم + ۲ رقم)
"""
from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

try:  # ultralytics warns if HOME is not writable
    os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")
    from ultralytics import YOLO
except Exception as exc:  # pragma: no cover
    YOLO = None
    _YOLO_IMPORT_ERROR = exc

from lpr_core import (CharBox, LOOK_IOU_MIN, PlateResult, _iou, _is_digit, _is_letter,
                      _plate_signature, _same_plate_signature, compose_plate, detect_plate_type,
                      fit_plate_layout, normalize_char)

MODELS = Path(__file__).resolve().parent / "models"
V26_CARS = "ir_lpr_v26_cars.pt"
V26_CHARS = "ir_lpr_v26_chars.pt"

# کلاس‌های لاتین که در مدل کاراکتر شهاب‌بابایی به‌جای حروف فارسی به‌کار رفته‌اند.
# (بر پایهٔ خودِ نام کلاس‌ها در وزن‌ها: 10=D و 11=S — پلاک‌های قدیمی/ویژه)
# نام کلاس‌های غیرلاتین هم نگاشت می‌شوند تا هسته قواعد ما آن‌ها را بشناسد.
LATIN_CLASS_MAP = {
    "D": "د",
    "S": "س",
}
# جاهایی که نام کلاس فارسی است ولی معنی متفاوتی در قواعد پلاک دارد
FA_CLASS_FIX = {
    "تشریفات": "ت",
    "ه\u200c": "ه",
}


def map_class_name(name: str) -> str:
    """نام کلاس مدل ۳۹ کلاسه -> حرف فارسی قابل استفاده در قواعد پلاک ما."""
    n = str(name).strip()
    if n in LATIN_CLASS_MAP:
        return LATIN_CLASS_MAP[n]
    if n in FA_CLASS_FIX:
        return FA_CLASS_FIX[n]
    return normalize_char(n)


def _dedupe_boxes(boxes: list[tuple[float, float, float, float, float]], iou_thr: float = 0.55):
    """حذف جعبه‌های تکراری هم‌پوشان (head یک‌به‌یک YOLO26 ممکن است دو دتکشن برای
    یک کاراکتر بدهد). ورودی: (x1,y1,x2,y2,conf) -> لیست تصفیه‌شده به ترتیب اطمینان."""
    boxes = sorted(boxes, key=lambda b: -b[4])
    keep: list[tuple[float, float, float, float, float]] = []
    for b in boxes:
        drop = False
        for k in keep:
            ix1, iy1 = max(b[0], k[0]), max(b[1], k[1])
            ix2, iy2 = min(b[2], k[2]), min(b[3], k[3])
            iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
            inter = iw * ih
            area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
            area_k = max(1.0, (k[2] - k[0]) * (k[3] - k[1]))
            if inter / min(area_b, area_k) > iou_thr:
                drop = True
                break
        if not drop:
            keep.append(b)
    return keep


def preprocess_if_dark(img: np.ndarray, enabled: bool = True) -> np.ndarray:
    """بهبود تصویر تاری/مبهم: CLAHE روی کانال روشنایی + unsharp mask.
    فقط وقتی فعال می‌شود که تصویر تیره یا کم‌کنتراست باشد تا روی تصاویر خوب
    کیفیت را خراب نکند."""
    if not enabled or img is None or img.size == 0:
        return img
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        mean = float(gray.mean())
        std = float(gray.std())
        if mean >= 95 and std >= 45:      # سالم است؛ دست نمی‌زنیم
            return img
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
        out = cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2BGR)
        soft = cv2.GaussianBlur(out, (0, 0), 2.0)
        return cv2.addWeighted(out, 1.6, soft, -0.6, 0)
    except Exception:
        return img


@dataclass
class _Det:
    x1: float
    y1: float
    x2: float
    y2: float
    conf: float
    cls: int

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1


class YOLO26Reader:
    """موتور خوانش پلاک با YOLO26؛ همان API کلاس PlateReader در lpr_core را دارد."""
    engine_name = "yolo26"

    def __init__(self, models_dir: str | Path = MODELS, speed: str = "balanced",
                 use_classifier: bool = False, use_vehicle_detector: bool = True,
                 preprocess: bool = True):
        if YOLO is None:
            raise RuntimeError(f"ultralytics is not installed: {_YOLO_IMPORT_ERROR}")
        self.dir = Path(models_dir)
        self.speed = speed if speed in ("fast", "balanced", "accurate") else "balanced"
        self.preprocess = bool(preprocess)
        self.use_classifier = False     # موتور YOLO26 «نظر دوم» ندارد؛ استخدام نمی‌شود
        self.plan = {
            "fast":     {"cars": 320, "chars": 320, "retry": 0, "plate_conf": 0.25, "char_conf": 0.25},
            "balanced": {"cars": 416, "chars": 416, "retry": 1, "plate_conf": 0.25, "char_conf": 0.25},
            "accurate": {"cars": 640, "chars": 640, "retry": 0, "plate_conf": 0.20, "char_conf": 0.20},
        }[self.speed]
        p_cars, p_chars = self.dir / V26_CARS, self.dir / V26_CHARS
        if not p_cars.exists() or not p_chars.exists():
            raise FileNotFoundError(f"مدل‌های YOLO26 در پوشهٔ models پیدا نشد: {p_cars.name} / {p_chars.name}")
        self._cars = YOLO(str(p_cars), task="detect")
        self._chars = YOLO(str(p_chars), task="detect")

    # ---------------------------- helpers ---------------------------- #
    def _predict(self, model, img: np.ndarray, conf: float, imgsz: int) -> list[_Det]:
        r = model.predict(img, conf=conf, verbose=False, imgsz=imgsz)[0]
        b = r.boxes
        if b is None or len(b) == 0:
            return []
        out = []
        for xyxy, c, cl in zip(b.xyxy.tolist(), b.conf.tolist(), b.cls.tolist()):
            out.append(_Det(float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3]),
                            float(c), int(cl)))
        return out

    def _detect_objects(self, img: np.ndarray, conf: float, imgsz: int):
        """همهٔ پلاک‌ها و خودروها در یک اجرای مدل ۲ کلاسه (Car / Plate)."""
        names = self._cars.names
        dets = self._predict(self._cars, img, conf, imgsz)
        plates, cars = [], []
        for d in dets:
            nm = str(names.get(d.cls, d.cls)).lower()
            if nm in ("plate", "پلاک", "1"):
                plates.append(d)
            elif nm in ("car", "ماشین", "خودرو", "0"):
                cars.append(d)
        if not plates:   # اگر نام کلاس متفاوت بود، هر کلاسی که plate نیست را رد نکن
            car_ids = {id(c) for c in cars}
            plates = [d for d in dets if id(d) not in car_ids
                      and str(names.get(d.cls, "")).lower() not in ("car", "ماشین", "خودرو")]
        return plates, cars

    def _plate_boxes(self, img: np.ndarray, conf: float, imgsz: int) -> list[_Det]:
        """همهٔ دتکشن‌های کلاس Plate از مدل ۲ کلاسه (Car / Plate)."""
        return self._detect_objects(img, conf, imgsz)[0]

    # ------------------------------ public API ------------------------------ #
    def read(self, image: np.ndarray, conf: float | None = None) -> PlateResult:
        """خواندن پلاک از تصویر کامل خودرو (همان قرارداد PlateReader.read)."""
        results = self.read_all(image, conf=conf)
        if not results:
            out = PlateResult()
            out.error = "plate_not_found"
            out.crop_reasons.append("plate_not_found")
            return out
        return results[0]

    def read_all(self, image: np.ndarray, conf: float | None = None, reuse=None,
                 reuse_s: float = 2.0) -> list[PlateResult]:
        """v1.22.0: خواندن همهٔ پلاک‌های تصویر (چند خودروی هم‌زمان) + استفادهٔ مجدد
        از نتیجهٔ تازهٔ همان خودرو برای جلوگیری از پردازش تکراری."""
        results: list[PlateResult] = []
        if image is None or image.size == 0:
            return results
        h_full, w_full = image.shape[:2]
        pconf = self.plan["plate_conf"] if conf is None else conf

        plates, cars = self._detect_objects(image, pconf, self.plan["cars"])
        if not plates and self.plan.get("retry"):
            # تلاش دوم با ابعاد بزرگ‌تر برای پلاک‌های دور/کوچک
            big = max(self.plan["cars"], 640) if self.plan["cars"] < 640 else 640
            plates, cars2 = self._detect_objects(image, pconf, big)
            cars = cars2 or cars
        # v1.23.0: برای خودروهایی که پلاکشان در کل تصویر دیده نشد، برش خودرو
        # جداگانه بررسی می‌شود تا خودروی دوم/سومِ صف هم پلاکش خوانده شود.
        def _inside_plate(p: _Det, c: _Det) -> bool:
            return c.x1 <= p.cx <= c.x2 and c.y1 <= ((p.y1 + p.y2) / 2.0) <= c.y2
        for c in sorted(cars, key=lambda d: -(d.w * d.h))[:8]:
            if (c.x2 - c.x1) * (c.y2 - c.y1) < 0.015 * h_full * w_full:
                continue
            if any(_inside_plate(p, c) for p in plates):
                continue
            cx1, cy1 = max(0, int(c.x1)), max(0, int(c.y1))
            cx2, cy2 = min(w_full, int(c.x2)), min(h_full, int(c.y2))
            crop = image[cy1:cy2, cx1:cx2]
            if crop.size == 0:
                continue
            for p in self._plate_boxes(crop, pconf, self.plan["cars"]):
                p.x1 += cx1; p.x2 += cx1; p.y1 += cy1; p.y2 += cy1
                plates.append(p)
        if not plates:
            return results

        # حذف جعبه‌های تکراری هم‌پوشان + مرتب‌سازی بر اساس اهمیت (اندازه × اطمینان)
        raw = sorted(((d.x1, d.y1, d.x2, d.y2, d.conf) for d in plates), key=lambda b: -(b[4]))
        kept_boxes = []
        for b in raw:
            if any(_iou(b[:4], k[:4]) > 0.55 for k in kept_boxes):
                continue
            kept_boxes.append(b)
        kept_boxes.sort(key=lambda b: -((b[2] - b[0]) * (b[3] - b[1]) * b[4]))

        reuse_list = [r for r in (reuse or []) if r is not None]
        now = _time.time()
        for x1, y1, x2, y2, conf_ in kept_boxes[:12]:
            px1, py1 = max(0, int(x1)), max(0, int(y1))
            px2, py2 = min(w_full, int(x2)), min(h_full, int(y2))
            if px2 - px1 < 8 or py2 - py1 < 4:
                continue
            box = (px1, py1, px2, py2)
            crop = image[py1:py2, px1:px2]
            if crop.size == 0:
                continue
            look_sig = _plate_signature(crop)          # v1.25.2 appearance guard
            hit = None
            for r in reuse_list:
                rb = getattr(r, "plate_box", None)
                if (rb and _iou(rb, box) >= LOOK_IOU_MIN
                        and (now - getattr(r, "_seen_ts", 0.0)) <= reuse_s
                        and not getattr(r, "error", None)
                        and getattr(r, "canonical", "")
                        and _same_plate_signature(look_sig, getattr(r, "_look_sig", None))):
                    hit = r
                    break
            if hit is not None:
                out = PlateResult(plate=hit.plate, canonical=hit.canonical, chars=list(hit.chars),
                                  plate_box=box, plate_conf=float(conf_),
                                  plate_type=getattr(hit, "plate_type", "شخصی"), crop=hit.crop)
                out._look_sig = look_sig
                results.append(out)
                continue
            sub = self.read_plate_crop(crop)
            sub.plate_box, sub.plate_conf = box, float(conf_)
            sub._look_sig = look_sig
            if sub.error:
                results.append(sub)
                continue
            results.append(sub)

        def _score(r: PlateResult) -> float:
            b = r.plate_box
            area = max(1, (b[2] - b[0]) * (b[3] - b[1])) if b else 1
            return (1.0 if r.canonical else 0.0) * 1e9 + r.plate_conf * area
        results.sort(key=_score, reverse=True)
        return results

    def read_plate_crop(self, crop: np.ndarray, conf: float | None = None) -> PlateResult:
        """خواندن کاراکترهای یک تصویر بریده‌شدهٔ پلاک."""
        out = PlateResult(crop=crop)
        if crop is None or crop.size == 0:
            out.error = "empty_plate_crop"
            return out
        h, w = crop.shape[:2]
        if min(h, w) < 24:
            out.crop_reasons.append("plate_too_small")

        cconf = self.plan["char_conf"] if conf is None else conf
        img = preprocess_if_dark(crop, self.preprocess)
        dets = self._predict(self._chars, img, cconf, self.plan["chars"])
        if not dets:
            out.crop_reasons.append("no_characters")
            out.error = "no_characters"
            return out

        # فیلتر جعبه‌های پرت (بیرون از کادر یا غیرمتناسب با ارتفاع پلاک)
        boxes = []
        for d in dets:
            x1, y1 = max(0.0, d.x1), max(0.0, d.y1)
            x2, y2 = min(float(w), d.x2), min(float(h), d.y2)
            if x2 - x1 < 2 or y2 - y1 < 5:
                continue
            boxes.append((x1, y1, x2, y2, d.conf, d.cls))
        if not boxes:
            out.crop_reasons.append("no_characters")
            out.error = "no_characters"
            return out

        # حذف جعبه‌های تکراری هم‌پوشان (هر کاراکتر با بالاترین اطمینان می‌ماند)
        deduped = _dedupe_boxes([b[:5] for b in boxes])
        kept = []
        for k in deduped:
            # پیدا کردن کلاس اصلی (نزدیک‌ترین جعبه در لیست اولیه)
            best = min(boxes, key=lambda b: abs(b[0]-k[0]) + abs(b[1]-k[1]) + abs(b[2]-k[2]) + abs(b[3]-k[3]))
            kept.append((k[0], k[1], k[2], k[3], k[4], best[5]))

        # نام کاراکترها + مرتب‌سازی بر اساس مرکز افقی (چپ به راست)
        names = self._chars.names
        chars: list[CharBox] = []
        for x1, y1, x2, y2, c, cl in kept:
            raw = names.get(cl, str(cl))
            label = map_class_name(raw)
            label = normalize_char(label)
            chars.append(CharBox(label=label, conf=float(c),
                                 box=(int(x1), int(y1), int(x2), int(y2))))
        chars.sort(key=lambda cb: ((cb.box[0] + cb.box[2]) / 2.0, cb.box[1]))
        chars = fit_plate_layout(chars)      # v1.25.4: ۸ جعبهٔ سازگار با چیدمان
        out.chars = chars
        out.plate, out.canonical = compose_plate(chars)
        out.plate_type = detect_plate_type(chars)
        if not out.plate:
            out.error = "plate_incomplete"
        return out

    @staticmethod
    def annotate(image: np.ndarray, res: PlateResult) -> np.ndarray:
        """مثل PlateReader.annotate در lpr_core — یکی‌شکل تا CLI هم کار کند."""
        img = image.copy()
        if res.plate_box:
            x1, y1, x2, y2 = res.plate_box
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 0), 3)
        if res.canonical:
            y = max(30, (res.plate_box[1] - 12) if res.plate_box else 30)
            x = (res.plate_box[0] if res.plate_box else 10)
            cv2.putText(img, res.canonical, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                        (0, 0, 0), 5, cv2.LINE_AA)
            cv2.putText(img, res.canonical, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                        (0, 220, 0), 2, cv2.LINE_AA)
        return img
