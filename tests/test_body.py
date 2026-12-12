"""CPU contract and mechanics checks. Does not connect to any device."""

import json
import math
import unittest

import numpy as np

from mese.body import BodyWorld
from mese.body.audit import OPEN, mesh_fit, post_check, wrist_fit


class BodyTests(unittest.TestCase):
    def setUp(self):
        self.body = BodyWorld()
        self.spec = self.body.spec()

    def test_api_contract(self):
        rows = self.spec["joints"]
        self.assertEqual(len({j["name"] for j in rows}), 29)
        self.assertEqual({j["group"] for j in rows}, {g["id"] for g in self.spec["groups"]})
        state = self.body.snapshot()
        self.assertEqual(len(state["q"]), len(state["target"]))
        self.assertEqual(len(state["poses"]), len(self.spec["links"]))
        self.assertEqual(len(self.spec["links"]), 42)
        self.assertEqual(len(state["hand"]), 6)
        for key in ["rightWrist", "rightPalm"]:
            mount = self.spec[key]
            self.assertEqual(self.spec["links"][mount["index"]], mount["name"])
        for j, q in zip(rows, state["target"], strict=True):
            self.assertEqual(self.spec["links"][j["linkIndex"]], j["link"])
            self.assertEqual(j["unit"], "rad")
            self.assertTrue(j["min"] <= q == j["home"] <= j["max"])
        json.dumps([self.spec, state], allow_nan=False)

    def test_sparse_atomic_and_isolated(self):
        other = BodyWorld()
        baseline = other.snapshot()["target"]
        self.body.apply({"right_elbow_joint": 0.21})
        issued = self.body.snapshot()["target"]
        self.assertEqual(sum(a != b for a, b in zip(baseline, issued, strict=True)), 1)
        self.assertEqual(other.snapshot()["target"], baseline)
        for bad in (
            {"typo": 0},
            {"waist_pitch_joint": 0.53},
            {"waist_roll_joint": True},
            {"left_elbow_joint": math.nan},
            {"right_elbow_joint": math.inf},
        ):
            with self.assertRaises(ValueError):
                self.body.apply({"waist_yaw_joint": 0.7, **bad})
            self.assertEqual(self.body.snapshot()["target"], issued)
        self.body.reset()
        self.assertEqual(self.body.snapshot()["target"], baseline)

    def test_elapsed_time_and_rejected_inputs(self):
        for elapsed, axes in (
            (-0.02, OPEN),
            (math.nan, OPEN),
            (0.005, [1.0] * 5),
            (0.005, [1.01] * 6),
            (0.005, [math.inf] * 6),
            (0.005, ["1"] * 6),
        ):
            with self.assertRaises(ValueError):
                self.body.step(elapsed, axes)
        self.assertEqual(self.body.snapshot()["time"], 0)
        for _ in range(10):
            self.body.step(0.0005, OPEN)
        self.assertAlmostEqual(self.body.snapshot()["time"], 0.005)

    def test_neutral_stance_and_gravity(self):
        self.body.step(0.8, OPEN)
        state = self.body.snapshot()
        self.assertEqual(self.spec["gravity"], [0.0, 0.0, -9.81])
        self.assertEqual({c["a"] for c in state["contacts"]}, {"floor"})
        self.assertEqual(
            {c["b"] for c in state["contacts"]}, {"left_ankle_roll_link", "right_ankle_roll_link"}
        )
        self.assertTrue(all(0 < c["force_n"] and c["depth_mm"] < 0.05 for c in state["contacts"]))
        # A kinematic puppet would track the targets exactly under gravity.
        drift = max(abs(q - u) for q, u in zip(state["q"], state["target"], strict=True))
        self.assertTrue(0.0001 < drift < 0.02)

    def test_coordinated_limits_and_articulated_hand(self):
        self.body.apply(
            {
                "left_elbow_joint": 0.68,
                "right_elbow_joint": 0.9,
                "right_wrist_roll_joint": -0.4,
                "waist_yaw_joint": 0.2,
                "right_hip_pitch_joint": -0.5,
                "right_knee_joint": 0.9,
                "right_ankle_pitch_joint": -0.4,
            }
        )
        axes = [0.2, 0.3, 0.2, 0.4, 0.6, 0.75]
        self.body.step(0.9, axes)
        state = self.body.snapshot()
        np.testing.assert_allclose(state["q"], state["target"], atol=0.025)
        np.testing.assert_allclose(state["hand"], axes, atol=0.02)
        self.assertGreater(self.body.d.body("right_ankle_roll_link").xpos[2], 0.08)
        self.assertEqual({c["b"] for c in state["contacts"]}, {"left_ankle_roll_link"})
        wrist = wrist_fit(self.body)
        self.assertLess(wrist["translation_error_m"], 1e-8)
        self.assertLess(wrist["rotation_matrix_error"], 1e-6)
        self.assertTrue(0 < wrist["convex_clearance_mm"] < 0.02)
        self.assertAlmostEqual(wrist["isolated_wrist_kg"], 0.08457647)

    def test_closed_hand_contacts_and_release(self):
        self.body.step(0.75, [1.0] * 6)
        closed = self.body.snapshot()
        self.assertTrue(any("rh_thumb_distal" in (c["a"], c["b"]) for c in closed["contacts"]))
        self.assertLess(closed["hand"][0], 0.95)
        self.body.step(0.75, OPEN)
        self.assertTrue(all(c["a"] == "floor" for c in self.body.snapshot()["contacts"]))

    def test_torso_blocks_shoulder_and_releases(self):
        name = "right_shoulder_roll_joint"
        self.body.apply({name: 0.3})
        self.body.step(0.6, OPEN)
        blocked = self.body.snapshot()
        self.assertTrue(
            any(
                {c["a"], c["b"]} == {"torso_link", "right_shoulder_yaw_link"}
                and c["force_n"] > 0.01
                for c in blocked["contacts"]
            )
        )
        self.assertLess(float(self.body.d.joint(name).qpos[0]), 0.15)
        self.body.apply({name: -0.25})
        self.body.step(0.6, OPEN)
        self.assertTrue(all(c["a"] == "floor" for c in self.body.snapshot()["contacts"]))

    def test_fixture_constraint_and_replay(self):
        self.body.fixture(True, 0.51, -0.18, 0.72)
        before = self.body.snapshot()
        self.body.reset()
        self.assertEqual(before["fixture"], self.body.snapshot()["fixture"])
        top = self.body.d.geom("fixture").xpos[2] + self.body.m.geom("fixture").size[1]
        self.assertAlmostEqual(top, 0.72)
        for args in [
            (True, 0.25, -0.2, 0.9),
            (True, 0.51, -0.18, 0.1),
            (1, 0.51, 0.1, 0.5),
            (True, math.nan, -0.18, 0.72),
            (True, 0.51, 0.77, 0.72),
        ]:
            with self.assertRaises(ValueError):
                self.body.fixture(*args)
            self.assertEqual(before["fixture"], self.body.snapshot()["fixture"])
        other = BodyWorld()
        self.assertFalse(other.snapshot()["fixture"]["enabled"])
        other.restore_fixture(before["fixture"])
        self.assertEqual(other.snapshot()["fixture"], before["fixture"])

    def test_visual_hulls_and_fingertip_agreement(self):
        fit = mesh_fit(self.body)
        self.assertEqual(fit["unrendered_links"], [])
        self.assertEqual(fit["g1_surfaces"], 34)
        self.assertLess(fit["max_support_error_mm"], 0.001)
        post = post_check(self.body)
        self.assertFalse(post["before"])
        self.assertEqual(
            {r["link"] for r in post["touch"]}, {"rh_index_distal", "rh_middle_distal"}
        )
        for row in post["touch"]:
            self.assertGreater(row["normal_force_n"], 0.01)
            self.assertLess(row["disagreement_mm"], 0.05)
        self.assertFalse(post["released"])


if __name__ == "__main__":
    unittest.main()
