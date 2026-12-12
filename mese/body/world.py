"""Small simulation boundary shared by local controls, capture and policy adapters."""

from __future__ import annotations

import math
from collections.abc import Mapping
from copy import deepcopy
from numbers import Real

import mujoco as mj
import numpy as np

from ..hand.physics import AXES, BASE, JOINTS
from .model import (
    FIXTURE_HOME,
    FIXTURE_RANGE,
    MOUNT_POS,
    MOUNT_QUAT,
    STEP,
    WRIST,
    compiled,
)

GROUPS = (
    ("left_leg", "左腿"),
    ("right_leg", "右腿"),
    ("waist", "躯干"),
    ("left_arm", "左臂"),
    ("right_arm", "右臂"),
)
LABELS = {
    "hip_pitch": "髋屈伸",
    "hip_roll": "髋侧摆",
    "hip_yaw": "髋旋转",
    "knee": "膝屈伸",
    "ankle_pitch": "踝俯仰",
    "ankle_roll": "踝侧倾",
    "waist_yaw": "腰旋转",
    "waist_roll": "腰侧倾",
    "waist_pitch": "腰俯仰",
    "shoulder_pitch": "肩屈伸",
    "shoulder_roll": "肩侧摆",
    "shoulder_yaw": "肩旋转",
    "elbow": "肘屈伸",
    "wrist_roll": "腕滚转",
    "wrist_pitch": "腕俯仰",
    "wrist_yaw": "腕偏航",
}
# One rest pose. All subsequent commands are direct joint targets.
HOME = {
    "left_shoulder_pitch_joint": 0.10,
    "left_shoulder_roll_joint": 0.20,
    "left_elbow_joint": 1.05,
    "right_shoulder_pitch_joint": -0.20,
    "right_shoulder_roll_joint": -0.25,
    "right_elbow_joint": 0.62,
}


def _real(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return float(value)


def _joint_description(model, joint_id):
    joint = model.joint(joint_id)
    name = joint.name
    stem = name.removesuffix("_joint")
    if stem.startswith("waist_"):
        group, label = "waist", LABELS[stem]
    else:
        side, kind = stem.split("_", 1)
        group = side + ("_arm" if kind.startswith(("shoulder", "elbow", "wrist")) else "_leg")
        label = ("左" if side == "left" else "右") + LABELS[kind]
    link_id = int(model.jnt_bodyid[joint_id])
    return {
        "name": name,
        "label": label,
        "group": group,
        "min": float(joint.range[0]),
        "max": float(joint.range[1]),
        "home": HOME.get(name, 0.0),
        "unit": "rad",
        "link": model.body(link_id).name,
        "linkIndex": link_id - 1,
    }


class BodyWorld:
    """One fixed-base G1 with an articulated O6. No physical actuator transport."""

    def __init__(self):
        self.m = compiled()
        self.d = mj.MjData(self.m)
        self._post = self.m.body("fixture").id
        self._fixture = dict(FIXTURE_HOME)
        self._fixture_probe = mj.MjData(self.m)
        self._links = [self.m.body(i).name for i in range(1, self._post)]
        self._joints = [_joint_description(self.m, i) for i in range(29)]
        self._index = {j["name"]: i for i, j in enumerate(self._joints)}
        self._motors = np.array([self.m.actuator(j["name"]).id for j in self._joints])
        self._fingers = np.array([self.m.actuator(n).id for n in JOINTS])
        self._finger_q = self.m.jnt_qposadr[[self.m.joint(n).id for n in JOINTS]]
        self._finger_max = self.m.actuator_ctrlrange[self._fingers, 1]
        self._geom_links = ["floor" if not b else self.m.body(b).name for b in self.m.geom_bodyid]
        self._surface = [self.m.geom(i).name.partition("__")[0] for i in range(self.m.ngeom)]
        self.reset()

    def spec(self):
        def link(name):
            return {"name": name, "index": self._links.index(name)}

        return {
            "model": "G1 29-DoF + O6",
            "fixedBase": "pelvis",
            "gravity": self.m.opt.gravity.tolist(),
            "physicsHz": round(1 / STEP),
            "links": list(self._links),
            "joints": deepcopy(self._joints),
            "groups": [{"id": k, "label": v} for k, v in GROUPS],
            "rightWrist": link(WRIST),
            "rightPalm": link(BASE),
            "handAxes": list(AXES),
            "mount": {"pos": list(MOUNT_POS), "quat": list(MOUNT_QUAT)},
            "fixture": dict(FIXTURE_HOME, range={k: list(v) for k, v in FIXTURE_RANGE.items()}),
            "poseOrder": ["x", "y", "z", "qw", "qx", "qy", "qz"],
        }

    def reset(self):
        mj.mj_resetData(self.m, self.d)
        self._remainder = 0.0
        self._servo = np.zeros(6)
        self.d.qpos[:29] = self.d.ctrl[self._motors] = [j["home"] for j in self._joints]
        self._place_fixture(self.d, self._fixture)
        mj.mj_forward(self.m, self.d)
        self._home_qpos = self.d.qpos.copy()

    @staticmethod
    def _fixture_config(enabled, x, y, height):
        if not isinstance(enabled, bool):
            raise ValueError("fixture enabled must be boolean")  # noqa: TRY004 - API protocol
        requested = dict(FIXTURE_HOME, enabled=enabled)
        for key, value in (("x", x), ("y", y), ("height", height)):
            lo, hi = FIXTURE_RANGE[key]
            value = _real(value, key)
            if not lo <= value <= hi:
                raise ValueError(f"{key} outside [{lo}, {hi}] m")
            requested[key] = value
        return requested

    def fixture(self, enabled, x=0.475, y=-0.23, height=0.84):
        """Set a stationary test column. Coordinates and exposed height in metres."""
        requested = self._fixture_config(enabled, x, y, height)
        if requested == self._fixture:
            return
        if enabled:
            # Teleporting a fixed object through a link produces an impulse
            # unrelated to the trial. Probe both this pose and reset(), leaving
            # the running world untouched on rejection. Subsequent contacts are
            # solved normally by MuJoCo regardless of depth.
            probe = self._fixture_probe
            self._place_fixture(probe, requested)
            for label, q in (("当前", self.d.qpos), ("复位", self._home_qpos)):
                probe.qpos[:] = q
                mj.mj_fwdPosition(self.m, probe)
                depth = max(
                    (-c.dist for c in probe.contact if self._post in self.m.geom_bodyid[c.geom]),
                    default=0.0,
                )
                if depth > 0.001:
                    raise ValueError(
                        f"立柱与{label}姿态重叠 {depth * 1000:.1f} mm，请移远或调低立柱"
                    )
        self._fixture = requested
        self._place_fixture(self.d, requested)

    def restore_fixture(self, state):
        """Restore an already-recorded contact frame without rechecking occupancy."""
        cfg = self._fixture_config(*(state[n] for n in ("enabled", "x", "y", "height")))
        if state.get("radius", cfg["radius"]) != cfg["radius"]:
            raise ValueError("fixture radius does not match the model")
        self._fixture = cfg
        self._place_fixture(self.d, cfg)

    def _place_fixture(self, data, cfg):
        z = cfg["height"] - FIXTURE_RANGE["height"][1] / 2 if cfg["enabled"] else -3.0
        data.mocap_pos[self.m.body_mocapid[self._post]] = (cfg["x"], cfg["y"], z)

    def apply(self, targets):
        """Apply a sparse command atomically. Angles in radians, unspecified joints stay put."""
        if not isinstance(targets, Mapping):
            raise ValueError("expected joint names mapped to radians")  # noqa: TRY004 - API protocol
        pending = {}
        for name, value in targets.items():
            if name not in self._index:
                raise ValueError(f"unknown G1 joint {name!r}")
            i = self._index[name]
            j = self._joints[i]
            value = _real(value, name)
            if not j["min"] <= value <= j["max"]:
                raise ValueError(f"{name} outside [{j['min']}, {j['max']}] rad")
            pending[self._motors[i]] = value
        for i, value in pending.items():
            self.d.ctrl[i] = value

    def step(self, dt, axes):
        """Advance elapsed seconds. O6 order follows hand.physics.AXES."""
        dt = _real(dt, "dt")
        if dt < 0:
            raise ValueError("dt must be nonnegative")
        axes = np.asarray(axes)
        if axes.shape != (6,) or axes.dtype.kind not in "iuf" or not np.isfinite(axes).all():
            raise ValueError("expected six finite O6 axes")
        if (axes < 0).any() or (axes > 1).any():
            raise ValueError("O6 axes must be in [0, 1]")
        elapsed = self._remainder + dt
        n = int(elapsed / STEP + 1e-10)
        self._remainder = elapsed - n * STEP
        # Same speed-limited servo command as the hand bench, even on a batched update.
        while n:
            count = min(n, 4)
            self._servo += np.clip(axes - self._servo, -4 * count * STEP, 5 * count * STEP)
            self.d.ctrl[self._fingers] = self._servo * self._finger_max
            mj.mj_step(self.m, self.d, nstep=count)
            n -= count

    def _contacts(self):
        pairs = {}
        force = np.empty(6)
        for i, point in enumerate(self.d.contact):
            if point.efc_address < 0:
                continue
            mj.mj_contactForce(self.m, self.d, i, force)
            # The O6 fingertip solver can carry load across a 0.2 mm numeric
            # margin. Report the positive gap separately from penetration.
            if point.dist > 0 and force[0] <= 0:
                continue
            a, b = (self._geom_links[g] for g in point.geom)
            key = tuple(sorted((a, b)))
            row = pairs.setdefault(
                key, {"a": a, "b": b, "depth_mm": 0.0, "force_n": 0.0, "points": 0}
            )
            # Several meshes can belong to one link (torso, badge, head).
            # Report the surfaces only when the link names alone are ambiguous.
            if not row["points"] or -1000 * point.dist > row["depth_mm"]:
                surfaces = [self._surface[g] for g in point.geom]
                if surfaces != [a, b]:
                    row["surfaces"] = surfaces
                else:
                    row.pop("surfaces", None)
            if point.includemargin > 0:
                row["margin_mm"] = round(float(point.includemargin) * 1000, 5)
                gap = max(0.0, round(float(point.dist) * 1000, 5))
                row["gap_mm"] = min(gap, row.get("gap_mm", gap))
            row["points"] += 1
            row["force_n"] += max(0.0, float(force[0]))
            row["depth_mm"] = max(row["depth_mm"], -1000 * float(point.dist))
        for row in pairs.values():
            row["depth_mm"] = round(row["depth_mm"], 4)
            row["force_n"] = round(row["force_n"], 4)
        return list(pairs.values())

    def snapshot(self):
        """Export post-integration kinematics and contacts at the same instant."""
        mj.mj_forward(self.m, self.d)
        return {
            "time": round(float(self.d.time), 8),
            "q": self.d.qpos[:29].round(8).tolist(),
            "target": self.d.ctrl[self._motors].tolist(),
            "poses": np.column_stack((self.d.xpos[1 : self._post], self.d.xquat[1 : self._post]))
            .round(8)
            .tolist(),
            "fixture": dict(self._fixture),
            "hand": (self.d.qpos[self._finger_q] / self._finger_max).round(6).tolist(),
            "contacts": self._contacts(),
        }
