"""Device-local calibration and non-destructive, per-wire sweep capture."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from ..hand.calibration import (
    SPREAD,
    Profile,
    empty_profile,
    fit_sweep,
    simulation_profile,
)
from .fixture import CURVES
from .qualification import PORTS


def version(profile):
    data = json.dumps(profile.as_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


def by_role(profile: Profile, mapping):
    # A calibration follows its physical wire, even when the user changes
    # the role assignment of that wire in the hand definition.
    physical = {sensor.port: sensor for sensor in profile.sensors}
    return Profile(tuple(physical[p] for p in mapping), profile.label)


def measured_profile(data, *, allow_demo=False):
    profile = Profile.load(data)
    lookup = {s.values for s in simulation_profile().sensors}
    if not allow_demo:
        lookup.update(s.values for s in CURVES.sensors)
        if profile.label.startswith("试验设备"):
            raise ValueError("试验设备标定仅适用于演示")
    if "模拟" in profile.label or any(s.enabled and s.values in lookup for s in profile.sensors):
        raise ValueError("实测端口需要单独标定，请勿导入手部模拟曲线")
    return profile


class ProfileStore:
    """One local JSON file per device/protocol. Demo fixtures never touch it."""

    def __init__(self, data):
        self.directory = Path(data) / "hardware" if data is not None else None
        self.cache = {}

    def path(self, key):
        digest = hashlib.sha256(key.encode()).hexdigest()[:24]
        return self.directory / f"hand_{digest}.json"

    def load(self, key):
        if key in self.cache:
            return self.cache[key]
        if self.directory is None:
            return empty_profile()
        try:
            return measured_profile(json.loads(self.path(key).read_text(encoding="utf-8")))
        except FileNotFoundError:
            return empty_profile()

    def save(self, key, profile):
        if self.directory is not None:
            self.directory.mkdir(parents=True, exist_ok=True)
            out = self.path(key)
            path = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=self.directory, mode="w", encoding="utf-8", suffix=".tmp", delete=False
                ) as tmp:
                    path = Path(tmp.name)
                    json.dump(profile.as_dict(), tmp, ensure_ascii=False, allow_nan=False)
                os.replace(path, out)
            finally:
                if path is not None:
                    path.unlink(missing_ok=True)
        self.cache[key] = profile


class Sweep:
    """All retained channels must stay qualified for the complete sweep."""

    def __init__(self, profile, ports, spread):
        self.profile = profile
        self.spread = spread
        self.ports = {
            s.port
            for i, s in enumerate(profile.sensors)
            if s.port in ports and (i in SPREAD) == spread
        }
        if not self.ports:
            raise ValueError("请先选择有信号的" + ("横摆" if spread else "握拳") + "通道")
        self.frames = []

    def push(self, frame, qualified):
        self.ports.intersection_update(qualified)
        if not self.ports:
            raise ValueError("标定通道信号中断，已保留原有曲线")
        if len(self.frames) >= 12000:
            raise ValueError("标定样本已满，请重新录制一轮单向动作")
        self.frames.append(frame.adc)

    def finish(self):
        # A few initial readings can still describe repositioning after the
        # start click. They would put the detected start of a sweep at t=0,
        # biasing every fitted pose fraction, including the magnetic peak.
        n = len(self.frames)
        settle = min(max(0, n - 30), round(0.025 * n))
        rows = [
            tuple(row[p - 1] if p in self.ports else 0 for p in PORTS)
            for row in self.frames[settle:]
        ]
        fitted = fit_sweep(rows, self.profile, self.spread)
        saved = [s.port for s in fitted.sensors if s.port in self.ports and s.enabled]
        if not saved:
            raise ValueError("选中的端口未取得有效曲线，请重新标定")
        updated = tuple(
            s if s.port in saved else prior
            for s, prior in zip(fitted.sensors, self.profile.sensors, strict=True)
        )
        return Profile(updated, fitted.label), sorted(saved)

    def summary(self):
        return {"n": len(self.frames), "spread": self.spread, "ports": sorted(self.ports)}
