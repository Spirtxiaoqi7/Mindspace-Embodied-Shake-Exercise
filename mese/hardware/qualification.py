"""Causal electrical qualification before calibration and consent.

Internal arrays are ordered by physical P number. Status is independent of the
simulated sensor values. Near-identical but motionless plateaus alone cannot
establish which wire is connected to which sensor.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from ..hand.health import bouncing

PORTS = tuple(range(1, 17))
FLOOR = 48
CEILING = 4047
STALE_S = 0.18
WINDOW_S = 0.80
READY_S = 0.58
RECOVER_S = 0.30
MIN_SAMPLES = 12


class OfferGate:
    """Wait for sustained evidence before offering a live wire to the user.

    This is deliberately separate from the control path. An operator can
    inspect every qualifying signal, and previously adopted channels keep
    the faster recovery timing in Qualifier. Held frames never count twice.
    """

    FIRST_HOLD = 0.52
    FLICKER_HOLD = 1.8
    RECENT_LOSS = 2.5

    def __init__(self):
        self._since = {}
        self._lost = {}
        self.ready = frozenset()

    def observe(self, stamp, valid):
        for port in self._since.keys() - valid:
            del self._since[port]
            self._lost[port] = stamp
        steady = set()
        for port in valid:
            first = self._since.setdefault(port, stamp)
            flickering = port in self._lost and first - self._lost[port] < self.RECENT_LOSS
            hold = self.FLICKER_HOLD if flickering else self.FIRST_HOLD
            if stamp - first >= hold:
                steady.add(port)
        self.ready = frozenset(steady)


class Qualifier:
    """Instant mute on missing signal; require fresh evidence before reuse."""

    def __init__(self):
        self._rows = deque(maxlen=640)
        self._last = None
        self._next_check = 0.0
        self._valid_since = [None] * 16
        self._seen = [False] * 16
        self._stats = ["probing"] * 16
        self.status = ["probing"] * 16
        self.static = [False] * 16
        self.pairs = []
        self.ready = frozenset()

    def _statistics(self):
        a = np.array([row for _, row in self._rows], dtype=np.int32)
        good = (a >= FLOOR) & (a <= CEILING)
        observed = good.mean(axis=0)
        bounce = bouncing(a)
        # Second differences preserve smooth high-amplitude sweeps while
        # exposing broadband jitter that a simple "ADC > 0" test would accept.
        diff = np.diff(a, axis=0)
        rough = np.median(np.abs(np.diff(diff, axis=0)), axis=0)
        reversals = ((diff[1:] * diff[:-1] < 0) & (np.abs(diff[1:] - diff[:-1]) > 50)).mean(axis=0)
        noisy = ((rough > 33) & (reversals > 0.16)) | (rough > 85)
        spread = np.ptp(a, axis=0)
        self._stats = [
            "bounce"
            if bounce[i]
            else "empty"
            if observed[i] < 0.88
            else "noise"
            if noisy[i]
            else "ready"
            for i in range(16)
        ]
        self.static = [bool(spread[i] <= 24 and observed[i] >= 0.98) for i in range(16)]
        self.pairs = []
        self._duplicates(a, good, spread)

    def _duplicates(self, a, good, spread):
        # Look at whole traces, never quarantine two sensors merely because
        # they happen to have the same baseline or cross at the same instant.
        candidates = [i for i in range(16) if self._stats[i] in ("ready", "bounce")]
        if len(candidates) < 2:
            return
        lo, hi = a.min(axis=0), a.max(axis=0)
        for k, i in enumerate(candidates):
            for j in candidates[k + 1 :]:
                if self._stats[i] == self._stats[j] == "bounce":
                    ok = good[:, i] & good[:, j]
                    if ok.sum() >= 4 and np.median(np.abs(a[ok, i] - a[ok, j])) <= 8:
                        self.pairs.append([i + 1, j + 1])
                    continue
                if "bounce" in (self._stats[i], self._stats[j]):
                    continue
                if abs(int(lo[i] - lo[j])) > 14 or abs(int(hi[i] - hi[j])) > 14:
                    continue
                if min(spread[i], spread[j]) < 4:
                    continue
                x, y = a[:, i], a[:, j]
                identical = np.array_equal(x, y) and len(np.unique(x)) >= 4
                mirrored = False
                if min(spread[i], spread[j]) >= 50:
                    delta = np.abs(x - y)
                    if delta.max() <= 15 and delta.mean() < 5:
                        xx, yy = x - x.mean(), y - y.mean()
                        mirrored = np.dot(xx, yy) > 0.996 * np.linalg.norm(xx) * np.linalg.norm(yy)
                if identical or mirrored:
                    self.pairs.append([i + 1, j + 1])
                    self._stats[i] = self._stats[j] = "duplicate"

    def push(self, stamp: float, raw: tuple[int, ...]):
        if self._last and stamp - self._last[0] > STALE_S:
            self.__init__()
        self._rows.append((stamp, raw))
        # A low-rate device may supply fewer than 12 rows in 0.8 s. Keep
        # enough actual samples without ever reusing the simulator's ticks.
        while len(self._rows) > MIN_SAMPLES and self._rows[0][0] < stamp - WINDOW_S:
            self._rows.popleft()
        if len(self._rows) >= MIN_SAMPLES and stamp >= self._next_check:
            self._statistics()
            self._next_check = stamp + 0.065
        previous = self._last
        self._last = (stamp, raw)
        # Isolated abrupt changes crossing a substantial part of the ADC range
        # are not allowed to control one frame before window diagnostics catch up.
        spike_limit = 220 + 6200 * min(0.06, stamp - previous[0]) if previous else 4096
        ready = set()
        for i, value in enumerate(raw):
            reason = self._stats[i]
            if reason == "bounce":
                pass
            elif not FLOOR <= value <= CEILING:
                reason = "empty"
            elif previous and abs(value - previous[1][i]) > spike_limit:
                reason = "spike"
            if reason not in ("ready", "probing"):
                self._valid_since[i] = None
            else:
                if self._valid_since[i] is None:
                    self._valid_since[i] = stamp
                minimum = RECOVER_S if self._seen[i] else READY_S
                if reason == "ready" and stamp - self._valid_since[i] >= minimum:
                    ready.add(i + 1)
                    self._seen[i] = True
                else:
                    reason = "probing"
            self.status[i] = reason
        self.ready = frozenset(ready)
        return self.ready
