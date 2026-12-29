#!/usr/bin/env python3
"""Regression tests for the single-photo (upload) decision policy (v1.25.2).

  python3 tests/single_frame_policy.py

One uploaded photo used to be confirmed by a hard-coded relaxed check even when
its score was below the operator's `min_score`; the dashboard upload button sends
`single=1` with `mode=live`, so such a photo could log an event. These tests pin
the current rule: single-photo mode uses the voter's own thresholds, `min_score`
included, and stays «در انتظار» below them.
"""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="par-single-policy-")
os.environ["PARKING_DB"] = os.path.join(TMP, "audit.db")
os.environ.setdefault("AUTOUPDATE_ENABLED", "0")
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(TMP, "yolo"))
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np                                          # noqa: E402

from lpr_core import CharBox, PlateResult, compose_plate     # noqa: E402
import server                                               # noqa: E402

FRAME = np.zeros((120, 200, 3), dtype=np.uint8)


def make_result(key: str, char_conf: float, plate_conf: float) -> PlateResult:
    labels = list(key.replace("-", ""))
    chars = [CharBox(label=x, conf=char_conf, box=(i * 20, 0, i * 20 + 15, 30)) for i, x in enumerate(labels)]
    pretty, canonical = compose_plate(chars)
    r = PlateResult(plate=pretty, canonical=canonical, chars=chars, plate_conf=plate_conf)
    r.plate_box = (10, 10, 110, 40)
    return r


def score_of(r: PlateResult) -> float:
    return 0.6 * (sum(c.conf for c in r.chars) / len(r.chars)) + 0.4 * r.plate_conf


class SingleFramePolicyTest(unittest.TestCase):
    def setUp(self):
        self._orig_read = server._reader_read_all
        server._plate_cache.clear()
        self.plate = make_result("12-د-674-13", char_conf=0.60, plate_conf=0.50)   # score ~0.56
        self.assertLess(score_of(self.plate), 0.62)
        self.assertEqual(float(server.db.settings().get("min_score", "0.62")), 0.62)

    def tearDown(self):
        server._reader_read_all = self._orig_read
        server.db.set_setting("min_score", "0.62")

    def run_single(self, results, commit=False):
        server._reader_read_all = lambda img, background, session: [r for r in results]
        return server._run_pipeline_inner(FRAME, "policy-" + self.id(), "audit", commit, single=True)

    def events(self):
        return list(server.db.events(limit=50))

    def test_low_score_photo_stays_pending(self):
        before = len(self.events())
        out = self.run_single([self.plate], commit=True)
        read = out["read"]
        self.assertEqual(read["status"], "pending", "a below-threshold photo must not confirm")
        self.assertIsNone(out.get("decision"), "no decision for an unconfirmed read")
        self.assertEqual(len(self.events()), before, "no event may be written")

    def test_low_score_photo_confirms_when_operator_lowers_gate(self):
        server.db.set_setting("min_score", "0.45")
        out = self.run_single([self.plate], commit=False)
        self.assertEqual(out["read"]["status"], "confirmed")
        self.assertIsNotNone(out.get("decision"))

    def test_extra_plates_follow_the_same_gate(self):
        strong = make_result("28-ی-689-23", char_conf=0.9, plate_conf=0.9)
        weak = make_result("66-ل-483-13", char_conf=0.60, plate_conf=0.50)
        weak.plate_box = (400, 10, 500, 40)                       # a different car in the photo
        out = self.run_single([strong, weak], commit=True)
        self.assertEqual(out["read"]["status"], "confirmed")
        extras = out.get("extra_plates") or []
        self.assertEqual(len(extras), 1)
        self.assertFalse(extras[0]["confirmed"], "a weak second plate must not be confirmed")
        self.assertIsNone(extras[0].get("decision"))
        keys = [e.get("plate_key") for e in self.events()]
        self.assertNotIn(weak.canonical, keys)

    def test_char_threshold_is_the_voter_default(self):
        edge = make_result("12-د-674-13", char_conf=0.52, plate_conf=0.95)   # one char under 0.55
        out = self.run_single([edge], commit=False)
        self.assertNotEqual(out["read"]["status"], "confirmed")
        self.assertIsNone(out.get("decision"))


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
