"""Calibrate from independent 16-ADC packets and inspect the actual physics frame."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from mese.commands import command
from mese.controls.router import Conflict
from mese.hand.wire import Frame
from mese.hardware import Batch, Endpoint, HybridHub
from mese.runtime import Runtime


class Link:
    frame = None
    board = Endpoint("TEST", "H16", "offline-synthetic")

    def configure(self, *args):
        pass

    def close(self):
        pass

    def poll(self):
        frame, self.frame = self.frame, None
        return Batch(endpoint=self.board, fmt="H16", frames=(frame,) if frame else ())


class GuideTest(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.root = Path(data.name)
        self.rt = Runtime(data.name, False, standby=True)
        self.addCleanup(self.rt.close)
        self.clock = 0
        self.link = Link()
        self.rt.hardware = HybridHub(
            self.root / "profiles", transport=self.link, clock=lambda: self.clock
        )
        self.h = self.rt.hardware
        self.i = 0
        self.wait(1.7)
        self.hw("accept", id=self.h.snapshot()["prompt"]["id"])

    def hw(self, op, **args):
        return command(self.rt, {"op": "hardware", "data": {"op": op, **args}})

    def cal(self, phase="start", **args):
        return self.hw("calibrate", phase=phase, **args)

    def push(self, vals):
        # 50 Hz sensor, processed at a 200 Hz simulation tick.
        self.i += 1
        self.link.frame = Frame(
            self.i / 50, tuple([0] * 6 + list(vals) + [0] * 7), self.i, self.i / 50
        )
        for k in range(4):
            self.clock = self.i / 50 + k * 0.005
            self.rt.tick()

    def wait(self, seconds, start=0, end=None, *, still_tip=False, still_base=False, side=False):
        if end is None:
            end = start
        count = round(seconds * 50)
        for i in range(count):
            q = start + (end - start) * (i + 1) / count
            a, b = (0 if still_base else q), (0 if still_tip else q)
            noise = round(2 * math.cos(self.i * 1.35))
            self.push(
                (
                    1250 + round(q * 160 if side else 0) + noise,
                    1100 + round(a * 248) - noise,
                    1400 - round(227 * (1 - abs(b * 2 - 1))) + noise,
                )
            )

    def status(self):
        return json.loads(json.dumps(self.h.snapshot(), allow_nan=False))["calibration"]

    def sweep(self, **kwargs):
        self.wait(0.72)
        self.wait(2.4, 0, 1, **kwargs)
        self.wait(1.25, 1, **kwargs)
        return self.status()

    def test_idle_automatic_follow_stops_at_one_attempt(self):
        self.assertTrue(self.rt.paused)
        self.assertEqual(self.rt.seq, 1)
        self.cal(method="auto")
        g = self.sweep()
        self.assertEqual((g["stage"], g["saved"]), ("saved", [8, 9]))
        self.assertTrue(g["rows"][1]["folded"])
        self.assertIsNone(self.h.snapshot()["sweep"])
        self.assertFalse(self.rt.paused)
        self.assertEqual(
            self.rt.frame["input"]["axisSources"], ["sim"] * 3 + ["serial"] + ["sim"] * 2
        )
        closed = self.rt.frame
        self.assertGreater(closed["target"][3], 0.8)
        self.wait(1.1, 1, 0)
        self.wait(0.6, 0)
        opened = self.rt.frame
        self.assertLess(opened["target"][3], 0.12)
        self.assertGreater(
            opened["wearer"]["points"][12][1] - closed["wearer"]["points"][12][1], 75
        )
        self.assertGreater(closed["world"]["measured"][3] - opened["world"]["measured"][3], 0.22)
        self.assertEqual(self.status()["id"], g["id"])
        self.assertEqual(self.status()["elapsed"], g["elapsed"])
        self.assertTrue(list((self.root / "profiles").rglob("*.json")))

    def test_incomplete_coverage_needs_separate_confirmation(self):
        before = self.h.snapshot()["profileVersion"]
        self.cal(method="auto")
        g = self.sweep(still_tip=True)
        self.assertEqual(g["stage"], "partial")
        self.assertEqual(g["passed"], [8])
        self.assertIn("变化不足", g["rows"][1]["reason"])
        self.assertEqual(self.h.snapshot()["profileVersion"], before)
        with self.assertRaises(ValueError):
            self.cal("apply", id=g["id"] + 1)
        self.cal("apply", id=g["id"])
        self.wait(0.45, 1, still_tip=True)
        self.assertEqual(self.h.snapshot()["active"], [8])
        self.assertEqual(self.h.snapshot()["awaiting"], [7, 9])
        self.assertEqual(self.status()["stage"], "saved")

    def test_no_endpoint_no_retry_and_no_write(self):
        before = self.h.snapshot()["profileVersion"]
        self.cal(method="auto")
        self.wait(14)
        g = self.status()
        self.assertEqual(g["stage"], "failed")
        self.assertTrue(all("变化量不足" in row["reason"] for row in g["rows"]))
        self.assertLessEqual(g["elapsed"], 12.05)
        self.assertEqual(before, self.h.snapshot()["profileVersion"])
        self.assertIsNone(self.h.snapshot()["sweep"])
        self.assertTrue(self.rt.paused)
        self.assertEqual(self.rt.seq, 1)

    def test_deadline_is_not_an_early_confirmation(self):
        before = self.h.snapshot()["profileVersion"]
        self.cal(method="auto")
        self.wait(10.0)
        self.wait(1.48, 0, 1)
        self.wait(0.55, 1)
        g = self.status()
        self.assertEqual(g["stage"], "failed")
        self.assertGreaterEqual(g["holdMs"], 220)
        self.assertLess(g["holdMs"], 800)
        self.assertTrue(all("0.8 秒" in row["reason"] for row in g["rows"]))
        self.assertEqual(self.h.snapshot()["profileVersion"], before)
        self.assertTrue(self.rt.paused)

    def test_manual_three_points_include_peak(self):
        self.cal(method="manual")
        with self.assertRaises(ValueError):
            self.cal("point", point="start")
        self.wait(0.64)
        self.cal("point", point="start")
        self.wait(0.67, 0, 0.5)
        self.wait(0.47, 0.5)
        self.cal("point", point="middle")
        self.wait(0.68, 0.5, 1)
        self.wait(0.51, 1)
        self.cal("point", point="end")
        g = self.status()
        self.assertTrue(g["hasMid"])
        self.assertEqual(g["saved"], [8, 9])
        self.wait(0.4, 1)
        self.assertEqual(self.h.snapshot()["active"], [8, 9])
        self.assertGreater(self.rt.frame["axes"][3], 0.8)
        self.assertFalse(self.rt.paused)

    def test_fold_without_partner_rejected(self):
        self.cal(method="auto", ports=[9])
        g = self.sweep()
        self.assertEqual(g["stage"], "failed")
        self.assertIn("单调参考", g["rows"][0]["reason"])
        self.assertEqual(self.h.snapshot()["active"], [])

    def test_manual_side_preserves_flexion(self):
        self.cal(method="auto")
        self.sweep()
        flex = self.h.export_profile()["sensors"][7:9]
        self.wait(1, 1, 0)
        self.wait(0.6)
        self.cal(method="manual", spread=True)
        self.wait(0.6)
        self.cal("point", point="start")
        self.wait(1.3, 0, 1, side=True)
        self.wait(0.6, 1, side=True)
        self.cal("point", point="end")
        self.wait(0.6, 1, side=True)
        self.assertEqual(self.status()["saved"], [7])
        self.assertEqual(self.h.snapshot()["active"], [7, 8, 9])
        self.assertEqual(self.h.export_profile()["sensors"][7:9], flex)
        last = self.rt.frame
        self.assertGreater(last["roles"][6], 0.87)
        self.assertEqual(last["input"]["sources"][6], "serial")

    def test_disconnect_aborts_and_cancel_prevents_late_write(self):
        self.cal(method="manual")
        attempt = self.status()["id"]
        self.cal("cancel")
        self.cal(method="manual")
        self.wait(0.62)
        with self.assertRaises(ValueError):
            self.cal("point", point="start", id=attempt)
        self.clock += 0.5
        self.rt.tick()
        self.assertEqual(self.status()["stage"], "failed")
        self.assertIn("断开", self.status()["note"])

    def test_pin_selection_capture_and_test_control_conflicts(self):
        self.cal(method="manual")
        with self.assertRaises(Conflict):
            self.rt.record("blocked", True)
        with self.assertRaises(Conflict):
            command(self.rt, {"op": "mode", "mode": "grasp"})
        with self.assertRaises(ValueError):
            self.hw("testPose", value=0.5)
        self.cal("cancel")
        self.rt.record("hold")
        with self.assertRaises(Conflict):
            self.cal(method="auto")

    def test_still_manual_expires(self):
        self.cal(method="manual")
        self.wait(1)
        self.cal("point", point="start")
        self.wait(60.2)
        self.assertEqual(self.status()["stage"], "failed")
        self.assertIsNone(self.h.snapshot()["sweep"])
