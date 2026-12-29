#!/usr/bin/env python3
"""Regression tests for the camera «burst» scheduler (v1.25.5).

  python3 tests/burst_scheduler.py

The worker analyses one frame per `interval_s` (default 1 s) so an idle camera
stays cheap. With four cars bumper-to-bumper a car can therefore be inside the
frame for a single analysis only — one vote, never a confirmed read. The
scheduler shortens the *next* gap to BURST_GAP_S while a plate has been seen but
not yet confirmed, and falls back to the normal interval afterwards.

Measured on the queue simulation (4 cars, 0.4 s apart, 1.2 s in frame):
  * interval 1 s without burst  -> 1/4 cars confirmed
  * interval 1 s with burst     -> 4/4 confirmed, 0.2–1.0 s after entry
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cameras import (BURST_GAP_S, BURST_MAX_FRAMES, CameraStatus,  # noqa: E402
                     schedule_gap)


class BurstSchedulerTest(unittest.TestCase):
    def test_idle_camera_uses_operator_interval(self):
        gap, left, burst = schedule_gap(1.0, None, False, False, -1)
        self.assertEqual((gap, left, burst), (1.0, -1, False))
        gap, left, burst = schedule_gap(0.4, 0.10, False, False, -1)
        self.assertAlmostEqual(gap, 0.4)          # processing is faster than the interval
        self.assertFalse(burst)

    def test_slow_pipeline_raises_the_gap(self):
        # 0.6 s pipeline => 0.69 s minimum gap even if the operator asked for 0.2 s
        gap, _left, burst = schedule_gap(0.2, 0.6, False, False, -1)
        self.assertAlmostEqual(gap, 0.69)
        self.assertFalse(burst)

    def test_pending_plate_bursts(self):
        gap, left, burst = schedule_gap(1.0, 0.13, True, False, -1)
        self.assertTrue(burst)
        self.assertLessEqual(gap, BURST_GAP_S)
        self.assertEqual(left, BURST_MAX_FRAMES - 1)

    def test_burst_is_capped_then_relaxes(self):
        left, bursts = -1, 0
        for _ in range(30):                     # a plate that never gets confirmed
            gap, left, burst = schedule_gap(1.0, 0.13, True, False, left)
            if burst:
                bursts += 1
                self.assertLessEqual(gap, BURST_GAP_S)
            else:
                self.assertEqual(left, 0)
                self.assertEqual(gap, 1.0)      # back to the normal cadence
        self.assertEqual(bursts, BURST_MAX_FRAMES)

    def test_confirmed_read_stops_the_burst(self):
        _gap, left, burst = schedule_gap(1.0, 0.13, True, False, -1)
        self.assertTrue(burst)
        gap, left, burst = schedule_gap(1.0, 0.13, False, False, left)
        self.assertFalse(burst)
        self.assertEqual((gap, left), (1.0, -1))
        # a later plate may burst again
        _gap, _left, burst = schedule_gap(1.0, 0.13, True, False, left)
        self.assertTrue(burst)

    def test_extra_plate_pending_also_bursts(self):
        gap, _left, burst = schedule_gap(1.0, 0.13, False, True, -1)
        self.assertTrue(burst)
        self.assertLessEqual(gap, BURST_GAP_S)

    def test_status_reports_burst_frames(self):
        st = CameraStatus(camera_id=7)
        st.burst_frames += 3
        self.assertEqual(st.to_dict()["burst_frames"], 3)
        self.assertEqual(CameraStatus(camera_id=7).to_dict()["burst_frames"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
