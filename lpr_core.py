"""
lpr_core.py — Iranian (Persian) license plate reader core.

Pipeline (3 stages, all CPU-friendly):
  1. Vehicle detection      YOLO11n (COCO) -> find car/motorcycle/bus/truck
  2. Plate detection        YOLO11n fine-tuned on Iranian plates (crop plate, deskew)
  3. Text recognition       YOLO11n char detector (11 classes) -> boxes + labels
                            + CharCNN classifier (31 classes) as an *independent
                            second opinion* per character

Every stage returns confidence. Nothing here decides "allowed" — that is the
job of plate_rules.py and decision.py.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

# PyTorch otherwise stays single-threaded, which makes every inference 2-3x slower
# than the CPU allows. Use all cores (capped) and let the recorder keep up.
def _tune_threads() -> int:
    try:
        n = max(1, min(os.cpu_count() or 1, 8))
        torch.set_num_threads(n)
        return n
    except Exception:
        return 1

THREADS = _tune_threads()

try:  # ultralytics prints a config warning if HOME is not writable
    os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")
    from ultralytics import YOLO
except Exception as exc:  # pragma: no cover
    YOLO = None
    _YOLO_IMPORT_ERROR = exc

MODELS = Path(__file__).resolve().parent / "models"
VEHICLE_CLASS_IDS = [2, 3, 5, 7]  # car, motorcycle, bus, truck (COCO)

# Detection sizes per speed profile. Smaller = faster, at some cost in reach for
# very distant/small plates. "balanced" is a good default; "fast" is for slow CPUs
# and live multi-camera use; "accurate" retries at full size when the first pass
# finds nothing.
SPEED_PROFILES: dict[str, dict[str, int]] = {
    "fast":     {"vehicle": 320, "plate": 416, "char": 320, "retry": 0},
    "balanced": {"vehicle": 480, "plate": 512, "char": 416, "retry": 0},
    "accurate": {"vehicle": 640, "plate": 640, "char": 640, "retry": 1},
}


# --------------------------------------------------------------------------- #
# CharCNN — identical architecture to RoboTechy/RI-LPR (image_classifier.py)  #
# --------------------------------------------------------------------------- #
class CharCNN(nn.Module):
    def __init__(self, num_classes: int):
        super().__init__()
        self.conv1 = nn.Conv2d(1, 16, kernel_size=3, padding=1)
        self.conv2 = nn.Conv2d(16, 32, kernel_size=3, padding=1)
        self.pool = nn.MaxPool2d(2, 2)
        self.fc1 = nn.Linear(32 * 7 * 7, 128)
        self.fc2 = nn.Linear(128, num_classes)

    def forward(self, x):
        x = self.pool(F.relu(self.conv1(x)))
        x = self.pool(F.relu(self.conv2(x)))
        x = x.view(x.size(0), -1)
        return self.fc2(F.relu(self.fc1(x)))


@dataclass
class CharBox:
    label: str
    conf: float
    box: tuple[int, int, int, int]  # x1,y1,x2,y2 inside the plate crop
    classifier_label: str | None = None
    classifier_conf: float | None = None

    @property
    def agreed(self) -> bool:
        if self.classifier_label is None:
            return True
        return normalize_char(self.classifier_label) == normalize_char(self.label)


@dataclass
class PlateResult:
    plate: str = ""                 # display form, e.g. "۱۲ ب ۳۴۵ - ۴۲"
    canonical: str = ""             # lookup key, e.g. "12-B-345-42"
    chars: list[CharBox] = field(default_factory=list)
    plate_box: tuple[int, int, int, int] | None = None   # on full image
    plate_conf: float = 0.0
    vehicle_box: tuple[int, int, int, int] | None = None
    vehicle_label: str | None = None
    crop: np.ndarray | None = None  # BGR crop of the plate
    crop_reasons: list[str] = field(default_factory=list)  # why unreadable
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "plate": self.plate,
            "canonical": self.canonical,
            "plate_conf": round(self.plate_conf, 3),
            "vehicle": self.vehicle_label,
            "vehicle_box": self.vehicle_box,
            "plate_box": self.plate_box,
            "chars": [
                {
                    "label": c.label,
                    "conf": round(c.conf, 3),
                    "box": c.box,
                    "classifier_label": c.classifier_label,
                    "classifier_conf": None if c.classifier_conf is None else round(c.classifier_conf, 3),
                }
                for c in self.chars
            ],
            "crop_reasons": self.crop_reasons,
            "error": self.error,
        }


# --------------------------------------------------------------------------- #
# Text normalisation                                                          #
# --------------------------------------------------------------------------- #
ZWNJ = "\u200c"

_CHAR_FIXES = {
    "ي": "ی", "ى": "ی", "ئ": "ی",
    "ك": "ک", "گ": "گ",
    "ة": "ه", "ۀ": "ه", "ہ": "ه", "ھ": "ه",
    "أ": "ا", "إ": "ا", "آ": "ا",
    "ه\u200d": "ه", "ه" + ZWNJ: "ه",
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
    "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
}
_STRIP = [" ", ZWNJ, "\u200f", "\u200e", "\u0640", "-", "_", "."]


def normalize_char(ch: str) -> str:
    ch = ch.strip()
    if ch.startswith("ژ"):          # "ژ (معلولین و جانبازان)" -> "ژ"
        return "ژ"
    if ch in _CHAR_FIXES:
        return _CHAR_FIXES[ch]
    if ch == "ه" + ZWNJ or ch == "ه\u200d":
        return "ه"
    return ch


_DIGIT_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_DIGIT_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa_digits(s: str) -> str:
    return s.translate(_DIGIT_FA)


def en_digits(s: str) -> str:
    return s.translate(_DIGIT_EN)


# --------------------------------------------------------------------------- #
# Reader                                                                      #
# --------------------------------------------------------------------------- #
class PlateReader:
    """
    reader = PlateReader()
    res = reader.read(image_bgr)          # full vehicle photo
    res = reader.read_plate_crop(crop)    # already-cropped plate image
    """

    engine_name = "yolo11"

    def __init__(self, models_dir: str | Path = MODELS, use_vehicle_detector: bool = True,
                 use_classifier: bool = True, speed: str = "balanced"):
        self.dir = Path(models_dir)
        self.use_vehicle_detector = use_vehicle_detector and YOLO is not None
        self.use_classifier = use_classifier
        self.speed = speed if speed in SPEED_PROFILES else "balanced"
        self.plan = dict(SPEED_PROFILES[self.speed])

        self._plate = self._load_yolo(self.dir / "ir_lpr_plate_detector.pt")
        self._char = self._load_yolo(self.dir / "ir_lpr_char_detector.pt")
        self._vehicle = None
        if self.use_vehicle_detector:
            self._vehicle = self._load_yolo(self.dir / "yolo11n.pt")

        self._classifier = None
        self._classifier_names: list[str] = []
        if self.use_classifier:
            self._load_classifier()

    # ---------------------------- model loading ---------------------------- #
    @staticmethod
    def _load_yolo(path: Path):
        if YOLO is None:
            raise RuntimeError(f"ultralytics is not installed: {_YOLO_IMPORT_ERROR}")
        if not path.exists():
            raise FileNotFoundError(f"model missing: {path}")
        return YOLO(str(path), task="detect")

    def _load_classifier(self):
        w = self.dir / "ir_lpr_char_classifier.pt"
        names = self.dir / "ir_lpr_char_classifier_classes.json"
        if not (w.exists() and names.exists()):
            self.use_classifier = False
            return
        self._classifier_names = [normalize_char(c) for c in json.loads(names.read_text("utf-8"))]
        model = CharCNN(len(self._classifier_names))
        model.load_state_dict(torch.load(str(w), map_location="cpu", weights_only=True))
        model.eval()
        self._classifier = model

    # ------------------------------ public API ----------------------------- #
    def read(self, image: np.ndarray, conf: float = 0.25) -> PlateResult:
        """Read the (largest/most confident) plate in a full vehicle image."""
        out = PlateResult()
        if image is None or image.size == 0:
            out.error = "empty image"
            return out

        h_full, w_full = image.shape[:2]

        # Stage 1: vehicle detector only narrows the search area.
        # IMPORTANT: pick by *area*, not by confidence — a distant background car can
        # score a hair higher than the big foreground car whose plate we actually want.
        candidates: list[tuple[int, int, int, int]] = []
        if self._vehicle is not None:
            vres = self._vehicle.predict(image, conf=0.40, verbose=False, classes=VEHICLE_CLASS_IDS,
                                          imgsz=self.plan["vehicle"])[0]
            boxes = vres.boxes
            if boxes is not None and len(boxes) > 0:
                rows = []
                for xyxy, c, cl in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.tolist()):
                    x1, y1, x2, y2 = [int(v) for v in xyxy]
                    rows.append((((x2 - x1) * (y2 - y1)), float(c), (x1, y1, x2, y2),
                                 self._vehicle.names[int(cl)]))
                rows.sort(key=lambda t: -t[0])          # largest area first
                for area, c, (x1, y1, x2, y2), label in rows[:3]:
                    pad = int(0.08 * max(x2 - x1, y2 - y1))
                    box = (max(0, x1 - pad), max(0, y1 - pad),
                           min(w_full, x2 + pad), min(h_full, y2 + pad))
                    candidates.append(box)
                out.vehicle_box = candidates[0] if candidates else None
                out.vehicle_label = rows[0][3] if rows else None

        # Stage 2: plate detector — try the largest vehicle crop first, then the others,
        # then the whole frame as a last resort.
        search_regions: list[tuple[tuple[int, int, int, int] | None, tuple[int, int]]] = \
            [((x1, y1, x2, y2), (x1, y1)) for (x1, y1, x2, y2) in candidates] + [(None, (0, 0))]

        pboxes = None
        region_img = image
        offset = (0, 0)
        # pass 1: the configured size; pass 2 (accurate profile only): full size on
        # the whole frame, to catch small/distant plates the cheap pass missed.
        passes = [self.plan["plate"]]
        if self.plan.get("retry"):
            passes.append(640)
        for psize in passes:
            regions = search_regions if psize == passes[0] else [(None, (0, 0))]
            for region, off in regions:
                img_r = image if region is None else image[region[1]:region[3], region[0]:region[2]]
                if img_r.size == 0:
                    continue
                r = self._plate.predict(img_r, conf=conf, verbose=False, imgsz=psize)[0]
                if r.boxes is not None and len(r.boxes) > 0:
                    pboxes, region_img, offset = r.boxes, img_r, off
                    break
            if pboxes is not None:
                break

        if pboxes is None:
            out.error = "plate_not_found"
            out.crop_reasons.append("plate_not_found")
            return out

        i = int(pboxes.conf.argmax().item())
        px1, py1, px2, py2 = [int(v) for v in pboxes.xyxy[i].tolist()]
        out.plate_conf = float(pboxes.conf[i].item())
        out.plate_box = (px1 + offset[0], py1 + offset[1], px2 + offset[0], py2 + offset[1])

        # crop the plate out of the *same* image the box was predicted on
        search_img = region_img
        h, w = search_img.shape[:2]
        m_x, m_y = int(0.06 * (px2 - px1)), int(0.12 * (py2 - py1))
        crop = search_img[max(0, py1 - m_y): min(h, py2 + m_y), max(0, px1 - m_x): min(w, px2 + m_x)]
        if crop.size == 0:
            out.error = "empty_plate_crop"
            return out

        sub = self.read_plate_crop(crop)
        sub.plate_box, sub.plate_conf = out.plate_box, out.plate_conf
        sub.vehicle_box, sub.vehicle_label = out.vehicle_box, out.vehicle_label
        if sub.error:
            out.error = sub.error
            out.crop_reasons.extend(sub.crop_reasons)
            return out
        out.chars = sub.chars
        out.plate = sub.plate
        out.canonical = sub.canonical
        out.error = None
        out.crop = sub.crop
        return out

    # kept for backwards compatibility: the public entry point is read()
    def read_plate_crop(self, crop: np.ndarray, conf: float = 0.25) -> PlateResult:
        """Read an already-cropped plate image."""
        out = PlateResult(crop=crop)
        if crop is None or crop.size == 0:
            out.error = "empty_plate_crop"
            return out
        h, w = crop.shape[:2]
        if min(h, w) < 24:
            out.crop_reasons.append("plate_too_small")

        # make a padded canvas so characters at the edges are not clipped
        pad_x, pad_y = int(0.06 * w), int(0.10 * h)
        canvas = cv2.copyMakeBorder(crop, pad_y, pad_y, pad_x, pad_x,
                                    cv2.BORDER_REPLICATE)
        # run detection at a reasonable scale (plates are wide and short)
        scale = max(1.0, 96.0 / max(1, h))
        big = cv2.resize(canvas, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) \
            if abs(scale - 1.0) > 0.05 else canvas

        res = self._char.predict(big, conf=conf, verbose=False,
                                 imgsz=self.plan["char"])[0]
        boxes = res.boxes
        if boxes is None or len(boxes) == 0:
            out.crop_reasons.append("no_characters")
            out.error = "no_characters"
            return out

        chars: list[CharBox] = []
        for xyxy, c, cl in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.tolist()):
            # back to the *crop* coordinate system: undo the resize scale and the
            # padding we added above (previously only /scale was undone, so every
            # CharCNN "second opinion" looked at the wrong part of the plate).
            x1, y1, x2, y2 = [int(round(v / scale)) for v in xyxy]
            label = normalize_char(self._char.names[int(cl)])
            cb = CharBox(label=label, conf=float(c),
                         box=(x1 - pad_x, y1 - pad_y, x2 - pad_x, y2 - pad_y))
            chars.append(cb)

        # CharCNN second opinion: one batched forward for all characters instead
        # of up to 10 tiny forwards (same boxes, same first-10 selection as before)
        if self._classifier is not None and chars:
            self._classify_batch(crop, chars[:10])

        chars.sort(key=lambda c: c.box[0])          # left -> right
        chars = drop_overlapping_chars(chars)       # v1.9.2: یک کاراکتر، یک جعبه
        out.chars = chars
        out.plate, out.canonical = compose_plate(chars)
        if not out.plate:
            out.error = "plate_incomplete"
        return out

    # --------------------------- second opinion ---------------------------- #
    def _classify_batch(self, crop: np.ndarray, boxes) -> None:
        """CharCNN را یک‌بار روی همهٔ کاراکترها اجرا می‌کند (قبلاً برای هر کاراکتر یک forward جدا)."""
        try:
            h, w = crop.shape[:2]
            tensors = []
            valid = []
            for cb in boxes:
                x1, y1, x2, y2 = cb.box
                x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
                if x2 - x1 < 3 or y2 - y1 < 6:
                    continue
                g = cv2.cvtColor(crop[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
                g = cv2.resize(g, (28, 28), interpolation=cv2.INTER_AREA)
                tensors.append(torch.from_numpy(g).float().div(255.0).unsqueeze(0))
                valid.append(cb)
            if not tensors:
                return
            batch = torch.stack(tensors)  # (N, 1, 28, 28) — همان ورودی _classify تکی
            with torch.no_grad():
                probs = torch.softmax(self._classifier(batch), 1)
            for cb, row in zip(valid, probs):
                conf, idx = row.max(0)
                cb.classifier_label = self._classifier_names[int(idx)]
                cb.classifier_conf = float(conf)
        except Exception:
            return

    def _classify(self, crop: np.ndarray, cb: CharBox):
        """Run the independent CharCNN on the same character box."""
        try:
            x1, y1, x2, y2 = cb.box
            h, w = crop.shape[:2]
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
            if x2 - x1 < 3 or y2 - y1 < 6:
                return
            g = cv2.cvtColor(crop[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
            g = cv2.resize(g, (28, 28), interpolation=cv2.INTER_AREA)
            t = torch.from_numpy(g).float().div(255.0).unsqueeze(0).unsqueeze(0)
            with torch.no_grad():
                probs = torch.softmax(self._classifier(t), 1)[0]
            conf, idx = probs.max(0)
            cb.classifier_label = self._classifier_names[int(idx)]
            cb.classifier_conf = float(conf)
        except Exception:
            return

    # ----------------------------- visual debug ---------------------------- #
    @staticmethod
    def annotate(image: np.ndarray, res: PlateResult) -> np.ndarray:
        """Draw plate + character boxes on a copy of the image."""
        img = image.copy()
        if res.vehicle_box:
            x1, y1, x2, y2 = res.vehicle_box
            cv2.rectangle(img, (x1, y1), (x2, y2), (120, 120, 120), 2)
        if res.plate_box:
            x1, y1, x2, y2 = res.plate_box
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 0), 3)
        if res.plate:
            y = max(30, (res.plate_box[1] - 12) if res.plate_box else 30)
            x = (res.plate_box[0] if res.plate_box else 10)
            cv2.putText(img, res.canonical, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                        (0, 0, 0), 5, cv2.LINE_AA)
            cv2.putText(img, res.canonical, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                        (0, 220, 0), 2, cv2.LINE_AA)
        return img


# --------------------------------------------------------------------------- #
# Plate composition / structural parsing                                      #
# --------------------------------------------------------------------------- #
_LETTERS_FA = {"ب", "ج", "د", "س", "ص", "ط", "ق", "ل", "م", "ن", "و", "ه", "ی"}
_SPECIAL_LETTERS = {"ت", "ع", "ا", "پ", "ث", "ژ", "ک", "ش", "گ", "ز"}


def _is_digit(ch: str) -> bool:
    return len(ch) == 1 and ch in "0123456789"


# letters that can appear on an Iranian plate (private + special). Everything
# else in the Arabic block (، ؟ ؛ diacritics, digits, ZWNJ …) is NOT a letter.
_PLATE_LETTERS = set("ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی") | {"ا"}


def _is_letter(ch: str) -> bool:
    ch = normalize_char(ch)
    return len(ch) == 1 and ch in _PLATE_LETTERS


# Latin look-alikes sometimes typed by people used to European plates.
_LATIN_LETTERS = {
    "A": "ا", "B": "ب", "P": "پ", "T": "ت", "J": "ج", "D": "د", "S": "س",
    "C": "چ", "H": "ه", "K": "ک", "G": "گ", "L": "ل", "M": "م", "N": "ن",
    "V": "و", "Y": "ی", "E": "ع", "F": "ق", "R": "ر", "Z": "ز", "X": "ص",
    "I": "ی", "U": "ع", "O": "و", "W": "و", "Q": "ق",
}


def drop_overlapping_chars(chars: list[CharBox], overlap: float = 0.45) -> list[CharBox]:
    """حذف جعبه‌های کاراکترِ تکراری که روی هم افتاده‌اند (v1.9.2).

    روی تصویرهای کمی تار/شلوغ، مدل گاهی برای یک کاراکتر دو جعبه می‌دهد
    (مثلاً «۲» با اطمینان ۰٫۸۰ و «۳» با اطمینان ۰٫۳۷ روی همان ناحیه).
    قبلاً این جعبهٔ اضافه باعث می‌شد تعداد کاراکترها ۹ شود و **کل قرائتِ درست**
    دور ریخته شود — به همین دلیل پلاک خوانده می‌شد ولی «سخت تأیید» می‌شد.

    جعبه‌ها به ترتیب اطمینان بررسی می‌شوند؛ اگر جعبه‌ای با جعبهٔ قوی‌ترِ قبلی
    بیش از «overlap» هم‌پوشانی داشت (نسبت به کوچک‌ترِ دو جعبه) کنار گذاشته می‌شود.
    """
    if len(chars) < 2:
        return list(chars)

    def area(c: CharBox) -> float:
        x1, y1, x2, y2 = c.box
        return max(1.0, float(x2 - x1) * float(y2 - y1))

    ordered = sorted(chars, key=lambda c: -c.conf)
    keep: list[CharBox] = []
    for c in ordered:
        cx1, cy1, cx2, cy2 = c.box
        dup = False
        for k in keep:
            kx1, ky1, kx2, ky2 = k.box
            iw = max(0, min(cx2, kx2) - max(cx1, kx1))
            ih = max(0, min(cy2, ky2) - max(cy1, ky1))
            inter = iw * ih
            if inter / min(area(c), area(k)) > overlap:
                dup = True
                break
        if not dup:
            keep.append(c)
    keep.sort(key=lambda c: c.box[0])          # left -> right again
    return keep


def group_chars(chars: list[CharBox]) -> dict[str, str]:
    """
    Split the 8 left-to-right characters into the 4 logical fields of an
    Iranian plate:  [2 digits] [letter] [3 digits] [2 digits (province code)]
    Returns {"a":2, "letter":..., "c":3, "code":2} with '' for missing parts.
    """
    digits: list[str] = []
    # The letter is the highest-confidence letter-ish box; digits keep x-order.
    letter_boxes = [c for c in chars if _is_letter(c.label)]
    letter = max(letter_boxes, key=lambda c: c.conf).label if letter_boxes else ""
    for c in chars:
        if _is_digit(c.label):
            digits.append(c.label)
    if len(digits) >= 7:
        digits = digits[:7]
    digits = digits[:7]
    a = "".join(digits[:2])
    c = "".join(digits[2:5])
    code = "".join(digits[5:7])
    return {"a": a, "letter": letter, "c": c, "code": code}


def compose_plate(chars: list[CharBox], min_conf: float = 0.0) -> tuple[str, str]:
    """Return (pretty persian string, canonical lookup key)."""
    if not chars:
        return "", ""
    chars = [c for c in chars if c.conf >= min_conf]
    g = group_chars(chars)
    parts = [g["a"], g["letter"], g["c"]]
    n_digits = sum(1 for c in chars if _is_digit(c.label))
    if n_digits != 7 or not (len(g["a"]) == 2 and g["letter"] and len(g["c"]) == 3):
        # incomplete read: show what we have, but no canonical key
        pretty = " ".join(p for p in parts if p)
        return (fa_digits(pretty) if pretty else ""), ""
    key = f"{g['a']}-{g['letter']}-{g['c']}-{g['code']}"
    pretty = f"{fa_digits(g['a'])} {g['letter']} {fa_digits(g['c'])}"
    pretty += f" - {fa_digits(g['code'])}" if g["code"] else " - ؟"
    return pretty, key


def parse_canonical(text: str) -> dict[str, str] | None:
    """Parse loose human input such as "12 ب 345 ایران 42", "۱۲-ب-۳۴۵-۴۲" or "12B34542".

    The plate is always 7 digits + 1 letter, so we simply strip separators and
    pick them out in order — that tolerates dashes, slashes, spaces or nothing.
    Returns {"a","letter","c","code"} or None when the shape is wrong.
    """
    t = en_digits(str(text or ""))
    t = "".join(normalize_char(ch) for ch in t)
    t = re.sub(r"ایران|iran", " ", t, flags=re.I)
    for s_ in _STRIP:
        t = t.replace(s_, "")
    digits = [ch for ch in t if ch.isdigit()]
    letters = [_LATIN_LETTERS.get(ch, ch) for ch in t
               if _is_letter(ch) or ch.upper() in _LATIN_LETTERS and ch.isalpha()]
    letters = [ch for ch in letters if _is_letter(ch)]
    if len(digits) != 7 or len(letters) != 1:
        return None
    letter = letters[0].strip()
    if len(letter) != 1:
        return None
    return {"a": "".join(digits[:2]), "letter": letter, "c": "".join(digits[2:5]), "code": "".join(digits[5:7])}


def canonical_from_parts(a: str, letter: str, c: str, code: str) -> str:
    return f"{en_digits(a)}-{normalize_char(letter)}-{en_digits(c)}-{en_digits(code)}"
