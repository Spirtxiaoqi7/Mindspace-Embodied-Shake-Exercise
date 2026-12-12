"""Causal ADC test source. Only its 16 raw integers are sent to Decoder."""

import math
from collections import deque
from dataclasses import replace
from random import Random

from .calibration import clamp, factory_sensor, simulation_profile

PERIODS = {"grasp": 8.3, "turn": 5.6, "pause": 7.0, "fast": 3.4, "manual": None}


def ramp(t, a, b):
    r = clamp((t - a) / (b - a))
    return r * r * (3 - 2 * r)


def stimulus(mode, elapsed, pause_at=0.5):
    """Test voltages are parameterized by virtual finger closure, not O6 axes."""
    if mode == "grasp":
        q = ramp(elapsed, 0.55, 2.52) - ramp(elapsed, 5.32, 7.04)
        lift = float(2.92 <= elapsed < 4.34)
    elif mode == "turn":
        q = 0.50 * (ramp(elapsed, 0.48, 1.81) - ramp(elapsed, 2.1, 3.8))
        lift = 0.0
    elif mode == "pause":
        q = (
            pause_at * ramp(elapsed, 0.36, 1.55)
            + (1 - pause_at) * ramp(elapsed, 2.97, 4.18)
            - ramp(elapsed, 5.03, 6.51)
        )
        lift = 0.0
    elif mode == "fast":
        q = sum(
            ramp(elapsed, a, a + 0.18) - ramp(elapsed, a + 0.25, a + 0.43)
            for a in (0.37, 1.25, 2.13)
        )
        lift = 0.0
    else:
        raise ValueError("未知模拟模式")
    return [q, min(1, q * 2.7), q, q, q, q], lift


def as_roles(dials, lateral=(0.5,) * 4):
    thumb, opp, index, middle, ring, little = dials
    pose = []
    for j, c in enumerate((little, ring, middle, index)):
        # Different link motion, even on the same finger.
        offset = 0.038 * math.sin(2 * math.pi * c)
        pose += [lateral[j], clamp(c + offset), clamp(c - offset)]
    return (*pose, opp, thumb, thumb + 0.02 * math.sin(math.pi * thumb), thumb)


class SignalSource:
    def __init__(self, profile=None, seed=618):
        self.profile = profile or simulation_profile()
        self.rng = Random(seed)
        self.mode = "grasp"
        self.elapsed = 0.0
        self.dials = [0.0] * 6
        self.lateral = [0.5] * 4
        self.lift = 0.0
        self.noise = 1.6
        self.speed = 1.0
        self.hz = 200
        self.overrides = {}  # keyed by physical one-based port
        self.loop = True
        self.focus = 9
        self.skew_ms = 0
        self.recent_middle = deque(maxlen=50)

    def peak_pose(self):
        i = next((k for k, s in enumerate(self.profile.sensors) if s.port == self.focus), 8)
        sensor = self.profile.sensors[i]
        if sensor.peak is None or i in (0, 3, 6, 9):
            return 0.5
        target = sensor.peak / (len(sensor.values) - 1)
        low, high = 0.0, 1.0
        for _ in range(13):
            q = (low + high) * 0.5
            actual = as_roles([q, min(1, q * 2.7), q, q, q, q])[i]
            if actual < target:
                low = q
            else:
                high = q
        return (low + high) * 0.5

    def advance(self, dt):
        if self.mode == "manual":
            return False
        self.elapsed += dt * self.speed
        reset = False
        if self.elapsed >= PERIODS[self.mode]:
            if self.loop:
                self.elapsed %= PERIODS[self.mode]
                reset = True
            else:
                self.elapsed = PERIODS[self.mode]
        self.dials, self.lift = stimulus(
            self.mode, self.elapsed, self.peak_pose() if self.mode == "pause" else 0.5
        )
        return reset

    def sample(self):
        raw = [0] * 16
        pose = list(as_roles(self.dials, self.lateral))
        # A negative setting delays the proximal sensor. Positive delays
        # the tip. Both use past inputs, also while dragging a manual dial.
        self.recent_middle.append((pose[7], pose[8]))
        steps = min(round(abs(self.skew_ms) * self.hz / 1000), len(self.recent_middle) - 1)
        if steps:
            side = int(self.skew_ms > 0)
            pose[7 + side] = self.recent_middle[-1 - steps][side]
        for q, s in zip(pose, self.profile.sensors, strict=True):
            v = s.read(q) + self.rng.gauss(0, self.noise)
            raw[s.port - 1] = self.overrides.get(s.port, round(clamp(v, 0, 4095)))
        return tuple(raw)

    def set_curve(self, port, start, span, peak, fall):
        if not (
            0 <= start <= 4095
            and 0 <= start + span <= 4095
            and abs(span) >= 60
            and (peak is None or 0.2 <= peak <= 0.85)
            and 0.15 <= fall <= 1.0
        ):
            raise ValueError("请检查起点、量程、峰位和回落幅度")
        sensor = factory_sensor(port, start, span, peak, fall)
        self.profile = replace(
            self.profile,
            sensors=tuple(sensor if s.port == port else s for s in self.profile.sensors),
        )

    def settings(self):
        return {
            "mode": self.mode,
            "hz": self.hz,
            "noise": self.noise,
            "skewMs": self.skew_ms,
            "speed": self.speed,
            "overrides": self.overrides.copy(),
            "lateral": self.lateral.copy(),
            "loop": self.loop,
        }
