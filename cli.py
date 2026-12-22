#!/usr/bin/env python3
"""
cli.py — read plates from image files without the web UI.

  python cli.py models/car_a.jpg            # read one or more photos
  python cli.py photo.jpg --json            # machine-readable output
  python cli.py photo.jpg --classifier      # also run the CharCNN second opinion
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

from lpr_core import PlateReader
from plate_rules import check as check_plate


def main() -> int:
    ap = argparse.ArgumentParser(description="خواندن پلاک ایرانی از فایل تصویر")
    ap.add_argument("images", nargs="+", help="مسیر تصویر(ها)")
    ap.add_argument("--json", action="store_true", help="خروجی JSON")
    ap.add_argument("--classifier", action="store_true", help="اجرای CharCNN به‌عنوان نظر دوم")
    ap.add_argument("--no-vehicle", action="store_true", help="بدون تشخیص خودرو (سریع‌تر)")
    ap.add_argument("-o", "--out", help="ذخیره تصویر حاشیه‌نویسی‌شده")
    args = ap.parse_args()

    reader = PlateReader(use_vehicle_detector=not args.no_vehicle, use_classifier=args.classifier)
    rc = 0
    results = []
    for path in args.images:
        img = cv2.imread(str(path))
        if img is None:
            print(f"✗ {path}: تصویر قابل خواندن نیست", file=sys.stderr)
            rc = 1
            continue
        res = reader.read(img)
        chk = check_plate(res.canonical) if res.canonical else None
        results.append({"file": path, **res.to_dict(),
                        "grammar": None if chk is None else {
                            "ok": chk.ok, "type": chk.plate_type, "province": chk.province,
                            "errors": chk.errors, "warnings": chk.warnings}})
        if args.out:
            cv2.imwrite(args.out, reader.annotate(img, res))
        if not args.json:
            print(f"── {path}")
            print(f"   پلاک        : {res.plate or '—'}")
            print(f"   کلید        : {res.canonical or '—'}")
            print(f"   اطمینان پلاک: {res.plate_conf:.2f}")
            if chk:
                print(f"   نوع/استان   : {chk.plate_type} / {chk.province or 'نامشخص'}")
                for e in chk.errors:
                    print(f"   ✗ {e}")
                for w in chk.warnings:
                    print(f"   ! {w}")
            for c in res.chars:
                extra = f" | CharCNN: {c.classifier_label} ({c.classifier_conf:.2f})" \
                    if c.classifier_label and args.classifier else ""
                print(f"     {c.label} {c.conf:.2f}{extra}")
            if res.error:
                print(f"   خطا: {res.error}")
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
