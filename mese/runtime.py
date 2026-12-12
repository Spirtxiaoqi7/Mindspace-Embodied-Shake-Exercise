"""The single simulation clock. HTTP, UI and recorder share immutable observations."""

import threading
import time
import traceback
import uuid
from collections import deque
from itertools import islice
from pathlib import Path

import mujoco

from . import __version__
from .body import BodyWorld
from .capture import Archive
from .controls.adapters import EXAMPLES
from .controls.fields import label
from .controls.router import Conflict, Router
from .controls.sensors import Sensors
from .glove import Glove
from .hand.calibration import ROLE_NAMES
from .hand.physics import AXES, BENCH_CASES, CONTROL_HZ, LIFT, LINKS, SPECS, World
from .hand.signals import PERIODS
from .hand.wearer import wearer
from .hardware import HybridHub

DT = 1 / CONTROL_HZ


class Runtime:
    def __init__(self, data, discover=True, *, standby=False):
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.worker = None
        self.run = uuid.uuid4().hex[:16]
        self.data = Path(data)
        self.archive = Archive(self.data / "episodes")
        self.recorder = None
        self.limit = None
        self.last_id = None
        self.capture_error = ""
        self.body = BodyWorld()
        self.body_spec = self.body.spec()
        self.world = World()
        self.glove = Glove()
        self.hardware = HybridHub(data=self.data / "calibration", discover=discover)
        self.sensors = Sensors()
        self.router = Router(self.body_spec["joints"], CONTROL_HZ)
        self.seq = self.epoch = self.revision = self.late = 0
        self.frame = None
        self.last_cycle = None
        self.times = {}
        self.history = deque(maxlen=4000)
        self.paused = standby
        self.interactive = standby
        if standby:
            self.glove.mode("manual")
            self.glove.settings({"loop": False})
        self.error = ""
        self.capture_version = None
        self.step()

    def start(self):
        self.hardware.start()
        self.worker = threading.Thread(target=self._run, name="mese-simulation", daemon=True)
        self.worker.start()

    def close(self):
        self.stopping.set()
        if self.worker:
            self.worker.join()
        if self.recorder:
            self.recorder.finish()
            self.recorder.thread.join()
        self.hardware.close()

    def _run(self):
        deadline = time.perf_counter()
        while not self.stopping.is_set():
            left = deadline - time.perf_counter()
            if left > 0:
                time.sleep(left)
            elif left < -0.10:
                self.late += 1
                deadline = time.perf_counter()
            try:
                with self.lock:
                    self.tick()
            except Exception as exc:
                with self.lock:
                    self.error, self.paused = str(exc), True
                    if self.recorder:
                        self.recorder.finish(self.error)
                traceback.print_exc()
            deadline += DT

    def tick(self):
        """One scheduler tick, including USB even when physics is stopped."""
        self._check_writer()
        self.router.expire(self.seq)
        if self.paused:
            self.hardware.mix(self.glove.estimate, self.glove.sim.profile)
        else:
            self.step()
            sim = self.glove.sim
            if (
                self.interactive
                and not self.recorder
                and sim.mode != "manual"
                and not sim.loop
                and sim.elapsed >= PERIODS[sim.mode]
            ):
                self.end_demo()
        # A new calibration can complete inside either mix() path. Handle
        # the handoff on the same tick, even from a paused workbench.
        self.follow_if_requested()

    def follow_if_requested(self):
        if not self.hardware.take_follow_request():
            return
        self.live_hand()

    def live_hand(self):
        sim = self.glove.sim
        if sim.mode != "manual":
            sim.dials = [0.0] * 6
            sim.lift = 0.0
        self.glove.mode("manual")
        sim.loop = False
        self.router.release(self.seq, ["hand", "lift"])
        self.paused = False
        self.revision += 1

    def end_demo(self):
        self.live_hand()
        if not self.hardware.has_selection and not self.router.leases:
            self.paused = True
        self.step()

    def reset(self):
        self.last_cycle = None
        self.router.reset(self.seq)
        self.glove.reset()
        self.world.reset()
        self.history.clear()
        self.epoch += 1
        self.paused, self.error = False, ""
        self.step()

    def _clock(self):
        now = time.perf_counter()
        self.seq += 1
        self.times[self.seq] = now
        self.times.pop(self.seq - 600, None)
        return now

    def ref(self):
        return {"run": self.run, "epoch": self.epoch, "seq": self.seq}

    def step(self):
        g, sim = self.glove, self.glove.sim
        r = self.router
        now = self._clock()
        r.expire(self.seq)
        if g.advance():
            prior = self.frame["world"]
            self.last_cycle = {
                k: prior[k]
                for k in (
                    "item",
                    "condition",
                    "highest",
                    "targetErrorMm",
                    "uprightPlaced",
                    "placed",
                    "lost",
                    "lifted",
                    "tiltDeg",
                )
            }
            self.world.reset()
            self.epoch += 1
            r.cancel_predictions(self.seq)
            r.event("cycle", self.seq, cycle=g.cycle)
        est = self.hardware.mix(g.estimate, sim.profile)
        target = r.resolve("hand", est.axes)
        lift = r.resolve("lift", sim.lift)
        self.world.step(target, lift)
        self.body.step(DT, target)
        world = self.world.snapshot()
        r.evaluate(self.seq, world["height"])
        inputs = self.hardware.provenance()
        frame = {
            **self.ref(),
            "hostUs": round(now * 1e6),
            "simUs": round((g.tick - 1) * DT * 1e6),
            "cycle": g.cycle,
            "elapsed": round(sim.elapsed, 6),
            "mode": sim.mode,
            "dials": sim.dials[:],
            "lateral": sim.lateral[:],
            "simLift": sim.lift,
            "simAdc": g.estimate.raw,
            "sampleUs": round(g.estimate.stamp * 1e6),
            "adc": est.raw,
            "states": est.states,
            "roles": est.roles,
            "quality": est.quality,
            "axes": est.axes,
            "target": target,
            "lift": lift,
            "world": world,
            "lastCycle": self.last_cycle,
            "body": self.body.snapshot(),
            "wearer": wearer(est.roles),
            "qpos": {"body": self.body.d.qpos.tolist(), "hand": self.world.d.qpos.tolist()},
            "input": inputs,
            "leases": r.snapshot(),
            "events": r.take_events(),
            "observations": self.sensors.drain(),
            "sensors": self.sensors.fresh(),
        }
        self.history.append(
            (
                self.seq,
                frame["simUs"],
                est.raw,
                est.roles,
                est.axes,
                target,
                world["measured"],
                world["height"],
                world.get("gripForceN", 0),
            )
        )
        self.frame = frame
        if self.recorder and not self.recorder.closed.is_set():
            if inputs["profileVersion"] != self.capture_version:
                frame["hardwareProfile"] = self.hardware.export_profile()
                self.capture_version = inputs["profileVersion"]
            self.recorder.append(frame)
            if self.limit and self.recorder.frames >= self.limit:
                self.recorder.finish()

    def _check_writer(self):
        rec = self.recorder
        if rec and not rec.thread.is_alive():
            completed_single = self.limit is not None
            self.last_id, self.capture_error = rec.id, rec.error
            self.limit = self.recorder = None
            if completed_single and self.interactive:
                self.end_demo()

    def record(self, task, single=False):
        self._check_writer()
        if self.hardware.collecting:
            raise Conflict("请先完成或取消标定，再开始采集")
        if self.recorder:
            raise Conflict("正在记录或完成写入")
        task = label(task, 240)
        if self.paused and not single:
            if not self.interactive or self.error:
                raise Conflict("仿真已暂停，恢复后再开始采集")
            self.paused = False
        if single:
            self.glove.mode("grasp")
            self.glove.settings({"speed": 1.0, "loop": not self.interactive})
            self.reset()
            self.limit = round(PERIODS["grasp"] * CONTROL_HZ)
        manifest = {
            "schema": "mese.episode/1",
            "version": __version__,
            "mujoco": mujoco.__version__,
            "run": self.run,
            "hz": CONTROL_HZ,
            "task": task,
            "item": self.world.item,
            "condition": self.world.condition,
            "source": "mixed" if self.frame["input"]["active"] else "simulation",
            "axes": AXES,
            "roles": ROLE_NAMES,
            "links": list(LINKS),
            "body": self.body_spec,
            "settings": self.glove.sim.settings(),
            "profile": self.glove.sim.profile.as_dict(),
            "hardwareProfile": self.hardware.export_profile(),
            "object": self.world.spec,
            "poseOrder": ["x", "y", "z", "qw", "qx", "qy", "qz"],
            "units": {
                "angle": "rad",
                "position": "m",
                "height": "mm",
                "force": "N",
                "wearer.points": "mm",
                "wearer.joints": "deg",
                "adc": "12bit",
            },
            "sensorInputs": sorted(self.sensors.allowed),
            "single": single,
        }
        self.capture_error = ""
        self.capture_version = self.frame["input"]["profileVersion"]
        self.recorder = self.archive.start(manifest)
        if single:
            self.recorder.append(self.frame)
        return self.recorder.id

    def submit(self, msg):
        if self.paused:
            raise Conflict("仿真暂停时不能送入新动作")
        if self.hardware.collecting:
            raise Conflict("本轮标定结束后再提交动作")
        obs = msg.get("observation")
        seq = obs.get("seq") if isinstance(obs, dict) else None
        at = self.times.get(seq) if type(seq) is int else None
        event = self.router.submit(msg, self.ref(), time.perf_counter() - at if at else None)
        if "body" in event["action"]:
            self.body.apply(event["action"]["body"])
        return event

    def config(self):
        g = self.glove
        return dict(
            version=__version__,
            hz=CONTROL_HZ,
            axes=AXES,
            roles=ROLE_NAMES,
            links=list(LINKS),
            specs=SPECS,
            conditions=BENCH_CASES,
            stroke=LIFT,
            periods=PERIODS,
            examples=EXAMPLES,
            body=self.body_spec,
            profile=g.sim.profile.as_dict(),
            settings=g.sim.settings(),
            mujoco=mujoco.__version__,
        )

    def state(self, revision=None, since=None):
        self._check_writer()
        n = min(len(self.times) - 1, CONTROL_HZ)
        span = self.times[self.seq] - self.times[self.seq - n]
        data = {
            "frame": self.frame,
            "hardware": self.hardware.snapshot(),
            "inputs": self.sensors.snapshot(),
            "score": self.router.score,
            "events": list(self.router.log)[-12:],
            "leases": self.router.snapshot(),
            "revision": self.revision,
            "paused": self.paused,
            "error": self.error,
            "late": self.late,
            "hz": round(n / span, 1) if span and not self.paused else 0,
            "recording": self.recorder.status() if self.recorder else None,
            "lastId": self.last_id,
            "captureError": self.capture_error,
        }
        if revision != self.revision:
            data["config"] = self.config()
        if since is not None:
            count = min(max(self.seq - since, 0), len(self.history), 400)
            data["rows"] = list(islice(reversed(self.history), count))[::-1]
        return data
