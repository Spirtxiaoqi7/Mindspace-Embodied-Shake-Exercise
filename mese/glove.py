"""Configuration and sampling of a simulated 16-sensor glove."""

from .controls.fields import flag, integer, number
from .hand.decoder import Decoder
from .hand.physics import CONTROL_HZ
from .hand.signals import PERIODS, SignalSource


class Glove:
    def __init__(self):
        self.sim = SignalSource()
        self.reset()

    def reset(self):
        self.sim.elapsed = 0.0
        self.sim.recent_middle.clear()
        self.decoder = Decoder(self.sim.profile)
        self.estimate = None
        self.tick = 0
        self.cycle = 1

    def advance(self):
        s, t = self.sim, self.tick
        wrapped = s.advance(1 / CONTROL_HZ if t else 0)
        if wrapped:
            self.cycle += 1
        if not t or t * s.hz // CONTROL_HZ != (t - 1) * s.hz // CONTROL_HZ:
            self.estimate = self.decoder.step(t / CONTROL_HZ, s.sample())
        self.tick += 1
        return wrapped

    def mode(self, mode, port=9):
        if mode not in PERIODS:
            raise ValueError("未知实验")
        s = self.sim
        s.focus = integer(port)
        s.mode = mode
        if mode != "manual":
            s.overrides.clear()
            s.lateral = [0.5] * 4

    def manual(self, data):
        s = self.sim
        v = number(data["value"])
        key = data["key"]
        if key == "all":
            s.dials = [v, min(1.0, v * 2.7), v, v, v, v]
        elif key == "lateral":
            s.lateral[integer(data["index"], 0, 3)] = v
        elif key == "lift":
            s.lift = v
        else:
            s.dials[integer(key, 0, 5)] = v
        s.mode = "manual"

    def settings(self, d):
        s = self.sim
        hz = integer(d.get("hz", s.hz), 10, 200)
        if hz not in (10, 25, 55, 100, 200):
            raise ValueError("不支持此采样率")
        skew = integer(d.get("skewMs", s.skew_ms), -180, 180)
        noise = number(d.get("noise", s.noise), 0, 18)
        speed = number(d.get("speed", s.speed), 0.25, 2)
        loop = flag(d.get("loop", s.loop))
        if hz != s.hz:
            s.recent_middle.clear()
        s.hz, s.skew_ms, s.noise, s.speed, s.loop = hz, skew, noise, speed, loop

    def override(self, port, value):
        port = integer(port)
        if value is None:
            self.sim.overrides.pop(port, None)
        else:
            self.sim.overrides[port] = integer(value, 0, 4095)

    def curve(self, d):
        self.sim.set_curve(
            integer(d["port"]),
            integer(d["start"], 0, 4095),
            integer(d["span"], -4095, 4095),
            None if d["peak"] is None else number(d["peak"]),
            number(d["fall"]),
        )

    def swap(self, a, b):
        a, b = integer(a), integer(b)
        s = self.sim
        s.profile = s.profile.remap(
            [b if z.port == a else a if z.port == b else z.port for z in s.profile.sensors]
        )
        s.overrides.clear()
