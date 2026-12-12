"""Control ticks, wire packets and archive consistency."""

import csv
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from examples.dataset import export
from mese.commands import command
from mese.controls.router import Conflict
from mese.hardware import HybridHub
from mese.runtime import Runtime


class EpisodeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        relative = (
            os.path.relpath(directory.name)
            if Path.cwd().drive == Path(directory.name).drive
            else directory.name
        )
        self.rt = Runtime(relative, False)
        self.addCleanup(self.rt.close)
        self.now = 5
        self.rt.hardware = HybridHub(discover=False, clock=lambda: self.now)

    def simulate(self, n):
        for _ in range(n):
            self.now += 0.005
            self.rt.step()

    def finalize(self):
        rec = self.rt.recorder
        rec.finish()
        rec.thread.join(10)
        self.assertFalse(rec.thread.is_alive())
        self.assertEqual(rec.error, "")
        self.rt._check_writer()
        path = self.rt.data / "session.zip"
        self.rt.archive.export(rec.id, path)
        with zipfile.ZipFile(path) as z:
            meta = json.loads(z.read("manifest.json"))
            payload = z.read("frames.jsonl")
            self.assertEqual(meta["framesSha256"], hashlib.sha256(payload).hexdigest())
            frames = [json.loads(line) for line in payload.splitlines()]
            self.assertEqual(len(frames), meta["n"])
            self.assertEqual(len(z.read("signals.csv").splitlines()), len(frames) + 1)
            raw = (
                list(csv.DictReader(io.StringIO(z.read("device.csv").decode())))
                if "device.csv" in z.namelist()
                else []
            )
            self.assertEqual(len(raw), meta["deviceSamples"])
            return meta, frames, raw

    def test_device_vs_control_count_mixed_and_raw(self):
        r = self.rt
        command(r, {"op": "hardware", "data": {"op": "mode", "mode": "demo"}})
        self.simulate(160)
        r.record("receive with and without consent")
        self.simulate(60)
        command(r, {"op": "hardware", "data": {"op": "select", "ports": [7, 8, 9]}})
        self.simulate(140)
        meta, frames, rows = self.finalize()
        self.assertEqual(meta["n"], 200)
        self.assertIn(len(rows), range(99, 102))
        self.assertEqual(set(meta["sources"]), {"demo", "sim"})
        self.assertEqual(frames[0]["input"]["active"], [])
        self.assertEqual(frames[-1]["input"]["active"], [7, 8, 9])
        self.assertEqual(len({row["wire_id"] for row in rows}), len(rows))
        for row in rows:
            packet = frames[int(row["frame"])]["input"]["deviceFrames"][0]
            self.assertEqual(row["mode"], "demo")
            self.assertEqual(int(row["P09"]), packet["adc"][8])
            self.assertEqual(int(row["arrival_ns"]), packet["arrivalNs"])

    def test_one_cycle_preserves_condition_and_capture_barriers(self):
        r = self.rt
        command(r, {"op": "item", "condition": "half-torque", "item": "ball"})
        r.record("trial", True)
        for data in (
            {"op": "reset"},
            {"op": "settings", "noise": 1},
            {"op": "override", "port": 1, "value": 15},
            {"op": "dial", "key": "all", "value": 0.8},
            {"op": "item", "condition": "nominal"},
        ):
            with self.assertRaises(Conflict):
                command(r, data)
        self.simulate(1659)
        self.assertTrue(r.recorder.closed.is_set())
        meta, frames, rows = self.finalize()
        self.assertEqual(rows, [])
        self.assertEqual(meta["condition"], "half-torque")
        self.assertEqual(meta["object"]["torqueLimitNm"], 0.3)
        self.assertEqual(meta["n"], 1660)
        self.assertEqual((frames[0]["simUs"], frames[-1]["simUs"]), (0, 8295000))
        self.assertEqual(meta["uprightPlaced"], frames[-1]["world"]["uprightPlaced"])

    def test_bad_case_does_not_change_item_or_epoch(self):
        r = self.rt
        ref = r.ref()
        before = r.world
        with self.assertRaises(ValueError):
            command(r, {"op": "item", "item": "ball", "condition": "nonesuch"})
        self.assertIs(before, r.world)
        self.assertEqual(r.ref(), ref)
        with self.assertRaises(ValueError):
            r.archive.manifest("../data")

    def test_dataset_builder_checks_integrity_and_keeps_source_indices(self):
        r = self.rt
        r.record("data format")
        self.simulate(100)
        _, frames, _ = self.finalize()
        source = r.data / "session.zip"
        out = r.data / "derived"
        m = export(source, out, stride=8, limit=9)
        self.assertEqual(m["n"], 9)
        samples = [json.loads(line) for line in (out / "samples.jsonl").read_bytes().splitlines()]
        self.assertEqual([x["i"] for x in samples], list(range(0, 72, 8)))
        self.assertEqual(samples[4]["seq"], frames[32]["seq"])
        self.assertEqual(samples[4]["target"]["hand"], frames[32]["target"])
        with self.assertRaises(FileExistsError):
            export(source, out)
        bad = r.data / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z, zipfile.ZipFile(source) as bundle:
            z.writestr("manifest.json", bundle.read("manifest.json"))
            z.writestr(
                "frames.jsonl", bundle.read("frames.jsonl").replace(b'"seq":', b'"seq": ', 1)
            )
        with self.assertRaises(ValueError):
            export(bad, r.data / "rejected")
        self.assertFalse((r.data / "rejected").exists())

    def test_stepping_by_one_and_clock_wrap(self):
        r = self.rt
        command(r, {"op": "pause", "value": True})
        prior = r.ref()
        command(r, {"op": "step"})
        self.assertEqual(r.frame["seq"], prior["seq"] + 1)
        self.assertTrue(r.paused)
        command(r, {"op": "pause", "value": False})
        command(r, {"op": "mode", "mode": "fast"})
        self.simulate(682)
        self.assertEqual(r.frame["cycle"], 2)
        self.assertEqual(r.frame["lastCycle"]["item"], "can")
        self.assertGreater(r.frame["simUs"], 3400000)
