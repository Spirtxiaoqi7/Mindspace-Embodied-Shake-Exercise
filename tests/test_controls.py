"""Domain arbitration and observations, without a robot or ML framework."""

import unittest
from math import inf, nan

from mese.controls.router import Conflict, Router
from mese.controls.sensors import Sensors


class ArbitrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 5
        self.router = Router(
            [{"name": "elbow", "min": -2, "max": 2, "home": -0.5}], clock=lambda: self.now
        )
        self.ref = {"run": "run1", "seq": 101, "epoch": 2}

    def packet(self, action, name="test", ttl=500):
        return {
            "adapter": "vla",
            "client": name,
            "ttlMs": ttl,
            "observation": dict(self.ref),
            "payload": {"action": action},
        }

    def test_conflict_cannot_partially_commit_or_consume_observation(self):
        r = self.router
        first = r.submit(self.packet({"body": {"elbow": 0.7}}), self.ref, 0)
        d = self.packet({"hand": [0.2] * 6, "body": {"elbow": 0.1}}, "second")
        with self.assertRaises(Conflict):
            r.submit(d, self.ref, 0)
        self.assertEqual(list(r.snapshot()), ["body"])
        self.assertEqual(r.snapshot()["body"]["event"], first["id"])
        self.assertEqual(r.resolve("body", None), {"elbow": 0.7})
        self.assertNotIn("vla/second", r.last)
        r.release(101, ["body"])
        r.submit(d, self.ref, 0.05)
        self.assertEqual(set(r.snapshot()), {"hand", "body"})
        with self.assertRaises(Conflict):
            r.submit(d, self.ref, 0.1)

    def test_reject_stale_future_wrong_session_and_invalid_values(self):
        r = self.router
        for changes, age in [
            ({"run": "other"}, 0),
            ({"epoch": 1}, 0),
            ({"seq": 102}, 0),
            ({}, 2.01),
            ({}, None),
        ]:
            p = self.packet({"lift": 1})
            p["observation"].update(changes)
            with self.assertRaises(Conflict):
                r.submit(p, self.ref, age)
        for action in (
            {"hand": [0, 1]},
            {"lift": True},
            {"hand": [1, 1, 1, 1, 1, nan]},
            {"body": {"elbow": inf}},
            {"body": {"wrong": 0}},
            {"lift": 0, "other": 0},
            {"body": {"elbow": 2.1}},
        ):
            with self.assertRaises(ValueError):
                r.submit(self.packet(action), self.ref, 0)
        self.assertEqual(r.snapshot(), {})
        self.assertEqual(len(r.log), 0)

    def test_domains_expire_independently_on_wall_clock(self):
        r = self.router
        r.submit(self.packet({"lift": 0.3}, ttl=50), self.ref, 0)
        r.submit(self.packet({"hand": [0.1] * 6}, name="peer"), self.ref, 0)
        self.now += 0.055
        r.expire(101)
        self.assertEqual(r.resolve("lift", 0.9), 0.9)
        self.assertEqual(r.resolve("hand", []), [0.1] * 6)
        self.now += 0.5
        r.expire(101)
        self.assertEqual(r.snapshot(), {})

    def test_prediction_with_reset_and_delay(self):
        r = self.router
        p = self.packet({"lift": 0.2})
        p["adapter"] = "wam"
        p["payload"]["prediction"] = {"heightMm": 31.0, "afterMs": 50}
        event = r.submit(p, self.ref, 0)
        r.evaluate(110, 32)
        self.assertIsNone(r.score)
        r.evaluate(111, 38)
        self.assertEqual((r.score["actionId"], r.score["errorMm"]), (event["id"], 7))
        r.reset(112)
        self.assertIsNone(r.score)


class ObservationTests(unittest.TestCase):
    def test_disable_discards_queued_and_cached_samples(self):
        sensors = Sensors()
        gps = {"kind": "gps", "device": "synthetic", "tUs": 3, "value": {"lat": 0, "lon": 0}}
        with self.assertRaises(ValueError):
            sensors.push(gps)
        sensors.configure("gps", True)
        sensors.push(gps)
        with self.assertRaises(ValueError):
            sensors.push(gps)
        sensors.configure("gps", False)
        self.assertEqual(sensors.drain(), [])
        self.assertEqual(sensors.fresh(), {})
        self.assertIsNone(sensors.snapshot()["gps"]["sample"])

    def test_invalid_sample_does_not_consume_timestamp(self):
        sensors = Sensors()
        sensors.configure("imu", True)
        packet = {
            "kind": "imu",
            "device": "test",
            "tUs": 100,
            "value": {"quaternion": [1, 1, 0, 0]},
        }
        with self.assertRaises(ValueError):
            sensors.push(packet)
        packet["value"]["quaternion"] = [1, 0, 0, 0]
        self.assertEqual(sensors.push(packet), 1)
