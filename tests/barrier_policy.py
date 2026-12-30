#!/usr/bin/env python3
"""Regression tests for the per-barrier automatic-open status policy.

Run directly with: python3 tests/barrier_policy.py
No hardware is required; the live-settings check uses the SIM transport.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import barrier as bmod
from barrier import BarrierManager, sanitize_barriers


class FakeErrLog:
    def __init__(self):
        self.logs = []

    def add(self, title, message, *args, code=None, severity=None, **kwargs):
        self.logs.append((title, message, code or severity))


class FakeController:
    def __init__(self, policy=(1,), direction="both", barrier_id="fake"):
        self.auto_open_statuses = tuple(policy)
        self.open_direction = direction
        self.barrier_id = barrier_id
        self.name = barrier_id
        self.calls = []

    def request_open(self, source=""):
        self.calls.append(("open", source))

    def request_close(self, source=""):
        self.calls.append(("close", source))

    def request_stop(self, source=""):
        self.calls.append(("stop", source))

    def can_control(self):
        return True

    def status(self):
        return {"id": self.barrier_id, "state": "closed"}


class FakeDB:
    def __init__(self, settings):
        self._settings = settings

    def settings(self):
        return dict(self._settings)


def manager_for(*controllers):
    mgr = BarrierManager(None, FakeErrLog())
    mgr._by_camera = {index: ctl for index, ctl in enumerate(controllers, 1)}
    return mgr


def decision(mgr, camera, status, direction="entry", plate="PLATE"):
    mgr.on_decision(camera, direction, status == 1, plate, status=status)


class BarrierPolicyTests(unittest.TestCase):
    def test_sanitize_defaults_and_valid_policies(self):
        rows = sanitize_barriers(json.dumps([
            {"id": "old", "port": "SIM"},
            {"id": "denied", "port": "SIM", "auto_open_statuses": [0]},
            {"id": "allowed-denied", "port": "SIM", "auto_open_statuses": [1, "0", 0]},
            {"id": "unregistered", "port": "SIM", "auto_open_statuses": "2, 1"},
            {"id": "all", "port": "SIM", "auto_open_statuses": [2, 1, 0, 2]},
        ]))
        self.assertEqual(rows[0]["auto_open_statuses"], [1])
        self.assertEqual(rows[1]["auto_open_statuses"], [0])
        self.assertEqual(rows[2]["auto_open_statuses"], [0, 1])
        self.assertEqual(rows[3]["auto_open_statuses"], [1, 2])
        self.assertEqual(rows[4]["auto_open_statuses"], [0, 1, 2])

    def test_invalid_or_empty_policy_falls_back_to_allowed_only(self):
        bad_values = [
            None, [], "", "[]", "[0,", [3], [-1], [True], [1.5],
            {"value": 1}, "yes", [None],
        ]
        for value in bad_values:
            with self.subTest(value=value):
                row = sanitize_barriers(json.dumps([
                    {"id": "x", "port": "SIM", "auto_open_statuses": value},
                ]))[0]
                self.assertEqual(row["auto_open_statuses"], [1])

    def test_each_status_and_per_barrier_isolation(self):
        allowed = FakeController((1,), barrier_id="allowed")
        denied = FakeController((0,), barrier_id="denied")
        unregistered = FakeController((2,), barrier_id="unregistered")
        allowed_denied = FakeController((0, 1), barrier_id="allowed-denied")
        all_statuses = FakeController((0, 1, 2), barrier_id="all")
        mgr = manager_for(allowed, denied, unregistered, allowed_denied, all_statuses)
        controllers = [allowed, denied, unregistered, allowed_denied, all_statuses]

        for camera, ctl in enumerate(controllers, 1):
            for status in (0, 1, 2):
                with self.subTest(barrier=ctl.barrier_id, status=status):
                    ctl.calls.clear()
                    decision(mgr, camera, status)
                    expected = status in ctl.auto_open_statuses
                    self.assertEqual(bool(ctl.calls), expected)
                    if expected and status != 1:
                        self.assertTrue(ctl.calls[0][1].startswith(f"decision:{status}:"))

        # A decision for one camera must not use another barrier's policy.
        for ctl in controllers:
            ctl.calls.clear()
        decision(mgr, 2, 0)
        self.assertEqual([c.calls for c in controllers], [[], [("open", "decision:0:PLATE")], [], [], []])

    def test_legacy_numeric_and_malformed_decisions(self):
        ctl = FakeController((0, 1, 2))
        mgr = manager_for(ctl)

        # Old boolean callers remain safe: false cannot mean "open denied plates".
        mgr.on_decision(1, "entry", False, "OLD-DENIED")
        self.assertEqual(ctl.calls, [])
        mgr.on_decision(1, "entry", True, "OLD-ALLOWED")
        self.assertEqual(ctl.calls, [("open", "plate:OLD-ALLOWED")])

        # New callers can pass the actual status as the third argument too.
        ctl.calls.clear()
        mgr.on_decision(1, "entry", 0, "DENIED")
        mgr.on_decision(1, "entry", 2, "UNREGISTERED")
        self.assertEqual([call[1] for call in ctl.calls],
                         ["decision:0:DENIED", "decision:2:UNREGISTERED"])

        ctl.calls.clear()
        decision(mgr, 1, 0)
        # Contradictory boolean/status pairs are rejected.
        mgr.on_decision(1, "entry", True, "BAD", status=0)
        mgr.on_decision(1, "entry", False, "BAD", status=1)
        for bad_status in (3, -1, "bad", 1.5, True):
            mgr.on_decision(1, "entry", False, "BAD", status=bad_status)
        self.assertEqual(ctl.calls, [("open", "decision:0:PLATE")])

    def test_direction_filter_still_applies_to_selected_statuses(self):
        entry = FakeController((0, 1, 2), direction="entry")
        both = FakeController((0, 1, 2), direction="both")
        mgr = manager_for(entry, both)
        decision(mgr, 1, 0, direction="exit")
        decision(mgr, 1, 0, direction="entry")
        decision(mgr, 2, 2, direction="exit")
        self.assertEqual(entry.calls, [("open", "decision:0:PLATE")])
        self.assertEqual(both.calls, [("open", "decision:2:PLATE")])

    def test_manual_open_close_stop_do_not_consult_policy(self):
        ctl = FakeController((), barrier_id="manual")
        mgr = BarrierManager(None, FakeErrLog())
        mgr._controllers = {"manual": ctl}
        decision(mgr, 1, 0)  # no camera mapping; automatic path is irrelevant
        ctl.calls.clear()
        mgr.manual("manual", "open")
        mgr.manual("manual", "close")
        mgr.manual("manual", "stop")
        self.assertEqual(ctl.calls, [("open", "manual"), ("close", "manual"), ("stop", "manual")])

    def test_live_settings_update_preserves_controller_and_camera_mapping(self):
        settings = {
            "barrier_enabled": "1",
            "barriers_json": json.dumps([{
                "id": "live", "name": "زنده", "port": "SIM", "baud": 115200,
                "cameras": [5], "feedback": False, "armed": True,
                "auto_open_statuses": [1],
            }]),
        }
        db = FakeDB(settings)
        mgr = BarrierManager(db, FakeErrLog())
        try:
            mgr.apply_settings()
            ctl = mgr._controllers["live"]
            self.assertEqual(ctl.auto_open_statuses, (1,))
            settings["barriers_json"] = json.dumps([{
                "id": "live", "name": "زنده", "port": "SIM", "baud": 115200,
                "cameras": [5], "feedback": False, "armed": True,
                "auto_open_statuses": [0, 2],
            }])
            mgr.apply_settings()
            self.assertIs(mgr._controllers["live"], ctl)
            self.assertEqual(ctl.auto_open_statuses, (0, 2))
            self.assertEqual(ctl.status()["auto_open_statuses"], [0, 2])
            self.assertIs(mgr._by_camera[5], ctl)
        finally:
            for ctl in list(mgr._controllers.values()):
                ctl.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
