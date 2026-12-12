"""Identify repeat near-zero dropouts independently of hand calibration.

Use the original sample stream, not the UI decimation or the decoded pose.
Ports in reports are one-based and always follow the physical connector.
"""

from collections import deque

import numpy as np


def bouncing(frames):
    """Repeated hard transitions between the ADC floor and a distant value.

    A single drop, an ordinary reversal or a moving signal that never touches
    the floor cannot cause a flag. Require a significant fraction in both
    bands to avoid classifying a couple of isolated noise spikes as a pattern.
    """
    a = np.asarray(frames)
    low = a <= 24
    high = a >= 180
    jumps = np.count_nonzero((low[:-1] & high[1:]) | (high[:-1] & low[1:]), axis=0)
    needed = max(3, len(a) * 0.075)
    return (jumps >= 4) & (low.sum(axis=0) >= needed) & (high.sum(axis=0) >= needed)


class SignalHealth:
    def __init__(self):
        self.rows = deque(maxlen=1024)
        self.next_check = 0.0
        self.excluded = frozenset()
        self.report = {"floor": [], "bounce": [], "pairs": []}

    def update(self, stamp, raw):
        self.rows.append((stamp, tuple(raw)))
        if stamp < self.next_check:
            return self.excluded
        self.next_check = stamp + 0.1
        while self.rows and self.rows[0][0] < stamp - 1.05:
            self.rows.popleft()
        if len(self.rows) < 8 or stamp - self.rows[0][0] < 0.45:
            return self.excluded
        window = np.array([r for _, r in self.rows], dtype=np.int32)
        floor = (np.flatnonzero(window.max(axis=0) <= 24) + 1).tolist()
        ports = (np.flatnonzero(bouncing(window)) + 1).tolist()
        pairs = []
        # Describe matching plateaus without assigning their physical cause.
        for a in ports:
            for b in ports:
                if a >= b or ((a - 1) ^ (b - 1)) not in (1, 2, 4, 8):
                    continue
                x, y = window[:, a - 1], window[:, b - 1]
                high = (x >= 180) & (y >= 180)
                if high.sum() >= 4 and np.median(np.abs(x[high] - y[high])) <= 8:
                    pairs.append([a, b])
        self.excluded = frozenset(ports)
        self.report = {"floor": floor, "bounce": ports, "pairs": pairs}
        return self.excluded
