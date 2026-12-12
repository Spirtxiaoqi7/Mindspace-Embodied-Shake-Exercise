"""Synthetic USB surrogate for demos, reproducible tests and UI review."""

from __future__ import annotations

import math

from ..hand.calibration import SPREAD, Profile, clamp, empty_profile, factory_sensor
from ..hand.wire import Frame
from .qualification import PORTS
from .transport import Batch, Endpoint

PATTERNS = {
    "middle": (7, 8, 9),
    "partial": (8, 9, 11, 14),
    "all": PORTS,
    "drop": (7, 9),
    "none": (),
    "noisy": (7, 8, 9, 10, 11, 12, 14, 15, 16),
    "raw": (7, 8, 9),
}

# The fixture has its own ADC range. A mistaken pass through the hand
# simulator's inverse model would produce conspicuous out-of-range readings.
CURVES = Profile(
    tuple(
        factory_sensor(
            p,
            1930 + p * 48,
            352 if p % 3 else -320,
            peak=0.5 if p == 9 else None,
            fall=0.72,
            sigma=1.5,
        )
        for p in PORTS
    ),
    "试验设备 · 独立曲线",
)


class Fixture:
    """Produce 100 Hz frames with an independent, monotonic sample clock."""

    def __init__(self, now: float, pattern="middle"):
        if pattern not in PATTERNS:
            raise ValueError("未知试验信号")
        self.pattern = pattern
        self.start = now
        self.seq = 0
        self._sweep = None
        self._last = None
        self._settle_ticks = 0
        self.test_pose = None
        self._pose = 0.0
        self.spread = None

    @property
    def sweep(self):
        return self._sweep

    @sweep.setter
    def sweep(self, value):
        if self._sweep != value:
            self._settle_ticks = 5
        self._sweep = value
        self.test_pose = self.spread = None
        self._pose = 0.0

    @property
    def profile(self):
        return empty_profile() if self.pattern == "raw" else CURVES

    def _row(self, seq, stamp):
        t = seq / 100
        row = [0] * 16
        if self.test_pose is not None:
            self._pose += clamp(self.test_pose - self._pose, -0.024, 0.024)
        for p in PATTERNS[self.pattern]:
            if self.sweep is not None and (self.spread is None or self.spread == (p - 1 in SPREAD)):
                # The virtual subject pauses at either end of a 2.2 s sweep.
                q = (
                    self._pose
                    if self.test_pose is not None
                    else clamp((stamp - self.sweep - 0.62) / 2.2)
                )
            elif p - 1 in SPREAD:
                q = 0.5 + 0.32 * math.sin(t * 2.9 + p)
            else:
                q = 0.5 - 0.47 * math.cos(t * 2.24 + (p - 1) // 3 * 0.41)
            row[p - 1] = round(CURVES.sensors[p - 1].read(q) + math.sin(seq * 0.94 + p))
        if self.pattern == "noisy":
            row[7] = 2200 + (seq * 163 % 357) - 178
            row[10] = row[8]
            row[9] = row[13] = 1972 if seq % 26 < 12 else 0
            row[11] = row[15] = 2115 if seq % 27 < 14 else 0
            row[14] = 8
        if self._settle_ticks and self._last:
            # The virtual hand still has to get to the starting posture
            # physically. Do not inject a discontinuity at a button press.
            row = [
                int(clamp(x, old - 85, old + 85)) if old and x else x
                for x, old in zip(row, self._last, strict=True)
            ]
            self._settle_ticks -= 1
        self._last = tuple(row)
        return self._last

    def poll(self, now):
        stop = int((now - self.start) * 100 + 1e-6) + 1
        samples = []
        # Never backfill an absence or replay seconds of stale observations.
        if self.pattern != "none":
            for i in range(max(self.seq, stop - 20), stop):
                t = self.start + i / 100
                samples.append(Frame(t, self._row(i, t), i, t))
        self.seq = stop
        return Batch(
            endpoint=Endpoint("DEMO", "合成霍尔 · 试验设备", "demo"),
            fmt="fixture",
            frames=tuple(samples),
        )
