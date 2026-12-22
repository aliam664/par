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

from lpr_core import CharBox, PlateResult, _is_digit, _is_letter, compose_plate, normalize_char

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

    def _plate_boxes(self, img: np.ndarray, conf: float, imgsz: int) -> list[_Det]:
        """همهٔ دتکشن‌های کلاس Plate از مدل ۲ کلاسه (Car / Plate)."""
        names = self._cars.names
        dets = self._predict(self._cars, img, conf, imgsz)
        plates = []
        for d in dets:
            nm = str(names.get(d.cls, d.cls)).lower()
            if nm in ("plate", "پلاک", "1"):
                plates.append(d)
        if not plates:   # اگر نام کلاس متفاوت بود، هر کلاسی که plate نیست را رد نکن
            plates = [d for d in dets if str(names.get(d.cls, "")).lower() not in ("car", "ماشین", "خودرو")]
        return plates

    # ------------------------------ public API ------------------------------ #
    def read(self, image: np.ndarray, conf: float | None = None) -> PlateResult:
        """خواندن پلاک از تصویر کامل خودرو (همان قرارداد PlateReader.read)."""
        out = PlateResult()
        if image is None or image.size == 0:
            out.error = "empty image"
            return out
        h_full, w_full = image.shape[:2]
        pconf = self.plan["plate_conf"] if conf is None else conf

        plates = self._plate_boxes(image, pconf, self.plan["cars"])
        if not plates and self.plan.get("retry"):
            # تلاش دوم با ابعاد بزرگ‌تر برای پلاک‌های دور/کوچک
            big = max(self.plan["cars"], 640) if self.plan["cars"] < 640 else 640
            plates = self._plate_boxes(image, pconf, big)
        if not plates:
            out.error = "plate_not_found"
            out.crop_reasons.append("plate_not_found")
            return out

        # پلاکِ بزرگ‌تر و مطمئن‌تر: اولویت با اطمینان، سپس اندازه
        plates.sort(key=lambda d: -(d.w * d.h) * d.conf)
        p = plates[0]
        px1, py1 = max(0, int(p.x1)), max(0, int(p.y1))
        px2, py2 = min(w_full, int(p.x2)), min(h_full, int(p.y2))
        if px2 - px1 < 8 or py2 - py1 < 4:
            out.error = "empty_plate_crop"
            return out
        out.plate_box = (px1, py1, px2, py2)
        out.plate_conf = float(p.conf)

        crop = image[py1:py2, px1:px2]
        sub = self.read_plate_crop(crop)
        sub.plate_box, sub.plate_conf = out.plate_box, out.plate_conf
        sub.vehicle_box, sub.vehicle_label = out.vehicle_box, out.vehicle_label
        if sub.error:
            out.error = sub.error
            out.crop_reasons.extend(sub.crop_reasons)
            return out
        return sub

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
        out.chars = chars
        out.plate, out.canonical = compose_plate(chars)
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
