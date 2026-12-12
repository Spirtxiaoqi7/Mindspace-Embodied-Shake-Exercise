"""Opt-in, timestamped external observations. No device discovery or traffic here."""

import time
from collections import deque

from .fields import fields, flag, identifier, integer, label, number, vector


def gps(v):
    fields(v, ("lat", "lon"), ("altM", "accuracyM"))
    number(v["lat"], -90, 90)
    number(v["lon"], -180, 180)
    number(v.get("altM", 0), -12000, 100000)
    number(v.get("accuracyM", 0), 0, 100000)


def imu(v):
    fields(v, ("quaternion",), ("gyroRad", "accelMps2"))
    quat = vector(v["quaternion"], 4, -1, 1)
    if abs(sum(x**2 for x in quat) - 1) > 0.02:
        raise ValueError("四元数需归一化，顺序 w x y z")
    for k in ("gyroRad", "accelMps2"):
        if k in v:
            vector(v[k], 3, -10000, 10000)


def radar(v):
    fields(v, ("points",))
    if not isinstance(v["points"], list) or len(v["points"]) > 256:
        raise ValueError("雷达帧最多 256 点，每点给出 x, y, z, v")
    for p in v["points"]:
        vector(p, 4, -10000, 10000)


def vision(v):
    fields(v, ("frameId", "width", "height"), ("caption", "objects"))
    identifier(v["frameId"])
    for k in ("width", "height"):
        integer(v[k], 1, 32768)
    if "caption" in v:
        label(v["caption"], 300)
    objects = v.get("objects", [])
    if not isinstance(objects, list) or len(objects) > 128:
        raise ValueError("视觉帧最多 128 个检测框")
    for obj in objects:
        fields(obj, ("class", "xyxy", "score"))
        label(obj["class"], 48)
        number(obj["score"])
        x1, y1, x2, y2 = vector(obj["xyxy"], 4)
        if x1 >= x2 or y1 >= y2:
            raise ValueError("检测框须给出归一化的左上、右下坐标")


TYPES = {"imu": imu, "gps": gps, "radar": radar, "vision": vision}


class Sensors:
    def __init__(self):
        self.allowed = set()
        self.latest = {}
        self.count = 0
        self.queue = deque()
        self.last = {}

    def configure(self, kind, enabled):
        if identifier(kind) not in TYPES:
            raise ValueError("未知传感器")
        if flag(enabled):
            self.allowed.add(kind)
        else:
            self.allowed.discard(kind)
            self.latest.pop(kind, None)
            self.last = {k: v for k, v in self.last.items() if k[0] != kind}
            self.queue = deque(v for v in self.queue if v["kind"] != kind)

    def push(self, msg):
        fields(msg, ["kind", "device", "tUs", "value"], ["frame"])
        kind = identifier(msg["kind"])
        if kind not in self.allowed:
            raise ValueError("请先在模型控制页启用该输入")
        key = (kind, identifier(msg["device"]))
        timestamp = integer(msg["tUs"], 0, 2**53 - 1)
        if timestamp <= self.last.get(key, -1):
            raise ValueError("同一设备的微秒时间戳必须递增")
        if len(self.queue) >= 256:
            raise ValueError("输入积压，请降低发送频率或恢复仿真")
        if len(self.last) >= 256 and key not in self.last:
            raise ValueError("已达设备数上限")
        identifier(msg.get("frame", "sensor"))
        TYPES[kind](msg["value"])
        self.count += 1
        self.last[key] = timestamp
        sample = {**msg, "id": self.count, "arrivalUs": time.perf_counter_ns() // 1000}
        self.latest[kind] = sample
        self.queue.append(sample)
        return self.count

    def drain(self):
        items = list(self.queue)
        self.queue.clear()
        return items

    def snapshot(self):
        now = time.perf_counter_ns() // 1000
        return {
            k: {
                "enabled": k in self.allowed,
                "sample": self.latest.get(k),
                "ageMs": (now - self.latest[k]["arrivalUs"]) // 1000 if k in self.latest else None,
            }
            for k in TYPES
        }

    def fresh(self):
        return {
            k: v["sample"] for k, v in self.snapshot().items() if v["sample"] and v["ageMs"] <= 1000
        }
