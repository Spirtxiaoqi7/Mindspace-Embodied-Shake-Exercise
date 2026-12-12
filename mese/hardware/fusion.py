"""Late fusion of independent hand decoders and per-output provenance."""

from __future__ import annotations

from dataclasses import replace

from ..hand.calibration import Profile, clamp
from ..hand.decoder import BAD, O6_GROUPS, Decoder, Estimate
from .qualification import PORTS


class Transition:
    """Bound a source handoff only. Never filter raw ADC or repeat samples."""

    def __init__(self, size):
        self.sources = ("sim",) * size
        self.values = ()
        self.pending = set()

    def move(self, values, sources, dt):
        if self.values:
            for i, (new, old) in enumerate(zip(sources, self.sources, strict=True)):
                if new != old:
                    self.pending.add(i)
            for i in tuple(self.pending):
                delta = values[i] - self.values[i]
                limit = min(0.15, max(0.0, dt) * 8)
                if abs(delta) <= limit:
                    self.pending.remove(i)
                else:
                    values[i] = self.values[i] + clamp(delta, -limit, limit)
        self.sources = tuple(sources)
        self.values = tuple(values)
        return self.values


class Fusion:
    def __init__(self):
        self._role_motion = Transition(16)
        self._axis_motion = Transition(6)
        self._previous = None
        self.reset()

    def reset(self):
        self._decoder = None
        self._changed = True
        self.measured = None
        self.admitted = frozenset()
        self.active = frozenset()
        self.sources = ("sim",) * 16
        self.axis_sources = ("sim",) * 6

    def observe(self, frame, profile, admitted):
        # Remove unavailable wires *before* branch inference. A simulated
        # neighbour cannot vote for a physical sensor at a magnetic extremum.
        if self.admitted != admitted:
            self.reset()
            self.admitted = frozenset(admitted)
        if not self.admitted:
            return
        if self._decoder is None:
            rows = tuple(
                s if s.port in self.admitted else replace(s, enabled=False) for s in profile.sensors
            )
            self._decoder = Decoder(Profile(rows, profile.label))
        m = self._decoder.step(frame.t, frame.adc)
        self.measured = m
        self.active = frozenset(
            s.port
            for i, s in enumerate(profile.sensors)
            if s.port in self.admitted and m.states[i] not in BAD
        )

    def combine(self, sim: Estimate, mapping, source, now):
        dt = now - self._previous if self._previous is not None else 0
        self._previous = now
        m = self.measured
        self.sources = tuple(source if p in self.active else "sim" for p in PORTS)
        by_role = tuple(self.sources[p - 1] for p in mapping)
        by_axis = tuple(
            source if any(mapping[i] in self.active for i in group) else "sim"
            for group in O6_GROUPS
        )
        # A two-sensor axis becoming a one-sensor axis is a handoff, even
        # though both observations arrive over the same serial link.
        if self._changed:
            self._role_motion.pending.update(i for i, s in enumerate(by_role) if s != "sim")
            self._axis_motion.pending.update(i for i, s in enumerate(by_axis) if s != "sim")
            self._changed = False
        self.axis_sources = by_axis
        raw, roles, states = list(sim.raw), list(sim.roles), list(sim.states)
        axes, quality = list(sim.axes), list(sim.quality)
        if m is not None:
            for i, p in enumerate(mapping):
                if p in self.active:
                    raw[p - 1] = m.raw[p - 1]
                    roles[i], states[i] = m.roles[i], m.states[i]
            for i, selected in enumerate(by_axis):
                if selected != "sim":
                    axes[i], quality[i] = m.axes[i], m.quality[i]
        pose = self._role_motion.move(roles, by_role, dt)
        targets = self._axis_motion.move(axes, by_axis, dt)
        gap = sim.gap or (m is not None and m.gap)
        return Estimate(sim.stamp, tuple(raw), pose, tuple(states), targets, tuple(quality), gap)

    def provenance(self, mapping):
        return {
            "active": sorted(self.active),
            "sources": list(self.sources),
            "axisSources": list(self.axis_sources),
            "transitionAxes": sorted(self._axis_motion.pending),
            "transitionPorts": sorted(mapping[i] for i in self._role_motion.pending),
        }
