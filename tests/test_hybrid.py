"""Integration checks with a virtual clock. These tests never open a COM port."""

import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from mese.hand.calibration import Profile, simulation_profile
from mese.hand.decoder import Decoder
from mese.hand.wire import Frame
from mese.hardware import Batch, Endpoint, HybridHub
from mese.hardware.fixture import CURVES
from mese.hardware.qualification import PORTS, Qualifier

# Fixed curves for an emulated, independently calibrated serial source.
MEASURED = Profile(
    tuple(replace(s, values=tuple(x + 1 for x in s.values)) for s in CURVES.sensors), "外部标定测试"
)


def physical(values):
    return tuple(values.get(p, 0) for p in PORTS)


class MemoryBus:
    def __init__(self):
        self.board = Endpoint("A", "A", "board-1")
        self.sequence = 0
        self.packet = None
        self.fmt = "ASCII"

    def configure(self, mode, port):
        self.mode = mode
        self.port = port

    def send(self, t, row):
        self.packet = Frame(t, row, self.sequence, t)
        self.sequence += 1

    def poll(self):
        frames = (self.packet,) if self.packet else ()
        self.packet = None
        connected = self.mode in ("auto", "manual") and self.board
        return Batch(
            ports=(self.board,) if self.board else (),
            endpoint=self.board if connected else None,
            fmt=self.fmt if connected else "",
            frames=frames,
        )


class HybridTest(unittest.TestCase):
    def setUp(self):
        self.time = 0.0
        self.bus = MemoryBus()
        self.hub = HybridHub(discover=False, transport=self.bus, clock=lambda: self.time)
        self.profile = simulation_profile()
        self.set_sim(0.08)

    def set_sim(self, q):
        raw = [0] * 16
        for sensor in self.profile.sensors:
            raw[sensor.port - 1] = round(sensor.read(q))
        self.sim = Decoder(self.profile).step(0, tuple(raw))

    def advance(self, seconds=0.005, row=None):
        for i in range(round(200 * seconds)):
            self.time = round(self.time + 0.005, 6)
            if row is not None and i % 2 == 0:
                self.bus.send(self.time, row)
            self.output = self.hub.mix(self.sim, self.profile)
        return self.hub.snapshot()

    def demo(self, pattern="middle"):
        self.hub.command({"op": "demo", "pattern": pattern})

    def accept(self):
        prompt = self.hub.snapshot()["prompt"]
        self.assertIsNotNone(prompt)
        self.hub.command({"op": "accept", "id": prompt["id"]})

    def serial(self):
        self.hub.command({"op": "mode", "mode": "auto"})

    def test_device_cursor_is_independent_of_control_ticks(self):
        self.serial()
        self.time = 1.0
        adc = physical({7: 1200, 8: 1420, 9: 1080})
        samples = tuple(Frame(0.96 + i * 0.01, adc, i, 1.0) for i in range(5))
        poll = self.bus.poll
        self.bus.poll = lambda: replace(poll(), frames=samples)
        self.hub.mix(self.sim, self.profile)
        provenance = self.hub.provenance()
        self.assertEqual(provenance["deviceBatchSize"], 5)
        self.assertEqual([x["seq"] for x in provenance["deviceFrames"]], list(range(5)))
        self.assertEqual([r[0] for r in self.hub.raw_since(3)], [4, 5])
        self.bus.poll = poll
        self.advance(0.02)
        self.assertEqual(self.hub.provenance()["deviceFrames"], [])
        self.assertEqual(self.hub.provenance()["deviceAdc"], list(adc))
        self.assertEqual(len(provenance["deviceFrames"]), 5)
        self.assertEqual(self.hub.raw_since(5), [])
        self.advance(1.0)
        self.assertEqual(self.hub.raw_since(0), [])
        self.assertFalse(self.hub.snapshot()["connected"])

    def test_partial_consent_and_provenance(self):
        self.demo()
        self.assertIsNone(self.advance(0.65)["prompt"])
        s = self.advance(0.1)
        self.assertEqual(s["prompt"]["ports"], [7, 8, 9])
        self.assertTrue(s["prompt"]["demo"])
        self.assertEqual(self.output, self.sim)
        self.accept()
        self.advance(0.02)
        self.assertLessEqual(abs(self.output.axes[3] - self.sim.axes[3]), 0.16 + 1e-8)
        self.assertEqual(self.hub.provenance()["transitionAxes"], [3])
        s = self.advance(0.3)
        trace = self.hub.provenance()
        self.assertEqual(s["active"], [7, 8, 9])
        self.assertEqual(trace["axisSources"], ["sim"] * 3 + ["demo"] + ["sim"] * 2)
        self.assertGreater(self.output.axes[3], 0.8)
        self.assertEqual(trace["transitionAxes"], [])
        self.assertEqual(trace["profileVersion"], s["profileVersion"])
        self.assertEqual(trace["deviceTimeNs"], trace["deviceArrivalNs"])
        for i, p in enumerate(PORTS):
            live = p in (7, 8, 9)
            self.assertEqual(trace["sources"][i], "demo" if live else "sim")
            self.assertEqual(self.output.raw[i], trace["deviceAdc"][i] if live else self.sim.raw[i])
        json.dumps((trace, s, self.hub.export_profile()), allow_nan=False)
        self.advance()
        self.assertEqual(trace["deviceSeq"], self.hub.provenance()["deviceSeq"])
        self.assertEqual(trace["deviceTimeNs"], self.hub.provenance()["deviceTimeNs"])
        self.assertEqual(s["frames"], self.hub.snapshot()["frames"])

    def test_dismiss_and_stale_prompt_never_switch(self):
        self.demo()
        old_id = self.advance(1)["prompt"]["id"]
        self.demo("partial")
        s = self.advance(1.6)
        self.assertEqual(s["prompt"]["ports"], [8, 9, 11, 14])
        with self.assertRaises(ValueError):
            self.hub.command({"op": "accept", "id": old_id})
        self.hub.command({"op": "dismiss", "id": s["prompt"]["id"]})
        s = self.advance(2)
        self.assertEqual(s["selected"], [])
        self.assertIsNone(s["prompt"])
        self.assertEqual(self.output, self.sim)
        self.hub.command({"op": "select", "ports": [8, 14]})
        s = self.advance(0.2)
        self.assertEqual(s["active"], [8, 14])
        self.assertEqual(self.output.quality[3], "partial")
        self.hub.command({"op": "select", "ports": []})
        self.assertEqual(self.advance(0.2)["active"], [])
        self.assertEqual(self.output, self.sim)

    def test_adopt_all_then_individual_dropout_then_full_stall(self):
        self.demo("all")
        self.assertEqual(self.advance(1)["available"], list(PORTS))
        self.accept()
        self.assertEqual(self.advance(0.3)["active"], list(PORTS))
        self.demo("drop")
        s = self.advance(0.03)
        self.assertEqual(s["available"], [7, 9])
        self.assertEqual(s["channels"][7]["source"], "sim")
        self.assertEqual(self.output.raw[7], self.sim.raw[7])
        self.demo("none")
        self.assertTrue(self.advance(0.10)["connected"])
        s = self.advance(0.11)
        self.assertFalse(s["connected"])
        self.assertEqual(s["active"], [])
        self.assertTrue(all(c["status"] == "offline" for c in s["channels"]))
        self.assertIsNone(self.hub.provenance()["deviceAdc"])
        self.advance(0.20)
        self.assertEqual(self.output, self.sim)
        self.demo("middle")
        self.assertFalse(self.advance(0.35)["active"])
        s = self.advance(0.6)
        self.assertIsNone(s["prompt"])
        self.assertEqual(s["selected"], list(PORTS))
        self.assertIn(8, s["active"])

    def test_new_ports_are_offered_without_reopening_accepted_ones(self):
        self.demo()
        self.advance(1)
        self.accept()
        self.advance(0.3)
        self.demo("partial")
        s = self.advance(1.65)
        self.assertEqual(s["selected"], [7, 8, 9])
        self.assertEqual(s["prompt"]["ports"], [11, 14])
        self.assertEqual(s["available"], [8, 9, 11, 14])
        self.assertEqual(s["active"], [8, 9])
        self.accept()
        self.assertEqual(self.advance(0.25)["active"], [8, 9, 11, 14])

    def test_problems_never_autoswitch(self):
        self.demo("noisy")
        s = self.advance(1.5)
        self.assertEqual(s["prompt"]["ports"], [7])
        self.assertEqual(s["problem"], [8, 9, 10, 11, 12, 14, 16])
        self.assertEqual(s["pairs"], [[9, 11], [10, 14], [12, 16]])
        self.hub.command({"op": "select", "ports": list(PORTS)})
        self.assertEqual(self.advance(1)["active"], [7])

    def test_sweep_stages_keep_non_target_curves(self):
        self.demo("raw")
        s = self.advance(1.8)
        self.assertEqual(s["available"], [7, 8, 9])
        self.assertEqual(s["awaiting"], [])
        self.accept()
        s = self.advance(0.2)
        self.assertEqual(s["awaiting"], [7, 8, 9])
        self.assertEqual(s["active"], [])
        self.assertEqual(self.output.raw, self.sim.raw)
        previous = s["profileVersion"]
        self.hub.command({"op": "calibrate", "phase": "start"})
        s = self.advance(3.2)
        self.assertEqual(s["sweep"], {"ports": [8, 9], "spread": False, "n": 320})
        self.hub.command({"op": "calibrate", "phase": "finish"})
        s = self.advance(0.2)
        self.assertNotEqual(previous, s["profileVersion"])
        self.assertEqual(s["awaiting"], [7])
        self.assertEqual(s["active"], [8, 9])
        flex = Profile.load(self.hub.export_profile()).sensors[7:9]
        self.assertIsNone(flex[0].peak)
        self.assertIsNotNone(flex[1].peak)
        self.assertAlmostEqual(flex[1].peak / (len(flex[1].values) - 1), 0.5, delta=0.05)
        for sensor in flex:
            reference = CURVES.sensors[sensor.port - 1]
            deviations = [abs(a - b) for a, b in zip(sensor.values, reference.values, strict=True)]
            self.assertLess(sum(deviations) / len(deviations), 10)
        self.hub.command({"op": "calibrate", "phase": "start", "spread": True})
        self.advance(3.2)
        self.hub.command({"op": "calibrate", "phase": "finish"})
        s = self.advance(0.2)
        self.assertEqual(s["active"], [7, 8, 9])
        self.assertEqual(s["awaiting"], [])
        self.assertEqual(flex, Profile.load(self.hub.export_profile()).sensors[7:9])

    def test_insufficient_sweep_is_not_committed(self):
        self.demo()
        before = self.advance(1)["profileVersion"]
        self.accept()
        self.hub.command({"op": "calibrate", "phase": "start"})
        self.advance(0.08)
        with self.assertRaises(ValueError):
            self.hub.command({"op": "select", "ports": []})
        with self.assertRaises(ValueError):
            self.hub.command({"op": "calibrate", "phase": "finish"})
        self.assertEqual(before, self.hub.snapshot()["profileVersion"])
        self.assertIsNone(self.hub.snapshot()["sweep"])

    def test_port_mapping_follows_physical_calibration_and_renews_consent(self):
        self.demo()
        self.advance(1)
        self.accept()
        self.advance(0.3)
        ports = list(PORTS)
        ports[7], ports[10] = ports[10], ports[7]
        self.profile = self.profile.remap(ports)
        self.set_sim(0.05)
        s = self.advance(0.2)
        self.assertEqual(s["active"], [])
        self.assertEqual(s["prompt"]["ports"], [7, 8, 9])
        self.hub.command({"op": "select", "ports": [8]})
        self.advance(0.3)
        self.assertEqual(self.hub.provenance()["axisSources"][2:4], ["demo", "sim"])
        profile = Profile.load(self.hub.export_profile())
        self.assertEqual(profile.sensors[10], CURVES.sensors[7])
        self.assertEqual(self.output.raw[7], self.hub.provenance()["deviceAdc"][7])

    def test_unstable_raw_wires_do_not_generate_repeated_offers(self):
        self.serial()
        all_on = physical({2: 1250, 3: 1560, 5: 1660})
        tail = physical({5: 1660})
        off = physical({})
        # A virtual USB board supplies 54 complete rows/s. Each apparent
        # plateau is long enough to pass basic electrical qualification.
        eligible, offers = set(), set()
        for i in range(1440):
            self.time = i / 200
            if not i or i * 54 // 200 != (i - 1) * 54 // 200:
                phase = i % 240
                self.bus.send(self.time, all_on if phase < 174 else tail if phase < 204 else off)
            self.hub.mix(self.sim, self.profile)
            state = self.hub.snapshot()
            eligible.update(state["available"])
            if state["prompt"]:
                offers.add(state["prompt"]["id"])
        self.assertEqual(eligible, {2, 3, 5})
        self.assertEqual(offers, set())
        self.assertEqual(self.advance(3.1, all_on)["prompt"]["ports"], [2, 3, 5])

    def test_pending_offer_stays_stable_and_vanishing_subset_does_not_flash(self):
        self.serial()
        first = physical({7: 1300, 8: 1510})
        self.assertEqual(self.advance(0.8, first)["available"], [7, 8])
        self.assertIsNone(self.hub.snapshot()["prompt"])
        prompt = self.advance(0.5, first)["prompt"]
        self.assertEqual(prompt["ports"], [7, 8])
        # A late newcomer cannot be silently included beneath the user's cursor.
        all_on = physical({7: 1300, 8: 1510, 9: 1650})
        self.assertEqual(self.advance(2, all_on)["prompt"], prompt)
        self.assertIsNone(self.advance(0.25, physical({9: 1650}))["prompt"])
        self.assertIsNone(self.advance(0.9, physical({}))["prompt"])
        with self.assertRaises(ValueError):
            self.hub.command({"op": "accept", "id": prompt["id"]})

    def test_previously_adopted_calibrated_channel_recovers_independently(self):
        self.serial()
        row = physical({8: round(MEASURED.sensors[7].read(0.43))})
        self.advance(1.35, row)
        self.accept()
        self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
        self.assertEqual(self.advance(0.25, row)["active"], [8])
        self.assertEqual(self.advance(0.01, physical({}))["active"], [])
        self.assertEqual(self.advance(0.2, row)["active"], [])
        state = self.advance(0.2, row)
        self.assertEqual(state["active"], [8])
        self.assertIsNone(state["prompt"])

    def test_static_device_persistence_reconnect_and_new_device_consent(self):
        with tempfile.TemporaryDirectory() as folder:
            self.hub = HybridHub(data=Path(folder), transport=self.bus, clock=lambda: self.time)
            row = physical({8: round(CURVES.sensors[7].read(0.7))})
            s = self.advance(1.35, row)
            self.assertEqual(s["available"], [8])
            self.assertTrue(s["channels"][7]["static"])
            self.assertFalse(s["prompt"]["demo"])
            self.accept()
            self.assertEqual(self.advance(0.25, row)["awaiting"], [8])
            self.assertEqual(self.output.raw, self.sim.raw)
            with self.assertRaises(ValueError):
                self.hub.command({"op": "profile", "data": simulation_profile().as_dict()})
            with self.assertRaises(ValueError):
                self.hub.command({"op": "profile", "data": CURVES.as_dict()})
            self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
            s = self.advance(0.5, row)
            self.assertEqual(s["active"], [8])
            self.assertEqual(s["channels"][7]["source"], "serial")
            self.assertAlmostEqual(self.output.axes[3], 0.7, places=2)
            self.assertEqual(self.output.quality[3], "partial")
            self.assertEqual(len(list(Path(folder).rglob("*.json"))), 1)
            key = s["profileVersion"]
            board = self.bus.board
            self.bus.board = None
            self.assertFalse(self.advance()["connected"])
            self.bus.board = replace(board, port="B")
            self.assertEqual(self.advance(0.25, row)["active"], [])
            self.assertEqual(self.advance(0.45, row)["active"], [8])
            self.bus.board = replace(board, key="board-2")
            s = self.advance(1.35, row)
            self.assertEqual(s["selected"], [])
            self.assertEqual(s["active"], [])
            self.assertNotEqual(key, s["profileVersion"])
            self.bus.board = board
            self.hub = HybridHub(data=folder, transport=self.bus, clock=lambda: self.time)
            s = self.advance(1.35, row)
            self.assertEqual(key, s["profileVersion"])
            self.assertEqual(s["selected"], [])
            self.assertEqual(s["prompt"]["ports"], [8])

    def test_partial_axis_handoff_with_same_serial_source_is_bounded(self):
        self.serial()
        a = round(MEASURED.sensors[10].read(0.08))
        b = round(MEASURED.sensors[11].read(0.95))
        row = physical({11: a, 12: b})
        self.advance(1.35, row)
        self.accept()
        self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
        self.advance(0.5, row)
        prior = self.output.axes[2]
        self.assertGreater(prior, 0.4)
        self.advance(0.005, physical({11: a}))
        self.assertLessEqual(abs(self.output.axes[2] - prior), 0.0401)
        self.assertEqual(self.hub.provenance()["axisSources"][2], "serial")
        self.assertIn(2, self.hub.provenance()["transitionAxes"])
        self.advance(0.2, physical({11: a}))
        self.assertAlmostEqual(self.output.axes[2], 0.08, places=2)

    def test_no_simulated_vote_for_missing_peer(self):
        self.serial()
        # The folded P09 curve alone has two physically valid poses.
        row = physical({9: round(CURVES.sensors[8].read(0.85))})
        self.advance(1.35, row)
        self.accept()
        self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
        for q in (0.05, 0.90):
            self.set_sim(q)
            s = self.advance(0.5, row)
            self.assertEqual(s["active"], [])
            self.assertEqual(s["channels"][8]["status"], "ambiguous")
            self.assertEqual(self.output, self.sim)

    def test_outdated_profile_before_consent_has_range_reason(self):
        self.serial()
        row = physical({9: 1100})
        self.advance(1.35, row)
        self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
        s = self.advance(0.3, row)
        self.assertEqual(s["channels"][8]["status"], "range")
        self.assertEqual(s["problem"], [9])
        self.assertEqual(s["prompt"]["ports"], [9])
        self.assertEqual(s["active"], [])
        self.assertEqual(s["selected"], [])
        self.assertEqual(s["available"], [9])

    def test_range_fault_and_interrupted_sweep(self):
        self.serial()
        row = physical({8: 1069})
        self.advance(1.35, row)
        self.accept()
        self.hub.command({"op": "profile", "data": MEASURED.as_dict()})
        s = self.advance(0.3, row)
        self.assertEqual(s["channels"][7]["status"], "range")
        self.assertEqual(s["active"], [])
        self.hub.command({"op": "calibrate", "phase": "start"})
        self.assertIsNone(self.advance(0.01, physical({}))["sweep"])
        self.assertEqual(self.hub.export_profile(), MEASURED.as_dict())

    def test_manual_choice_and_reject_invalid_commands(self):
        self.assertEqual(self.advance(0.5)["ports"][0]["port"], "A")
        with self.assertRaises(ValueError):
            self.hub.command({"op": "mode", "mode": "manual", "port": "Unknown"})
        self.hub.command({"op": "mode", "mode": "manual", "port": "A"})
        self.assertEqual((self.bus.mode, self.bus.port), ("manual", "A"))
        self.advance(0.8, physical({1: 1600}))
        for ports in ([0], [17], [9, 9], [True], [[], 8], "1", None):
            with self.assertRaises(ValueError):
                self.hub.command({"op": "select", "ports": ports})
        self.assertEqual(self.hub.snapshot()["selected"], [])
        self.hub.command({"op": "mode", "mode": "off"})
        self.assertFalse(self.advance(0.1)["enabled"])
        self.assertIsNone(self.hub.snapshot()["prompt"])


class QualificationTest(unittest.TestCase):
    def test_slow_stream_needs_twelve_real_frames(self):
        q = Qualifier()
        for i in range(11):
            self.assertFalse(q.push(i / 10, physical({1: 1720})))
        self.assertEqual(q.push(1.1, physical({1: 1720})), {1})
        self.assertFalse(q.push(1.36, physical({1: 1720})))

    def test_equal_static_bias_is_not_evidence_of_duplicate_wiring(self):
        q = Qualifier()
        for i in range(90):
            q.push(i / 100, physical({1: 2044, 2: 2044, 3: 4094, 4: 32}))
        self.assertEqual(q.ready, {1, 2})
        self.assertTrue(all(q.static[:2]))
        self.assertEqual(q.pairs, [])

    def test_isolated_spike_fast_rejection_and_delayed_recovery(self):
        q = Qualifier()
        for i in range(90):
            q.push(i / 100, physical({6: 1550, 13: 1900}))
        self.assertEqual(q.push(0.9, physical({6: 2210, 13: 1900})), {13})
        self.assertEqual(q.status[5], "spike")
        for i in range(91, 115):
            self.assertNotIn(6, q.push(i / 100, physical({6: 1550, 13: 1900})))
        for i in range(115, 130):
            q.push(i / 100, physical({6: 1550, 13: 1900}))
        self.assertEqual(q.ready, {6, 13})

    def test_fast_smooth_reversal_is_retained_and_near_duplicate_rejected(self):
        q = Qualifier()
        for i in range(100):
            phase = i / 100 * 3 * math.tau
            level = round(1800 + 240 * math.sin(phase))
            q.push(
                i / 100,
                physical(
                    {5: level, 8: level + 2 + (i % 3), 10: round(1390 + 290 * math.cos(phase))}
                ),
            )
        self.assertEqual(q.ready, {10})
        self.assertEqual(q.pairs, [[5, 8]])
        self.assertEqual(q.status[7], "duplicate")


if __name__ == "__main__":
    unittest.main()
