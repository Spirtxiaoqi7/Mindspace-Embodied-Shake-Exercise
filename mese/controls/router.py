"""An arbiter for direct simulation control, synchronized under Runtime.lock."""

from collections import deque
from dataclasses import dataclass
from time import monotonic

from .adapters import ADAPTERS, CHANNELS
from .fields import fields, identifier, integer


class Conflict(ValueError):
    """Client must read current state before retrying."""


@dataclass(frozen=True)
class Lease:
    owner: str
    until: float
    value: object
    event: int


class Router:
    def __init__(self, joints, hz=200, clock=monotonic):
        self.joints = {j["name"]: j for j in joints}
        self.hz, self.clock = hz, clock
        self.leases = {}
        self.log = deque(maxlen=128)
        self.pending = []
        self.pending_events = []
        self.last = {}
        self.event_id = 0
        self.score = None

    def event(self, kind, seq, **data):
        self.event_id += 1
        item = {"id": self.event_id, "kind": kind, "seq": seq, **data}
        self.log.append(item)
        self.pending_events.append(item)
        return item

    def take_events(self):
        items, self.pending_events = self.pending_events, []
        return items

    def release(self, seq, domains=CHANNELS, reason="manual", owner=None):
        released = []
        for k in domains:
            lease = self.leases.get(k)
            if lease and (owner is None or owner == lease.owner):
                del self.leases[k]
                released.append(k)
        if released:
            self.event("release", seq, domains=released, reason=reason)
        return released

    def reset(self, seq):
        self.release(seq, reason="reset")
        self.cancel_predictions(seq)
        self.last.clear()

    def cancel_predictions(self, seq):
        for _, event, _ in self.pending:
            self.event("prediction_cancelled", seq, actionId=event)
        self.pending.clear()
        self.score = None

    def expire(self, seq):
        now = self.clock()
        self.release(seq, [k for k, v in self.leases.items() if v.until <= now], "expired")

    def submit(self, packet, ref, observed_age):
        fields(packet, ["adapter", "client", "observation", "payload"], ["ttlMs"])
        name = identifier(packet["adapter"])
        if name not in ADAPTERS:
            raise ValueError("未知适配器")
        owner = name + "/" + identifier(packet["client"])
        duration = integer(packet.get("ttlMs", 1200), 50, 10000)
        obs = fields(packet["observation"], ["run", "epoch", "seq"])
        seq, n = ref["seq"], integer(obs["seq"], 0, 2**53 - 1)
        if (
            obs["run"] != ref["run"]
            or type(obs["epoch"]) is not int
            or obs["epoch"] != ref["epoch"]
            or n > seq
            or n <= self.last.get(owner, -1)
            or observed_age is None
            or observed_age > 2.0
        ):
            raise Conflict("观测已过期、已使用或场景已改变，请读取新观测")
        commands, meta = ADAPTERS[name](packet["payload"], self.joints)
        self.expire(seq)
        for k in commands:
            if k in self.leases and self.leases[k].owner != owner:
                raise Conflict(f"{k} 由 {self.leases[k].owner} 控制，请先释放")
        event = self.event(
            "action",
            seq,
            owner=owner,
            action=commands,
            ttlMs=duration,
            observation=obs,
            payload=packet["payload"],
            **meta,
        )
        until = self.clock() + duration / 1000
        for k, value in commands.items():
            self.leases[k] = Lease(owner, until, value, event["id"])
        self.last[owner] = n
        if len(self.last) > 1024:
            self.last.pop(next(iter(self.last)))
        if "prediction" in meta:
            p = meta["prediction"]
            self.pending.append((seq + round(self.hz * p["afterMs"] / 1000), event["id"], p))
        return event

    def evaluate(self, seq, height_mm):
        alive = []
        for due, event, p in self.pending:
            if seq < due:
                alive.append((due, event, p))
            else:
                self.score = self.event(
                    "prediction",
                    seq,
                    actionId=event,
                    actualMm=height_mm,
                    predictedMm=p["heightMm"],
                    errorMm=round(abs(height_mm - p["heightMm"]), 3),
                )
        self.pending = alive

    def resolve(self, channel, fallback):
        return self.leases[channel].value if channel in self.leases else fallback

    def snapshot(self):
        now = self.clock()
        return {
            k: {
                "owner": v.owner,
                "event": v.event,
                "remainingMs": max(0, round((v.until - now) * 1000)),
            }
            for k, v in self.leases.items()
        }
