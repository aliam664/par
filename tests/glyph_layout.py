#!/usr/bin/env python3
"""Regression tests for the 8-box layout fit (v1.25.4).

  python3 tests/glyph_layout.py

An Iranian plate is 7 digits + 1 letter. On slightly blurred or half-size frames the
character detector sometimes returns a 9th box (a misread of the plate border or the
dash, e.g. a trailing «۰» with low confidence) and the whole — otherwise correct —
read used to be discarded. `fit_plate_layout` now keeps the confidence-best 8 boxes
that fit the layout, and refuses to pick when two candidates are too close.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lpr_core import CharBox, PlateReader, compose_plate, fit_plate_layout      # noqa: E402


def boxes(labels, confs=None, width=18):
    confs = confs or [0.8] * len(labels)
    out = []
    for i, (label, conf) in enumerate(zip(labels, confs)):
        x = i * width
        out.append(CharBox(label=label, conf=conf, box=(x, 0, x + width - 3, 40)))
    return out


class LayoutFitTest(unittest.TestCase):
    def canon(self, chars):
        _pretty, key = compose_plate(chars)
        return key

    def test_trailing_spurious_glyph_is_dropped(self):
        """The real failure: 9 boxes, the last one a low-confidence «۰»."""
        chars = boxes(list("97و35353") + ["0"], [0.79, 0.75, 0.79, 0.77, 0.77, 0.80, 0.78, 0.77, 0.57])
        self.assertEqual(len(chars), 9)
        kept = fit_plate_layout(chars)
        self.assertEqual(len(kept), 8)
        self.assertEqual(self.canon(kept), "97-و-353-53")

    def test_leading_spurious_glyph_is_dropped(self):
        chars = boxes(["5"] + list("97و35353"), [0.40] + [0.85] * 8)
        kept = fit_plate_layout(chars)
        self.assertEqual(self.canon(kept), "97-و-353-53")

    def test_ambiguous_extras_are_not_guessed(self):
        """Two possible 8-box readings with almost the same score -> stay unread."""
        # a duplicated «۳» in the middle: keeping either copy still fits the layout
        # and the two scores are within the tie margin
        chars = boxes(list("97و") + ["3", "3"] + list("5353"),
                      [0.79, 0.79, 0.79, 0.78, 0.77, 0.78, 0.78, 0.78, 0.78])
        kept = fit_plate_layout(chars)
        self.assertEqual(len(kept), 9, "ambiguous read must be left untouched")
        self.assertEqual(self.canon(kept), "")

    def test_eight_or_fewer_boxes_are_untouched(self):
        eight = boxes(list("97و35353"))
        self.assertEqual(fit_plate_layout(eight), eight)
        six = boxes(list("97و353"))
        self.assertEqual(fit_plate_layout(six), six)

    def test_no_valid_subset_is_untouched(self):
        nine_digits = boxes(list("123456789"))
        kept = fit_plate_layout(nine_digits)
        self.assertEqual(len(kept), 9)
        self.assertEqual(self.canon(kept), "")

    def test_letter_in_the_wrong_slot_is_not_guessed(self):
        # the only letter sits in slot 1; dropping it leaves 8 digits -> no subset fits
        chars = boxes(["1", "د", "2", "3", "4", "5", "6", "7", "8"])
        kept = fit_plate_layout(chars)
        self.assertEqual(len(kept), 9)
        self.assertEqual(self.canon(kept), "")

    def test_reader_turns_nine_boxes_into_a_read(self):
        """Full reader path with a stubbed character model (no weights needed)."""
        import numpy as np

        labels = list("97و35353") + ["0"]
        confs = [0.79, 0.75, 0.79, 0.77, 0.77, 0.80, 0.78, 0.77, 0.57]
        char_names = {i: ch for i, ch in enumerate("0123456789")}
        char_names[10] = "و"
        classes = [list(char_names.values()).index(ch) for ch in labels]

        class _Arr(list):                 # ultralytics boxes are numpy arrays
            def tolist(self):
                return list(self)

        class _Boxes:
            xyxy = _Arr([_Arr([i * 25, 5, i * 25 + 22, 55]) for i in range(len(labels))])
            conf = _Arr(confs)
            cls = _Arr(classes)

            def __len__(self):
                return len(self.xyxy)

        class _Res:
            boxes = _Boxes()

        class _Char:
            names = char_names

            def predict(self, img, conf=None, verbose=False, imgsz=None):
                return [_Res()]

        reader = PlateReader.__new__(PlateReader)     # no weights, no detector
        reader.plan = {"char": 320, "vehicle": 320, "plate": 416, "retry": 0}
        reader._char = _Char()
        reader._classifier = None

        crop = np.full((60, 240, 3), 255, dtype=np.uint8)
        out = reader.read_plate_crop(crop)
        self.assertEqual(len(out.chars), 8)
        self.assertEqual(out.canonical, "97-و-353-53")

if __name__ == "__main__":
    unittest.main(verbosity=2)
