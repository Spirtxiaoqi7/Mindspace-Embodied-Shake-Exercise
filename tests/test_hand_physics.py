"""Physics checks require only the MESE Research runtime dependencies."""

import json
import math
import unittest
import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np

from mese.glove import Glove
from mese.hand.collision import POINT_LIMIT, TOUCH_N, clearance
from mese.hand.collision_audit import abrupt_close, bench_probe, trial
from mese.hand.collision_shapes import item_shapes
from mese.hand.evaluate import assess_grasp
from mese.hand.physics import (
    BASE,
    COMPONENTS,
    CONTROL_HZ,
    JOINTS,
    LINKS,
    MODEL,
    RATED_RAD_S,
    SPECS,
    SUBSTEPS,
    TIP_MARGIN,
    World,
    _hand,
)
from mese.hand.signals import stimulus


class AssetContract(unittest.TestCase):
    def test_self_contained_urdf_and_mimic(self):
        xml = (MODEL / "linkerhand_o6_right.urdf").read_text(encoding="utf-8")
        doc = ET.fromstring(xml)
        paths = {m.get("filename") for m in doc.findall(".//mesh")}
        # In-memory loading avoids ANSI-only paths in some Windows builds.
        assets = {path: (MODEL / path).read_bytes() for path in paths}
        reference = mj.MjModel.from_xml_string(xml, assets=assets)
        self.assertEqual((reference.nmesh, reference.njnt), (6, 11))
        w = World()
        self.assertEqual(list(LINKS), [link.get("name") for link in doc.findall("link")])
        self.assertEqual(w.m.neq, 5)
        for i in range(w.m.neq):
            self.assertEqual(w.m.eq_type[i], mj.mjtEq.mjEQ_JOINT)
            child = w.m.joint(w.m.eq_obj1id[i]).name
            parent = w.m.joint(w.m.eq_obj2id[i]).name
            mimic = doc.find(f"joint[@name='{child}']/mimic")
            self.assertEqual(mimic.get("joint"), parent)
            self.assertAlmostEqual(float(mimic.get("multiplier")), w.m.eq_data[i, 1])

    def test_overlay_shapes_are_solver_shapes(self):
        overlay = json.loads((MODEL / "collision.json").read_text(encoding="utf-8"))
        self.assertEqual(overlay["components"], COMPONENTS)
        self.assertEqual(overlay["links"], LINKS)
        for item, spec in SPECS.items():
            w = World(item)
            # The rim is generated with libm sin/cos. Windows and glibc can
            # disagree by one ULP. Keep all non-coordinate fields exact.
            for shape, expected in zip(overlay["objects"][item], item_shapes(spec), strict=True):
                position = expected.pop("at")
                self.assertEqual({k: v for k, v in shape.items() if k != "at"}, expected)
                np.testing.assert_array_max_ulp(shape["at"], position, maxulp=4)
                g = w.m.geom(shape["name"])
                np.testing.assert_allclose(
                    g.size[: len(shape["size"])], shape["size"], rtol=0, atol=1e-10
                )
                np.testing.assert_allclose(g.pos, shape["at"], rtol=0, atol=1e-10)
            for link, keys in COMPONENTS.items():
                for j, key in enumerate(keys):
                    geom = w.m.geom(link if not j else f"{link}__{j}")
                    self.assertEqual(int(geom.bodyid[0]), w.m.body(link).id)
                    self.assertEqual(w.m.mesh(int(geom.dataid[0])).name, key)
                    self.assertIn(geom.id, w.fingers)
                    self.assertEqual(int(geom.contype[0]), 2)
                    self.assertEqual(int(geom.conaffinity[0]), 7)
        shapes = json.loads((MODEL / "hulls.json").read_text(encoding="utf-8"))
        for key, part in overlay["parts"].items():
            self.assertEqual(part["vertices"], shapes[key])
            vertices = np.asarray(part["vertices"])
            faces = np.asarray(part["triangles"])
            a, b, c = vertices[faces].transpose(1, 0, 2)
            self.assertTrue(
                np.all(np.sum(np.cross(b - a, c - a) * (a - vertices.mean(0)), axis=1) > 0)
            )

    def test_objects_are_free_and_have_no_actuator(self):
        for name, spec in SPECS.items():
            w = World(name)
            self.assertEqual(w.m.body("item").parentid[0], 0)
            free = w.m.joint("item_free")
            self.assertEqual(free.type[0], mj.mjtJoint.mjJNT_FREE)
            self.assertNotIn(free.id, w.m.actuator_trnid[:, 0])
            self.assertEqual(w.m.nmocap, 0)
            self.assertAlmostEqual(float(w.m.body("item").mass[0]), spec["mass"])
            self.assertEqual(w.m.nu, 7)
            self.assertEqual(w.m.npair, 12)
            self.assertTrue(np.all(w.m.pair_margin == TIP_MARGIN))
            for a, b in zip(w.m.pair_geom1, w.m.pair_geom2, strict=True):
                self.assertIn(a, w.fingers)
                self.assertIn(b, w.fingers)

    def test_arm_mount_uses_exact_same_motor_order_without_lift(self):
        root = ET.fromstring(
            '<mujoco><compiler angle="radian" eulerseq="XYZ" balanceinertia="true"/>'
            "<asset/><worldbody/><equality/><actuator/></mujoco>"
        )
        _hand(root, root.find("worldbody"), (0.0, 0.0, 0.0), lift=False)
        model = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
        self.assertEqual((model.nu, model.njnt), (6, 11))
        self.assertEqual(model.body_gravcomp[model.body(BASE).id], 0)
        ref = World()
        for name in JOINTS:
            self.assertEqual(ref.m.actuator(name).id - 1, model.actuator(name).id)


class ContactSemantics(unittest.TestCase):
    def test_normalized_units_forces_and_point_budget(self):
        w = World("box")
        for tick in range(780):
            w.step(*stimulus("grasp", tick / CONTROL_HZ))
        s = w.snapshot()
        self.assertTrue(s["opposed"])
        self.assertFalse(s["onTable"])
        self.assertEqual(s["contactCount"], w.d.ncon)
        self.assertGreater(w.d.ncon, POINT_LIMIT)
        self.assertEqual(s["omittedContacts"], w.d.ncon - POINT_LIMIT)
        self.assertEqual(len(s["contactPoints"]), POINT_LIMIT)
        self.assertIn(0, s["contact"])
        self.assertGreater(len(s["contact"]), 1)
        actual_links = {
            w.m.body(w.m.geom_bodyid[g]).name
            for _, kind, force, a, b in w.contacts.points
            if kind == "grip" and force >= TOUCH_N
            for g in (a, b)
            if g in w.fingers
        }
        self.assertEqual(set(s["contactLinks"]), actual_links)
        self.assertGreater(s["gripForceN"], sum(c["forceN"] for c in s["contactPoints"]))
        force = np.zeros(6)
        total = 0.0
        for i in range(w.d.ncon):
            mj.mj_contactForce(w.m, w.d, i, force)
            total += force[0]
        self.assertAlmostEqual(s["forceN"], total, places=5)
        self.assertAlmostEqual(s["maxDepthMm"], -1000 * min(w.d.contact.dist), places=4)
        for p in s["contactPoints"]:
            self.assertEqual(p["kind"], "grip")
            self.assertAlmostEqual(np.linalg.norm(p["normal"]), 1.0, places=5)
            self.assertTrue(all(abs(v) < 1 for v in p["p"]))
            self.assertIn("item", (p["a"], p["b"]))
            self.assertEqual(p["marginMm"], 0)
        json.dumps(s, allow_nan=False)

    def test_free_rest_load_and_floor_normal(self):
        for item, spec in SPECS.items():
            w = World(item)
            for _ in range(120):
                w.step([0.0] * 6)
            s = w.snapshot()
            self.assertTrue(s["onTable"])
            self.assertEqual(s["gripForceN"], 0.0)
            self.assertAlmostEqual(s["itemBenchForceN"], spec["mass"] * 9.81, places=4)
            self.assertTrue(
                all(p["a"] == "bench" and p["normal"][2] > 0.999 for p in s["contactPoints"])
            )

    def test_tilted_clearance_uses_lowest_surface(self):
        for name, expected_extent in [("can", 0.022), ("box", 0.021), ("ball", 0.031)]:
            w = World(name)
            w.d.qpos[-7:] = [0.2, 0.0, 0.080, math.sqrt(0.5), math.sqrt(0.5), 0.0, 0.0]
            mj.mj_forward(w.m, w.d)
            h = clearance(w.m, w.d, w.spec["kind"], w.object, w.rim)
            self.assertAlmostEqual(h, 0.080 - expected_extent, places=9)

    def test_finger_contact_with_floor_is_not_a_grasp(self):
        row = bench_probe()
        self.assertGreater(row["restHandBenchN"], TOUCH_N)
        self.assertIn("rh_pinky_distal", row["contactGeoms"])
        self.assertFalse(row["objectLifted"])
        self.assertFalse(row["opposed"])

    def test_socket_keeps_real_contact_without_filling_the_recess(self):
        w = World()
        for yaw, collision in ((0.0, True), (0.068, False), (1.36, False)):
            # CAD evidence covers these static poses separately from dynamics.
            w.d.joint("rh_thumb_cmc_yaw").qpos[0] = yaw
            w.d.joint("rh_thumb_cmc_pitch").qpos[0] = 0.58
            w.d.joint("rh_thumb_ip").qpos[0] = 0.58 * 1.86
            mj.mj_forward(w.m, w.d)
            hit = any(
                {w.m.body(w.m.geom_bodyid[g]).name for g in c.geom}
                == {BASE, "rh_thumb_metacarpals"}
                for c in w.d.contact
            )
            self.assertEqual(hit, collision)

    def test_zero_load_overlap_does_not_count_as_support(self):
        w = World("ball")
        # A separating ball still overlaps the floor by 10 micrometres.
        w.d.qpos[-5] = 0.03099
        w.d.qvel[-4] = 1.0
        mj.mj_forward(w.m, w.d)
        w._measure()
        s = w.snapshot()
        self.assertGreater(s["maxDepthMm"], 0)
        self.assertEqual(s["itemBenchForceN"], 0)
        self.assertEqual(s["contactLinks"], [])
        self.assertFalse(s["onTable"])

    def test_observer_preserves_solution_and_invalid_commands_do_not_advance(self):
        w, reference = World(), World()
        samples = []
        for tick in range(340):
            command = stimulus("grasp", tick / CONTROL_HZ)
            reference.step(*command)
            w.step(*command, on_substep=lambda m, d: samples.append(d.time))
        self.assertEqual(len(samples), SUBSTEPS * 340)
        np.testing.assert_allclose(w.d.qpos, reference.d.qpos, atol=1e-12)
        before = w.d.time
        for axes in ([0.0] * 5, [float("nan")] * 6, [float("inf")] * 6):
            with self.assertRaises(ValueError):
                w.step(axes)
        self.assertEqual(before, w.d.time)

    def test_rated_command_slew(self):
        w = World(rated_slew=True)
        w.step([1.0] * 6)
        np.testing.assert_allclose(w.d.ctrl[w.ctrl_ids] * CONTROL_HZ, RATED_RAD_S)


class PhysicalTask(unittest.TestCase):
    def test_sudden_full_closure_has_no_tip_overlap(self):
        for limited in (False, True):
            with self.subTest(rated_slew=limited):
                result = abrupt_close(limited)
                self.assertEqual(result["framesWithHullOverlap"], 0)
                self.assertGreater(result["peakSelfForceN"], 0)
                self.assertFalse(result["placed"])

    def test_application_clock_holds_samples_without_recalibration(self):
        glove = Glove()
        glove.settings({"hz": 55, "speed": 2.0})
        calibration = glove.decoder.profile
        glove.sim.set_curve(9, 1000, 300, 0.475, 0.8)
        actual = glove.sim.profile
        self.assertNotEqual(calibration.sensors[8], actual.sensors[8])
        result = assess_grasp(glove, World("can"))
        self.assertIs(glove.decoder.profile, calibration)
        self.assertEqual(result["samples"], 1 + (glove.tick - 1) * 55 // CONTROL_HZ)
        self.assertLess(result["samples"], glove.tick)
        self.assertEqual(result["false_open"], 0)

    def test_grasp_release_and_real_drop(self):
        for name in SPECS:
            with self.subTest(item=name):
                normal = trial(name, "nominal")
                drop = trial(name, "open-in-air")
                self.assertTrue(normal["placed"])
                self.assertTrue(normal["uprightPlaced"])
                self.assertTrue(normal["lifted"])
                self.assertFalse(normal["lost"])
                self.assertGreater(normal["highestMm"], 45)
                self.assertLess(normal["peakPenetrationMm"]["grip"], 1.25)
                self.assertLess(normal["maxHingeLimitOvershootRad"], 0.012)
                self.assertTrue(drop["lifted"])
                self.assertTrue(drop["lost"])
                self.assertFalse(drop["placed"])
                self.assertFalse(drop["uprightPlaced"])
                self.assertGreater(drop["freeFlightDifferences"], 5)
                self.assertLess(drop["maxFreeFlightGravityErrorMps2"], 1e-6)

    def test_sideways_return_is_distinct_from_upright_return(self):
        # A shifted starting fixture lets the released box settle on its side.
        sideways = trial("box", "lateral-offset")
        self.assertTrue(sideways["placed"])
        self.assertGreater(sideways["finalTiltDeg"], 80)
        self.assertFalse(sideways["uprightPlaced"])
        sphere = World("ball").snapshot()
        self.assertIsNone(sphere["tiltDeg"])
        self.assertIsNone(sphere["upright"])
        self.assertEqual(sphere["placed"], sphere["uprightPlaced"])

    def test_false_positive_controls(self):
        for case in ("empty", "open", "thumb-only"):
            with self.subTest(case=case):
                row = trial("can", case)
                self.assertFalse(row["lifted"])
                self.assertFalse(row["placed"])
                if case != "thumb-only":
                    self.assertEqual(row["peakNormalSumN"]["grip"], 0.0)
                    self.assertLess(row["highestMm"], 1.0)
                if case == "empty":
                    self.assertGreater(row["peakNormalSumN"]["self"], TOUCH_N)
                    self.assertLess(row["peakPenetrationMm"]["self"], 0.01)
