"""Calibrated forward curves at equally spaced *pose fractions*.

A role owns a physical 1-based port. There is deliberately no static pairing
by ADC index or assumption that an increasing voltage means flexion.
"""

import itertools
import math
from dataclasses import dataclass

import numpy as np

from .health import bouncing

DIGITS = ("小指", "无名指", "中指", "食指", "拇指")
ROLE_NAMES = tuple(d + role for d in DIGITS[:4] for role in ("横摆", "近端", "指托")) + (
    "拇指横摆",
    "拇指屈伸",
    "拇指第一指托",
    "拇指第二指托",
)
# Single slots for splay, linked measurements for flexion. Positions are zero based.
GROUPS = ((0,), (1, 2), (3,), (4, 5), (6,), (7, 8), (9,), (10, 11), (12,), (13, 14, 15))
SPREAD = (0, 3, 6, 9)
N = 41


def clamp(a, lo=0.0, hi=1.0):
    return min(hi, max(lo, a))


@dataclass(frozen=True)
class Sensor:
    port: int
    values: tuple[float, ...]
    sigma: float
    peak: int | None = None
    enabled: bool = True

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 16:
            raise ValueError("端口须为 1 到 16 的整数")
        if type(self.enabled) is not bool or not 3 <= len(self.values) <= 257:
            raise ValueError("每路须包含 3–257 个曲线点")
        if any(type(x) not in (int, float) or not 0 <= x <= 4095 for x in self.values):
            raise ValueError("曲线 ADC 超出 0–4095")
        if type(self.sigma) not in (int, float) or not 0.1 <= self.sigma <= 512:
            raise ValueError("噪声标定不合法")
        k = self.peak
        if k is not None and (type(k) is not int or not 0 < k < len(self.values) - 1):
            raise ValueError("峰位在曲线范围外")
        if not self.enabled:
            return
        parts = (self.values,) if k is None else (self.values[: k + 1], self.values[k:])
        for part in parts:
            direction = 1 if part[-1] > part[0] else -1
            if abs(part[-1] - part[0]) < max(6, 3 * self.sigma) or any(
                direction * (b - a) < -1e-6 for a, b in itertools.pairwise(part)
            ):
                raise ValueError(f"P{self.port:02d} 分段须单调且有足够量程")
        if (
            k is not None
            and (self.values[k] - self.values[0]) * (self.values[k] - self.values[-1]) <= 0
        ):
            raise ValueError("峰位必须对应极大或极小值")

    def read(self, q):
        u = clamp(q) * (len(self.values) - 1)
        j = min(len(self.values) - 2, int(u))
        return self.values[j] + (u - j) * (self.values[j + 1] - self.values[j])

    def as_dict(self):
        return {
            "port": self.port,
            "values": list(self.values),
            "sigma": self.sigma,
            "peak": self.peak,
            "enabled": self.enabled,
        }


@dataclass(frozen=True)
class Profile:
    sensors: tuple[Sensor, ...]
    label: str = "自定义"

    def __post_init__(self):
        if len(self.sensors) != 16 or sorted(c.port for c in self.sensors) != list(range(1, 17)):
            raise ValueError("16 路必须各分配一次，不能缺号或重复")
        if not isinstance(self.label, str) or not 0 < len(self.label) <= 60:
            raise ValueError("标定名称须为 1–60 个字")

    def as_dict(self):
        return {
            "version": 1,
            "name": self.label,
            "sensors": [
                dict(role=ROLE_NAMES[i], **s.as_dict()) for i, s in enumerate(self.sensors)
            ],
        }

    @classmethod
    def load(cls, data):
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("sensors"), list)
        ):
            raise ValueError("请选择 16 路标定 JSON 文件")
        rows = data["sensors"]
        if len(rows) != 16 or any(
            not isinstance(s, dict) or s.get("role") != ROLE_NAMES[i] for i, s in enumerate(rows)
        ):
            raise ValueError("标定文件通道角色或顺序不正确")
        try:
            sensors = tuple(
                Sensor(s["port"], tuple(s["values"]), s["sigma"], s["peak"], s["enabled"])
                for s in rows
            )
            return cls(sensors, data["name"])
        except (KeyError, TypeError) as e:
            raise ValueError("缺少完整的通道标定参数") from e

    def remap(self, ports):
        from dataclasses import replace

        if len(ports) != 16:
            raise ValueError("请选择 16 个端口")
        return Profile(
            tuple(replace(s, port=p) for s, p in zip(self.sensors, ports, strict=True)), self.label
        )


def factory_sensor(port, start, span, peak=None, fall=0.8, sigma=2.0):
    """Test fixture, values in ADC counts. Positive/negative span are symmetric."""
    k = None if peak is None else round((N - 1) * peak)

    def value(j):
        if k is None:
            q = j / (N - 1)
            return start + span * (q - 0.032 * math.sin(2 * math.pi * q))
        if j <= k:
            return start + span * math.sin(0.5 * math.pi * j / k)
        return start + span * (1 - fall * (1 - math.cos(0.5 * math.pi * (j - k) / (N - 1 - k))))

    return Sensor(port, tuple(round(value(j), 4) for j in range(N)), sigma, k)


def simulation_profile():
    # The canonical wiring matches teleop.PORTS. The demonstration contains
    # a low-going peak, a high-going peak, and strictly monotone channels.
    rows = (
        (1320, 310),
        (1390, 455),
        (1560, -365),
        (1510, -310),
        (1630, -410),
        (1540, -390, 0.675, 0.57),
        (1270, 340),
        (1120, 520),
        (1000, 300, 0.5, 0.80),
        (1325, 345),
        (1530, -495),
        (1125, 415),
        (1160, 500),
        (1600, -435),
        (1210, 370, 0.6, 0.7),
        (1345, 500),
    )
    return Profile(
        tuple(factory_sensor(i + 1, *row) for i, row in enumerate(rows)), "标准右手 · 模拟标定"
    )


def _isotonic(values, direction):
    """Pool adjacent violators, for a noisy, monotone part of one sweep."""
    blocks = []
    for v in values:
        blocks.append([float(v) * direction, 1])
        while len(blocks) > 1 and blocks[-1][0] < blocks[-2][0]:
            b, n = blocks.pop()
            a, m = blocks.pop()
            blocks.append([(a * m + b * n) / (m + n), m + n])
    return [round(a * direction, 4) for a, n in blocks for _ in range(n)]


def fit_sensor(port, values, sigma):
    """Compare a monotone curve with a genuine single reversal, rejecting noise."""
    vals = [float(v) for v in values]
    sigma = float(clamp(sigma, 0.5, 512))
    span = max(vals) - min(vals)

    def disabled():
        return Sensor(port, tuple(vals), sigma, None, False)

    if span < max(30, sigma * 10) or min(vals) < 3 or max(vals) > 4092:
        return disabled()
    hi = max(vals) - max(vals[0], vals[-1])
    lo = min(vals[0], vals[-1]) - min(vals)
    if max(hi, lo) >= max(6 * sigma, span * 0.085, 15):
        sign = 1 if hi >= lo else -1
        extreme = max(vals) if sign > 0 else min(vals)
        k = vals.index(extreme)
        if k < 2 or k > len(vals) - 3:
            return disabled()
        fit = _isotonic(vals[: k + 1], sign)[:-1] + _isotonic(vals[k:], -sign)
    else:
        k = None
        fit = _isotonic(vals, 1 if vals[-1] > vals[0] else -1)
    if max(abs(x - y) for x, y in zip(fit, vals, strict=True)) > max(6 * sigma, span * 0.11):
        return disabled()  # multiple reversals or mis-performed sweep
    return Sensor(port, tuple(fit), sigma, k)


def fit_sweep(frames, base, spread=False):
    """Learn a paced, one-way closing sweep including stationary endpoints.
    Slots without useful excursion are disabled, never assigned simulated data.
    Optional second sweep is for lateral spread only.
    """
    if len(frames) < 30:
        raise ValueError("录到的有效帧太少，请完整采集一次")
    a = np.asarray(frames, dtype=float)
    if a.ndim != 2 or a.shape[1] != 16 or not np.isfinite(a).all() or a.min() < 0 or a.max() > 4095:
        raise ValueError("标定需要 16 路原始 ADC")
    target = [i for i in range(16) if (i in SPREAD) == spread]
    channels = [base.sensors[i].port - 1 for i in target]
    rejected = bouncing(a)
    indices = [i for i in channels if not rejected[i] and a[:, i].max() > 24]
    if not indices:
        raise ValueError("各路接近零或反复跳零，保留上一次标定")
    window = max(3, round(len(a) * 0.09))
    end = np.vstack(
        [a[:window] - np.median(a[:window], axis=0), a[-window:] - np.median(a[-window:], axis=0)]
    )
    sigmas = np.maximum(1.0, np.median(abs(end), axis=0) * 1.4826)
    # Median windows suppress impulsive noise before extracting turning points.
    half = max(1, len(a) // 110)
    samples = np.array(
        [
            np.median(a[max(0, j - half) : j + half + 1], axis=0)
            for j in np.linspace(0, len(a) - 1, 111).round().astype(int)
        ]
    )

    def movement(reference):
        scale = np.maximum(6 * sigmas[indices], 10)
        return np.flatnonzero(
            np.max(np.abs(samples[:, indices] - reference[indices]) / scale, axis=1) > 1
        )

    head = movement(np.median(a[:window], axis=0))
    tail = movement(np.median(a[-window:], axis=0))
    if not len(head) or not len(tail) or tail[-1] - head[0] < 15:
        raise ValueError("缺少连续的单向变化，首尾各停一下再录")
    centers = np.linspace(max(0, head[0] - 2), min(110, tail[-1] + 2), N)
    sensors = list(base.sensors)
    for i, channel in zip(target, channels, strict=True):
        if channel not in indices:
            sensors[i] = Sensor(channel + 1, (0.0, 0.0, 0.0), 2.0, None, False)
            continue
        vals = np.interp(centers, np.arange(len(samples)), samples[:, channel])
        vals[0] = np.median(a[:window, channel])
        vals[-1] = np.median(a[-window:, channel])
        sensor = fit_sensor(channel + 1, vals, sigmas[channel])
        # A lateral axis can reach its stop well before a fist is closed.
        # Do not silently use elapsed curl time as its independent travel.
        if sensor.enabled and sensor.peak is None and (i in SPREAD or i == 12):
            sensor = Sensor(
                sensor.port,
                tuple(np.linspace(float(vals[0]), float(vals[-1]), N).tolist()),
                sensor.sigma,
            )
        sensors[i] = sensor
    if not any(sensors[i].enabled for i in target):
        raise ValueError("本次没有得到可用曲线，保留上一次标定")
    if not spread and base.label == "未标定":
        for i in SPREAD:
            s = sensors[i]
            sensors[i] = Sensor(s.port, s.values, s.sigma, None, False)
    return Profile(tuple(sensors), "右手 · 实测标定")


def empty_profile():
    return Profile(
        tuple(Sensor(i + 1, (0.0, 0.0, 0.0), 2.0, None, False) for i in range(16)), "未标定"
    )
