"""Black-box API tests against a private no-probe server on an ephemeral port."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from examples import APIError, Client, Conflict
from examples.research import agent, demo_policy, llm, vla_steps, wam

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n"


def wait_until(read, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if result:
            return result
        time.sleep(0.015)
    raise TimeoutError("Expected simulator state not observed")


class ColdCameraTests(unittest.TestCase):
    def test_slow_initial_render_never_reaches_policy_and_writes_are_not_retried(self):
        cold, fresh, feedback = object(), object(), object()
        api, policy = Mock(), Mock()
        api.observe.side_effect = [cold, fresh]
        api.feedback.return_value = feedback
        with (
            patch("examples.research.monotonic", side_effect=[0, 3.5, 3.5, 3.6]),
            self.assertLogs("examples.research"),
        ):
            rows = list(vla_steps(api, policy, instruction="open", steps=1))
        self.assertIs(rows[0][0], fresh)
        policy.assert_called_once_with("open", fresh)
        api.act.assert_called_once_with("vla", fresh, {"action": policy.return_value}, ttl_ms=1200)
        self.assertIs(rows[0][2], feedback)

        slow_api = Mock()
        with (
            patch("examples.research.monotonic", side_effect=[0, 2, 2, 4.1]),
            self.assertLogs("examples.research"),
        ):
            with self.assertRaises(TimeoutError):
                list(vla_steps(slow_api, policy, instruction="open", steps=1))
        slow_api.act.assert_not_called()
        policy.assert_called_once()


class ExternalClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="mese-examples-")
        cls.addClassCleanup(temp.cleanup)
        cls.folder = folder = Path(temp.name)
        lifetime, ready = folder / "lifetime", folder / "ready.json"
        lifetime.touch()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "mese",
                "--port",
                "0",
                "--no-probe",
                "--data",
                str(folder),
                "--ready",
                str(ready),
                "--lifetime",
                str(lifetime),
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        def shutdown():
            lifetime.unlink(missing_ok=True)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
                raise

        cls.addClassCleanup(shutdown)
        wait_until(lambda: ready.exists() or proc.poll() is not None, timeout=30)
        if proc.poll() is not None:
            raise RuntimeError(f"MESE exited with code {proc.returncode}")
        cls.url = json.loads(ready.read_text())["url"]

    def setUp(self):
        self.api = Client(self.url, client="integration")
        self.api.command("mode", mode="manual")
        self.api.command("reset")

    def test_dynamic_port_and_session_identity(self):
        ready = self.folder / "ready.json"
        desktop = Client.desktop(ready=ready)
        self.assertEqual(self.api.health()["run"], desktop.health()["run"])
        stale = self.folder / "stale.json"
        stale.write_text(json.dumps({"url": self.url, "run": "expired"}))
        with self.assertRaises(Conflict):
            Client.desktop(ready=stale)

    def test_discover_and_rgbd(self):
        spec = self.api.discover()
        self.assertEqual(self.api.health()["name"], "MESE")
        self.assertEqual(set(spec["examples"]), {"vla", "wam", "llm", "agent"})
        self.assertEqual(len(spec["body"]["joints"]), 29)
        self.assertIsNone(self.api.observe().image)
        for view in ["body", "wrist", "hand", "side"]:
            obs = self.api.observe(view, depth=True)
            self.assertEqual(obs.ref["seq"], obs.frame["seq"])
            self.assertEqual(obs.image.metadata["view"], view)
            self.assertEqual(obs.image.metadata["geometry"], "collision")
            self.assertTrue(obs.image.rgb_png.startswith(PNG))
            self.assertTrue(obs.image.depth_mm_png.startswith(PNG))
            self.assertEqual(obs.image.rgb_png[24:26], bytes([8, 2]))
            self.assertEqual(obs.image.depth_mm_png[24:26], bytes([16, 0]))
        self.assertIsNone(self.api.observe("hand").image.depth_mm_png)

    def test_vla_callback_reuses_feedback_as_new_input(self):
        reads = []

        def policy(instruction, obs):
            reads.append(obs.ref)
            return demo_policy(instruction, obs)

        rows = list(vla_steps(self.api, policy, instruction="pinch-if-near", steps=4))
        self.assertEqual(len(reads), 4)
        self.assertEqual([r[2].ref for r in rows[:-1]], reads[1:])
        self.assertEqual(len({ref["seq"] for ref in reads}), 4)
        for before, event, feedback in rows:
            self.assertTrue(before.image.rgb_png.startswith(PNG))
            self.assertTrue(feedback.image.depth_mm_png.startswith(PNG))
            self.assertLessEqual(before.ref["seq"], event["seq"])
            self.assertGreater(feedback.ref["seq"], event["seq"])
            self.assertEqual(event["observation"], before.ref)
            self.assertEqual(event["action"]["hand"], feedback.frame["target"])
            self.assertEqual(feedback.frame["leases"]["hand"]["event"], event["id"])
            self.assertEqual(len(feedback.frame["world"]["measured"]), 6)

    def test_observation_conflicts_and_controller_ownership(self):
        obs = self.api.observe()
        action = {"action": {"hand": [0.1] * 6}}
        self.api.act("vla", obs, action, ttl_ms=3000)
        with self.assertRaises(Conflict):
            self.api.act("vla", obs, action)
        other = Client(self.url, client="peer")
        with self.assertRaises(Conflict):
            other.act("llm", other.observe(), {"intent": "open"})
        event = other.act("vla", other.observe(), {"action": {"body": {"left_elbow_joint": 0.8}}})
        self.assertEqual(other.feedback(event).frame["leases"]["body"]["owner"], "vla/peer")
        stale = other.observe()
        self.api.command("reset")
        with self.assertRaises(Conflict):
            other.act("vla", stale, action)
        self.api.command("pause", value=True)
        with self.assertRaises(Conflict):
            self.api.act("vla", self.api.observe(), action)

    def test_scene_transition_invalidates_old_images_and_publishes_new_epoch(self):
        body = {"action": {"body": {"right_elbow_joint": 0.6}}}
        post = {"enabled": True, "x": 0.61, "y": -0.3, "height": 0.55}
        old_image = self.api.observe("wrist", depth=True)
        changed = self.api.command("fixture", **post)["observation"]
        current = self.api.observe()
        self.assertGreater(current.ref["epoch"], old_image.ref["epoch"])
        self.assertEqual(changed["epoch"], current.ref["epoch"])
        self.assertTrue(current.frame["body"]["fixture"]["enabled"])
        with self.assertRaises(Conflict):
            self.api.act("vla", old_image, body)
        same = self.api.command("fixture", **post)["observation"]
        self.assertEqual(changed["epoch"], same["epoch"])
        post["enabled"] = False
        self.api.command("fixture", **post)
        # Exercise the former race before the next 5 ms tick.
        for _ in range(25):
            previous = self.api.observe()
            issued = self.api.command("home")["observation"]
            fresh = self.api.observe()
            self.assertEqual(issued["epoch"], fresh.frame["epoch"])
            self.assertGreater(fresh.ref["epoch"], previous.ref["epoch"])
        with self.assertRaises(Conflict):
            self.api.act("vla", previous, body)
        # Use a previously unused observation and controller. Rejection then
        # cannot be explained by a duplicate action or a competing lease.
        original = self.api.observe("hand", depth=True)
        before = original.frame["world"]["item"]
        alternative = next(k for k in self.api.discover()["specs"] if k != before)
        self.api.command("item", item=alternative)
        peer = Client(self.url, client="new-session")
        with self.assertRaises(Conflict):
            peer.act("vla", original, body)
        valid = peer.observe("hand", depth=True)
        self.assertEqual(valid.frame["world"]["item"], alternative)
        self.assertGreater(valid.ref["epoch"], original.ref["epoch"])
        accepted = peer.act("vla", valid, body)
        self.assertEqual(peer.feedback(accepted).ref["epoch"], valid.ref["epoch"])
        self.api.command("item", item=before)

    def test_wam_delayed_result_and_reset_cancellation(self):
        score = wam(self.api)
        self.assertEqual(score["kind"], "prediction")
        self.assertAlmostEqual(
            score["errorMm"], abs(score["actualMm"] - score["predictedMm"]), places=3
        )
        event = self.api.act(
            "wam",
            self.api.observe(),
            {
                "action": {"lift": 0.05},
                "prediction": {"heightMm": 1.0, "afterMs": 5000},
            },
        )
        self.api.command("reset")
        with self.assertRaises(Conflict):
            self.api.prediction(event)

    def test_structured_intent_and_software_outbox(self):
        result = llm(self.api, "pinch", 0.5)
        self.assertEqual(result["accepted"]["action"]["hand"][2], 0.4)
        self.assertGreater(result["feedback"]["seq"], result["accepted"]["seq"])
        after = self.api.events()["latest"]
        out = agent(self.api)
        event = next(e for e in self.api.events(after)["events"] if e["id"] == out["id"])
        self.assertEqual(event["action"], {})
        self.assertEqual(event["output"]["device"], "virtual.sensor")
        with self.assertRaises(APIError) as err:
            self.api.act("llm", self.api.observe(), {"intent": "open", "strength": 0.4})
        self.assertEqual(err.exception.status, 400)

    def test_synthetic_sensor_opt_in_and_timestamps(self):
        def send():
            return self.api.sensors("imu", "synthetic", {"quaternion": [1, 0, 0, 0]}, t_us=1000)

        with self.assertRaises(APIError):
            send()
        self.api.command("sensor", kind="imu", enabled=True)
        try:
            sample = send()
            reading = wait_until(lambda: self.api.observe().frame["sensors"].get("imu"))
            self.assertEqual(reading["id"], sample["id"])
            self.assertEqual(reading["tUs"], 1000)
            with self.assertRaises(APIError):
                send()
        finally:
            self.api.command("sensor", kind="imu", enabled=False)
        self.assertFalse(self.api.state()["inputs"]["imu"]["enabled"])

    def test_record_retrieve_and_hash(self):
        started = self.api.command("record", mode="start", task="synthetic API test")
        name, seq = started["id"], started["observation"]["seq"]
        event = self.api.act("vla", self.api.observe(), {"action": {"hand": [0.2] * 6}})
        self.api.feedback(event)
        wait_until(lambda: self.api.health()["seq"] > seq + 8)
        self.api.command("record", mode="stop")
        wait_until(lambda: any(r["id"] == name for r in self.api.episodes()))
        meta = self.api.episode(name)
        self.assertTrue(meta["complete"])
        frames = self.api.frames(name, start=1, count=3, stride=2)
        self.assertEqual([r["i"] for r in frames], [1, 3, 5])
        for depth in (False, True):
            seen, data = self.api.camera_png(name, 3, view="wrist", depth=depth)
            self.assertEqual(seen, frames[1]["seq"])
            self.assertTrue(data.startswith(PNG))
        dest = self.api.download(name, self.folder / "result.zip")
        with zipfile.ZipFile(dest) as bundle:
            raw = bundle.read("frames.jsonl")
            manifest = json.loads(bundle.read("manifest.json"))
            self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["framesSha256"])
            self.assertEqual(len(raw.splitlines()), meta["n"])
            stored = [json.loads(row) for row in raw.splitlines()]
            linked = [frame for frame in stored if event in frame["events"]]
            self.assertEqual(len(linked), 1)
            self.assertEqual(linked[0]["leases"]["hand"]["event"], event["id"])
            self.assertEqual(linked[0]["target"], event["action"]["hand"])
            self.assertIn(b"P16", bundle.read("signals.csv").splitlines()[0])

    def test_cli(self):
        def cli(*args):
            started = time.monotonic()
            result = subprocess.run(
                [sys.executable, "-m", "examples.research", "--url", self.url, *args],
                cwd=ROOT,
                timeout=20,
                check=False,
                capture_output=True,
                encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(
                result.returncode,
                0,
                f"{args} after {time.monotonic() - started:.3f}s: {result.stderr}",
            )
            if result.stderr:
                print(result.stderr.strip(), file=sys.stderr)
            return [json.loads(row) for row in result.stdout.splitlines()]

        self.assertEqual(cli("discover")[0]["joints"], 29)
        self.assertEqual(len(cli("vla", "--steps", "2")), 2)
        self.assertEqual(cli("wam")[0]["kind"], "prediction")
        self.assertEqual(cli("agent")[0]["outbox"]["event"], "mark")
        cli("manual")
        self.assertEqual(cli("llm", "--intent", "open")[0]["accepted"]["intent"], "open")
