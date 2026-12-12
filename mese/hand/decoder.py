"""Streaming, causal estimator. Its only inputs are timestamped 16-ADC frames
and a calibration profile. No demo timing, hand pose, object or contact state.
"""

import itertools
import math
from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from itertools import product
from statistics import median

from .calibration import GROUPS, SPREAD, Profile, clamp
from .health import SignalHealth

# LinkerHand O6 CAN order: thumb flex, thumb swing, index, middle, ring, little.
O6_GROUPS = ((13, 14, 15), (12,), (10, 11), (7, 8), (4, 5), (1, 2))
O6_WEIGHTS = ((0.44, 0.32, 0.24), (1.0,), (0.52, 0.48), (0.52, 0.48), (0.52, 0.48), (0.52, 0.48))
BAD = frozenset(("off", "fault", "ambiguous", "quiet", "bounce"))


@dataclass(frozen=True)
class Estimate:
    stamp: float
    raw: tuple[int, ...]  # physical port order
    roles: tuple[float, ...]  # logical role order
    states: tuple[str, ...]  # logical role order
    axes: tuple[float, ...]  # normalized closing fractions, O6 CAN order
    quality: tuple[str, ...]
    gap: bool

    def bytes(self, rest=(255,) * 6, closed=(0,) * 6):
        return tuple(
            round(a + (b - a) * t) for a, b, t in zip(rest, closed, self.axes, strict=True)
        )


class Inverse:
    """One or two inverse lookup tables for a calibrated transducer."""

    def __init__(self, cal):
        self.cal = cal
        n = len(cal.values) - 1
        self.turn = cal.peak / n if cal.peak else None
        self.segments = []
        self.low, self.high = min(cal.values), max(cal.values)
        self.span = self.high - self.low
        self.tol = max(3.2 * cal.sigma, 2.0)
        for lo, hi in [(0, n)] if not cal.peak else [(0, cal.peak), (cal.peak, n)]:
            y = cal.values[lo : hi + 1]
            sign = 1 if y[-1] > y[0] else -1
            self.segments.append((tuple(sign * v for v in y), sign, lo, n))

    def candidates(self, raw, linked=False):
        if not self.cal.enabled:
            return []
        err = max(self.low - raw, raw - self.high)
        if err > max(5 * self.cal.sigma, 0.095 * self.span, 8) or (
            raw in (0, 4095) and err > self.tol
        ):
            return []
        v = clamp(raw, self.low, self.high)
        choices = []
        # A noisy return can dip just beyond the full-fist endpoint, where
        # the near-open solution still exists. Keep a clamped endpoint in
        # contention when another flexion sensor can disambiguate it.
        extension = max(self.tol, 0.13 * self.span, 5 * self.cal.sigma) if linked else self.tol
        for branch, (vals, sign, lo, n) in enumerate(self.segments):
            t = sign * v
            if vals[0] - extension <= t <= vals[-1] + extension:
                j = bisect_left(vals, t)
                if j == 0:
                    u = 0.0
                elif j == len(vals):
                    u = float(len(vals) - 1)
                else:
                    delta = vals[j] - vals[j - 1]
                    u = j - 1 + (t - vals[j - 1]) / delta if delta > 0 else j - 0.5
                choices.append(((lo + u) / n, branch))
        return choices


class Tracker:
    """Per-sensor state. An adaptive one-pole filter follows fast motion."""

    def __init__(self, cal, default):
        self.inverse = Inverse(cal)
        self.value = default
        self.ready = False
        self.branch = None
        self.at_peak = False
        self.last_q = None
        self.velocity = 0.0
        self.pending = None
        self.pending_time = 0.0
        self.miss = 0.0

    def update(self, q, dt):
        if not self.ready:
            self.value = q
            self.ready = True
        else:
            # One Euro principle, in normalized hand units/s. The derivative
            # follows the unsmoothed observation, not the filtered lag.
            v = (q - self.last_q) / dt
            self.velocity += (v - self.velocity) * (1 - math.exp(-2 * math.pi * 5 * dt))
            cutoff = min(45.0, 5.0 + 11.0 * abs(self.velocity))
            alpha = 1 - math.exp(-2 * math.pi * cutoff * dt)
            self.value += clamp(alpha * (q - self.value), -dt * 12.0, dt * 12.0)
        self.last_q = q
        return self.value

    def decide(self, variants, voted, decisive, reference, dt):
        inv = self.inverse
        if not variants:
            self.miss += dt
            if self.miss > 0.15:
                self.branch = None
                self.ready = False
                self.at_peak = False
                self.velocity = 0.0
            return "fault" if inv.cal.enabled else "off"
        self.miss = 0.0
        if inv.turn is None:
            self.update(variants[0][0], dt)
            return "direct"
        peak = inv.turn
        q, branch = voted
        close = all(abs(c[0] - peak) < 0.097 for c in variants)
        unique = len(variants) == 1
        if close:
            self.at_peak = True
        elif (
            not unique
            and reference is not None
            and (
                (self.at_peak and abs(reference - peak) < 0.045)
                or ((q - peak) * (reference - peak) < 0 and (self.at_peak or branch != self.branch))
            )
        ):
            # With an asymmetric peak, one inverse can be nearer merely
            # because its limb is shorter. Wait for the partner to indicate
            # a side instead of inferring a reversal from that distance.
            return "ambiguous"
        if not unique and not decisive:
            if close:
                # The slope vanishes here. Do not amplify a one-count change.
                q = (
                    clamp(reference, peak - 0.09, peak + 0.09)
                    if reference is not None and abs(reference - peak) < 0.10
                    else peak
                )
                self.update(q, dt)
                return "peak"
            # Without independent evidence after a peak, the two inverse
            # solutions are indistinguishable. Keep a known side only while
            # it is reachable without crossing the peak.
            if (
                self.at_peak
                or self.branch is None
                or (
                    reference is not None
                    and abs(variants[self.branch][0] - reference) > 0.27
                    and (variants[self.branch][0] - peak) * (reference - peak) < 0
                    and abs(variants[self.branch][0] - peak) >= abs(self.value - peak)
                )
                or (
                    self.ready
                    and abs(self.value - peak) < 0.125
                    and abs(self.velocity) * dt > 0.025
                )
            ):
                self.at_peak = True
                return "ambiguous"
            q, branch = variants[self.branch]
        if self.branch is not None and branch != self.branch:
            # A single bad neighbour cannot teleport a finger to the other side.
            crossing = (
                self.at_peak and decisive and reference is not None and abs(reference - q) < 0.13
            )
            if self.ready and not crossing and abs(q - self.value) > max(0.16, dt * 10.0):
                if reference is not None and abs(reference - q) > 0.26:
                    return "ambiguous"
                if self.pending != branch:
                    self.pending, self.pending_time = branch, 0.0
                self.pending_time += dt
                if self.pending_time < 0.045:
                    return "ambiguous"
        self.pending = None
        self.branch = branch
        if not close:
            self.at_peak = False
        if reference is not None and abs(reference - q) < 0.17:
            # Downweight the locally ill-conditioned inverse at a turning point.
            blend = clamp(1 - abs(q - peak) / 0.15) * 0.85
            q += blend * (reference - q)
        self.update(q, dt)
        return "peak" if close else ("after" if branch else "before")


def _vote(indices, observations):
    """Compare only simultaneous readings from mechanically coupled links.
    Independent monotone sensors retain their own values. Both may be folded.
    """
    pairs = []
    for combo in product(*(observations[i] for i in indices)):
        values = [a[0] for a in combo]
        distance = max(values) - min(values)
        pairs.append((distance, combo))
    pairs.sort(key=lambda p: p[0])
    best, winning = pairs[0]
    for j, i in enumerate(indices):
        peers = [v[0] for k, v in enumerate(winning) if k != j]
        reference = median(peers) if peers else None
        alt = min(
            (distance for distance, combo in pairs if combo[j][1] != winning[j][1]), default=9.0
        )
        decisive = bool(peers) and best <= 0.22 and alt - best > 0.032
        # A non-unique second sensor cannot be treated as independent evidence.
        if not decisive and not any(len(observations[k]) == 1 for k in indices if k != i):
            reference = None
        yield i, winning[j], decisive, reference


class PairMotion:
    """A steady, in-range wire is not always independent directional evidence.

    Only check a reference when a *folded* link undergoes a substantial
    swing. A pure monotonic group and all splay channels are unaffected.
    """

    def __init__(self, linked, reference):
        self.linked = linked
        self.reference = reference
        self.anchor = None
        self.quiet = False
        self.samples = 0

    def update(self, stamp, raw):
        x = raw[self.linked.cal.port - 1]
        y = raw[self.reference.cal.port - 1]
        # Compare with an anchored deadband, not consecutive noisy derivatives.
        threshold = max(0.038 * self.reference.span, 5 * self.reference.cal.sigma)
        if self.anchor is None or abs(y - self.anchor[2]) > threshold:
            self.anchor = (stamp, x, y)
            self.samples = 0
            self.quiet = False
        elif not self.quiet and stamp - self.anchor[0] > 1.35:
            self.anchor = (stamp, x, y)
            self.samples = 0
        else:
            self.samples += 1
            if (
                self.samples >= 3
                and stamp - self.anchor[0] >= 0.035
                and (
                    abs(x - self.anchor[1])
                    > max(0.24 * self.linked.span, 9 * self.linked.cal.sigma)
                )
            ):
                self.quiet = True
        return self.quiet


class LinkOffset:
    """Align a folded link and a direct link when one starts moving first.

    Use a time window rather than a fixed number of frames. A proximal reading
    lagging the tip can otherwise push a confirmed crossing back to the first
    branch. The auxiliary reading itself is never shifted in the output.
    """

    def __init__(self):
        self.samples = deque(maxlen=128)
        self.shift = 0.0
        self.until = 0.0
        self.direction = 0
        self.direct_history = deque(maxlen=200)
        self.delays = deque(maxlen=7)
        self.delay_until = 0.0

    def _lag(self, t, target, sign):
        # If the reference leads, match positions observed in both links
        # on the approach, never by fitting values at the ambiguous peak.
        for (t1, y1), (t0, y0) in itertools.pairwise(reversed(self.direct_history)):
            if t - t0 > 0.27:
                break
            if (y1 - target) * sign >= 0 and (target - y0) * sign > 0:
                dt = t - (t0 + (t1 - t0) * (target - y0) / (y1 - y0))
                if 0.025 < dt < 0.24:
                    self.delays.append(dt)
                    if len(self.delays) >= 3:
                        self.delay_until = t + 0.30
                break

    def _at(self, when, default):
        for (t1, y1), (t0, y0) in itertools.pairwise(reversed(self.direct_history)):
            if t1 >= when >= t0:
                return y0 + (y1 - y0) * (when - t0) / (t1 - t0)
        return default

    def project(self, stamp, folded, direct):
        if self.direct_history and stamp - self.direct_history[-1][0] > 0.10:
            self.direct_history.clear()
            self.delays.clear()
            self.delay_until = 0
        self.direct_history.append((stamp, direct))
        if self.delays and self.delay_until and stamp > self.delay_until:
            self.delays.clear()
            self.delay_until = 0
        if not folded.ready or folded.branch is None or folded.miss > 0:
            self.samples.clear()
            self.shift = 0.0
            return direct
        samples = self.samples
        while samples and samples[0][0] < stamp - 0.115:
            samples.popleft()
        if len(samples) >= 3 and stamp - samples[0][0] >= 0.05:
            # The last accepted, unfiltered tip position and the matching
            # direct measurement are both from the previous complete scan.
            prev = samples[-1][2]
            dx = folded.last_q - samples[0][1]
            dy = prev - samples[0][2]
            offset = folded.last_q - prev
            turn = folded.inverse.turn
            if (
                folded.at_peak
                and abs(turn - prev) > 0.17
                and abs(offset) > 0.125
                and abs(dx) > 0.045
                and dx * (turn - prev) > 0
                and self.shift == 0
            ):
                # The holder may already be crossing when the proximal link
                # first moves. Anchor its displacement at the observed peak;
                # a stationary/missing reference still cannot cast a vote.
                self.shift = turn - prev
                self.until = stamp + 0.22
                self.direction = 1 if dx > 0 else -1
            elif not folded.at_peak and abs(dy) > 0.025 and abs(dx) > 0.036 and dx * dy > 0:
                if abs(offset) > 0.095 and dy * offset > 0:
                    self.shift = clamp(offset, -0.55, 0.55)
                    self.until = stamp + 0.195
                    self.direction = 1 if dy > 0 else -1
                elif (
                    dy * offset < 0
                    and abs(offset) > 0.095
                    and abs(folded.last_q - turn) > 0.115
                    and 0.035 < folded.last_q < 0.965
                    and not self.shift
                ):
                    self._lag(samples[-1][0], folded.last_q, dy)
                elif abs(offset) < 0.06:
                    self.shift = 0.0
            if dy * self.direction < -0.026:
                self.shift = 0.0
        samples.append((stamp, folded.last_q, direct))
        if stamp > self.until:
            self.shift = 0.0
        if not self.shift and self.delay_until > stamp and self.delays:
            return self._at(stamp - median(self.delays), direct)
        return clamp(direct + self.shift)


class Decoder:
    def __init__(self, profile: Profile):
        self.profile = profile
        self.trackers = [
            Tracker(s, 0.5 if i in SPREAD else 0.0) for i, s in enumerate(profile.sensors)
        ]
        self.previous = None
        self.last_axes = [0.0] * 6
        self.n = 0
        self.gaps = 0
        self.health = SignalHealth()
        self._reset_pairs()

    def _reset_pairs(self):
        self.pairs = [
            (i, j, PairMotion(self.trackers[i].inverse, self.trackers[j].inverse))
            for g in GROUPS
            for i in g
            for j in g
            if i != j
            and self.profile.sensors[i].peak is not None
            and self.profile.sensors[j].peak is None
            and self.profile.sensors[j].enabled
        ]
        self.shifts = {i: LinkOffset() for i, j, _ in self.pairs if i < 12}

    def step(self, stamp, raw):
        if len(raw) != 16 or any(type(a) is not int or not 0 <= a <= 4095 for a in raw):
            raise ValueError("需要 P01–P16 的 16 个 12 位 ADC 整数")
        if not math.isfinite(stamp) or self.previous is not None and stamp <= self.previous:
            raise ValueError("采样时间必须递增")
        gap = self.previous is not None and stamp - self.previous > 0.15
        dt = clamp(stamp - self.previous if self.previous is not None else 0.005, 0.0001, 0.15)
        if gap:
            self.gaps += 1
            self.health = SignalHealth()
            # Old velocity and branch are no longer evidence after a dropout.
            self.trackers = [
                Tracker(s, t.value)
                for s, t in zip(self.profile.sensors, self.trackers, strict=True)
            ]
            self._reset_pairs()
        self.previous = stamp
        self.n += 1
        excluded = self.health.update(stamp, raw)
        observations = [
            [] if s.port in excluded else t.inverse.candidates(raw[s.port - 1])
            for s, t in zip(self.profile.sensors, self.trackers, strict=True)
        ]
        states = ["off"] * 16
        quiet = set()
        refs = {}
        for i, j, guard in self.pairs:
            if observations[i] and observations[j]:
                if guard.update(stamp, raw):
                    quiet.add(j)
                if i in self.shifts:
                    refs[j] = self.shifts[i].project(stamp, self.trackers[i], observations[j][0][0])
        for group in GROUPS:
            present = []
            for i in group:
                if i in quiet:
                    self.trackers[i].update(observations[i][0][0], dt)
                    states[i] = "quiet"
                elif observations[i]:
                    present.append(i)
                else:
                    states[i] = self.trackers[i].decide([], None, False, None, dt)
                    if self.profile.sensors[i].port in excluded:
                        states[i] = "bounce"
            if not present:
                continue
            for i in present:
                tracker = self.trackers[i]
                curve = tracker.inverse
                if curve.turn is None or len(observations[i]) > 1:
                    continue
                val = raw[curve.cal.port - 1]
                # Retain ambiguity just outside a noisy endpoint even if a
                # peer drops out. A clear return to rest can still re-anchor.
                near_return = (tracker.at_peak or tracker.branch == 1) and (
                    abs(val - curve.cal.values[-1])
                    < 0.6 * abs(curve.cal.values[-1] - curve.cal.values[0])
                )
                if len(present) > 1 or near_return:
                    observations[i] = curve.candidates(val, True)
            if all(len(observations[i]) == 1 for i in present):
                for i in present:
                    reference = None
                    if self.trackers[i].inverse.turn is not None and len(present) > 1:
                        reference = median(observations[k][0][0] for k in present if k != i)
                    states[i] = self.trackers[i].decide(
                        observations[i], observations[i][0], False, reference, dt
                    )
            else:
                projected = observations
                for j in present:
                    if j in refs and refs[j] != observations[j][0][0]:
                        projected = observations.copy()
                        projected[j] = [(refs[j], 0)]
                for i, win, sure, ref in _vote(present, projected):
                    states[i] = self.trackers[i].decide(observations[i], win, sure, ref, dt)
        pose = tuple(t.value for t in self.trackers)
        quality = []
        for axis, (group, weights) in enumerate(zip(O6_GROUPS, O6_WEIGHTS, strict=True)):
            good = [
                (pose[i], w) for i, w in zip(group, weights, strict=True) if states[i] not in BAD
            ]
            if good:
                out = sum(q * w for q, w in good) / sum(w for _, w in good)
                # Changing the set of trustworthy channels must respect the
                # same motion range as individual tracker updates.
                prior = self.last_axes[axis]
                bound = 12.0 * dt if self.n > 1 and not gap else 1.0
                self.last_axes[axis] = clamp(out, prior - bound, prior + bound)
                quality.append("ok" if len(good) == len(group) else "partial")
            else:
                quality.append("hold")
        return Estimate(
            stamp, tuple(raw), pose, tuple(states), tuple(self.last_axes), tuple(quality), gap
        )
