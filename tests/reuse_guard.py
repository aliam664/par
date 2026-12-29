#!/usr/bin/env python3
"""Regression tests for the 2-second read cache (v1.25.2 appearance guard).

  python3 tests/reuse_guard.py

The cache may only skip character recognition for the SAME plate: a different car
that appears in an almost identical plate box inside the reuse window must be
re-read, never served the previous car's text. No model or camera is needed — the
detector/reader are replaced by deterministic fakes.
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from lpr_core import CharBox, PlateReader, PlateResult, _looks_same_plate, compose_plate


def make_result(key: str, plate_conf: float = 0.9) -> PlateResult:
    labels = [c for c in key.replace("-", "")]
    chars = [CharBox(label=x, conf=0.9, box=(i * 20, 0, i * 20 + 15, 30)) for i, x in enumerate(labels)]
    pretty, canonical = compose_plate(chars)
    return PlateResult(plate=pretty, canonical=canonical, chars=chars, plate_conf=plate_conf)


class FakeReader(PlateReader):
    """Reader whose stage 3 is a stub: the crop's brightness picks the plate."""

    def __init__(self):
        self.plan = {"vehicle": 320, "plate": 416, "char": 320, "retry": 0}
        self.calls = 0

    def _vehicle_candidates(self, image, conf=0.40):
        return []

    def _detect_plate_boxes(self, img, conf, imgsz, offset=(0, 0), cap=24):
        return [((10, 10, 110, 40), 0.9)]

    def read_plate_crop(self, crop, conf=0.25):
        self.calls += 1
        r = make_result("12-د-674-13" if float(crop.mean()) < 80 else "28-ی-689-23")
        r.crop = crop
        return r


_RNG = np.random.default_rng(7)
# textured frames: a flat-colour patch has no fingerprint at all, and the guard
# deliberately treats "cannot compare" as "not the same" (re-read is the safe side)
DARK = (_RNG.random((80, 140, 3)) * 40).astype(np.uint8)            # -> 12-د-674-13
BRIGHT = (200 + _RNG.random((80, 140, 3)) * 30).astype(np.uint8)    # -> 28-ی-689-23


class ReuseGuardTest(unittest.TestCase):
    def test_same_frame_is_reused(self):
        reader = FakeReader()
        first = reader.read_all(DARK)[0]
        first._seen_ts = time.time()
        second = reader.read_all(DARK, reuse=[first])[0]
        self.assertEqual(reader.calls, 1, "identical frame must not be re-read")
        self.assertEqual(second.canonical, first.canonical)

    def test_different_plate_in_same_box_is_not_reused(self):
        reader = FakeReader()
        first = reader.read_all(DARK)[0]
        first._seen_ts = time.time()
        second = reader.read_all(BRIGHT, reuse=[first])[0]
        self.assertEqual(reader.calls, 2, "a different car must be re-read")
        self.assertEqual(second.canonical, "28-ی-689-23")
        self.assertNotEqual(second.canonical, first.canonical)

    def test_stale_cache_is_not_reused(self):
        reader = FakeReader()
        first = reader.read_all(DARK)[0]
        first._seen_ts = time.time() - 5.0          # older than the 2 s window
        reader.read_all(DARK, reuse=[first])
        self.assertEqual(reader.calls, 2)

    def test_missing_crop_never_counts_as_same(self):
        self.assertFalse(_looks_same_plate(DARK, None))
        self.assertFalse(_looks_same_plate(None, DARK))
        self.assertFalse(_looks_same_plate(np.zeros((0, 0, 3), dtype=np.uint8), DARK))

    def test_guard_on_real_sample_crops(self):
        """Calibration guard on the bundled photos: same plate yes, other plate no."""
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
        a_path, b_path = os.path.join(root, "car_a.jpg"), os.path.join(root, "car_b.jpg")
        if not (os.path.exists(a_path) and os.path.exists(b_path)):
            self.skipTest("sample car photos are not present")
        import cv2

        a = cv2.imread(a_path)
        b = cv2.imread(b_path)
        box_a = (313, 526, 591, 585)                 # plate box of car_a
        box_b = (376, 925, 598, 968)                 # plate box of car_b

        def box_crop(img, box):
            x1, y1, x2, y2 = box
            return img[y1:y2, x1:x2]

        base = box_crop(a, box_a)
        self.assertTrue(_looks_same_plate(base, base), "same frame")
        self.assertTrue(_looks_same_plate(box_crop(cv2.GaussianBlur(a, (9, 9), 0), box_a), base),
                        "blurred same plate")
        self.assertTrue(_looks_same_plate(box_crop(a, (box_a[0] + 4, box_a[1] + 1,
                                                       box_a[2] - 4, box_a[3] - 1)), base),
                        "same plate, box jogged 4 px")
        self.assertFalse(_looks_same_plate(box_crop(b, box_b), base), "different plate")

        # the real regression: car_b's plate pixels pasted exactly into car_a's box
        resized = cv2.resize(box_crop(b, box_b), (box_a[2] - box_a[0], box_a[3] - box_a[1]),
                             interpolation=cv2.INTER_CUBIC)
        composite = a.copy()
        composite[box_a[1]:box_a[3], box_a[0]:box_a[2]] = resized
        self.assertFalse(_looks_same_plate(box_crop(composite, box_a), base),
                         "another car in the same box must not be reused")

if __name__ == "__main__":
    unittest.main(verbosity=2)
