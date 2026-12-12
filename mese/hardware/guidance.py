"""One bounded calibration attempt. Only real device frames advance this clock.

The operator declares the poses. "Stable" means electrical stability, not proof
of a mechanical end stop. No pose is inferred from simulated neighbours.
"""

from __future__ import annotations

from collections import deque
from statistics import median

import numpy as np

from ..hand.calibration import GROUPS, SPREAD, N, Profile, Sensor, fit_sensor
from ..hand.decoder import Inverse

START_S = 0.32
WINDOW_S = 0.22
FINISH_S = 0.80
AUTO_S = 12.0
MANUAL_S = 60.0
MIN_RANGE = 30
MIN_POINTS = 6


def dwell(values):
    """Reject motion at a capture point. Ignore one outlying ADC conversion."""
    middle = median(values)
    noise = max(1.0, 1.4826 * median([abs(x - middle) for x in values]))
    ordered = sorted(values)
    edge = 1 if len(ordered) >= 9 else 0
    return float(middle), round(noise, 2), ordered[-1 - edge] - ordered[edge]


class Guided:
    def __init__(self, profile, available, spread, method, attempt, now, subset=None):
        if type(spread) is not bool or method not in ("auto", "manual"):
            raise ValueError("请选择屈伸或横摆，以及自动或手动取点")
        self.profile, self.spread, self.method = profile, spread, method
        keep = {
            s.port
            for i, s in enumerate(profile.sensors)
            if s.port in available and (i in SPREAD) == spread
        }
        if subset is not None:
            if (
                not isinstance(subset, list)
                or any(type(p) is not int or p not in keep for p in subset)
                or len(set(subset)) != len(subset)
            ):
                raise ValueError("端口必须属于已选择的同组有效信号")
            keep = set(subset)
        if not keep:
            raise ValueError("请先选择有信号的" + ("横摆" if spread else "屈伸") + "通道")
        self.ports = tuple(sorted(keep))
        self.attempt = attempt
        self.auto = method == "auto"
        self.wall_start = now
        self.limit = AUTO_S if self.auto else MANUAL_S
        self.stage = "start"
        self.window = deque()
        self.samples = []
        self.first_t = None
        self.age = self.hold = 0.0
        self.n = 0
        self.started = self.half = self.final = None
        self.motion_at = None
        self.still = None
        self.anchor = None
        self.since = {}
        self.lost = set()
        self.current = {}
        self.stats = {}
        self.spans = dict.fromkeys(self.ports, 0)
        self.thresholds = dict.fromkeys(self.ports, MIN_RANGE)
        self.lo = {}
        self.hi = {}
        self.reasons = {}
        self.fits = {}
        self.ready = False
        self.finishable = False
        self.message = ""
        self.note = ""
        self.last_t = None
        self._prev_check = -1.0
        self._set_text()

    def _set_text(self):
        a, b = ("一侧", "另一侧") if self.spread else ("张开", "握紧")
        if self.stage == "start":
            self.message = f"保持{a}，正在锁定起点" if self.auto else f"保持{a}，稳定后点「记{a}」"
        elif self.stage == "move":
            self.message = f"移到{b}，然后保持" if self.spread else "从张开连续握到握紧，然后保持"
        elif self.stage == "hold":
            self.message = "保持现在的姿势，正在确认终点"
        elif self.stage == "partial":
            self.message = f"仅 {len(self.fits)}/{len(self.ports)} 路通过，尚未保存"
        elif self.stage == "failed":
            self.message = "未通过，已保留原曲线"
        elif self.stage == "saved":
            self.message = "已保存 " + "、".join(f"P{p:02}" for p in sorted(self.fits))
        elif self.stage == "cancelled":
            self.message = "已取消，保留原曲线"

    @property
    def collecting(self):
        return self.stage in ("start", "move", "hold")

    def summary(self):
        return {"ports": list(self.ports), "spread": self.spread, "n": self.n}

    def snapshot(self):
        rows = []
        for p in self.ports:
            s = self.fits.get(p)
            base = self.started[1][p] if self.started else None
            value = self.current.get(p)
            end = self.final[1][p] if self.final else None
            w = self.stats.get(p)
            rows.append(
                dict(
                    port=p,
                    adc=value,
                    start=base,
                    mid=self.half[1][p] if self.half else None,
                    end=end,
                    span=round(self.spans[p]),
                    needed=self.thresholds[p],
                    stable=bool(w and self._stable(p) and p not in self.lost),
                    jitter=round(w[2]) if w else None,
                    limit=self._limit(p),
                    low=self.lo.get(p),
                    high=self.hi.get(p),
                    passed=p in self.fits,
                    folded=bool(s and s.peak is not None),
                    reason=self.reasons.get(p, "信号中断" if p in self.lost else ""),
                )
            )
        return dict(
            id=self.attempt,
            method=self.method,
            spread=self.spread,
            ports=list(self.ports),
            stage=self.stage,
            n=self.n,
            elapsed=round(self.age, 2),
            timeout=self.limit,
            ready=self.ready,
            finishable=self.finishable,
            holdMs=round(self.hold * 1000),
            goalMs=round(
                (
                    START_S
                    if self.stage == "start" and self.auto
                    else FINISH_S
                    if self.auto
                    else WINDOW_S
                )
                * 1000
            ),
            message=self.message,
            note=self.note,
            rows=rows,
            passed=sorted(self.fits),
            saved=sorted(self.fits) if self.stage == "saved" else [],
            hasMid=self.half is not None,
        )

    def _limit(self, p):
        return max(10, min(18, round(0.035 * self.spans[p])))

    def _stable(self, p):
        return self.stats[p][2] <= self._limit(p)

    def _point(self):
        if not self.ready:
            raise ValueError("请等取点按钮变亮，当前读数还没稳定")
        return (
            self.last_t,
            {p: x[0] for p, x in self.stats.items()},
            {p: x[1] for p, x in self.stats.items()},
        )

    def _start(self):
        self.started = self._point()
        self.lo = self.started[1].copy()
        self.hi = self.started[1].copy()
        self.thresholds = {p: max(MIN_RANGE, round(10 * n)) for p, n in self.started[2].items()}
        self.samples = [(self.last_t, self.started[1])]
        self.stage = "move"
        self.still = self.anchor = None
        self.hold = 0.0
        self._set_text()

    def mark(self, which):
        if not self.collecting or self.auto:
            raise ValueError("请先选择手动取点")
        if which == "start" and not self.started:
            self._start()
        elif which == "middle" and self.started:
            point = self._point()
            if not any(
                abs(point[1][p] - self.started[1][p]) >= 10
                for p in self.ports
                if p not in self.lost
            ):
                raise ValueError("起点和中点过近，请移动后再记中点")
            self.half = point
            self.note = "已记中点，可在终点前重新取中点"
        elif which == "end" and self.started:
            self.finish()
        else:
            raise ValueError("请按起点、中点（可选）、终点的顺序取点")

    def _window_stats(self, t, row, eligible):
        for p in self.ports:
            if p not in eligible:
                if t - self.since.setdefault(p, t) >= 0.16:
                    self.lost.add(p)
            else:
                self.since.pop(p, None)
        self.window.append((t, row))
        while len(self.window) > 2 and self.window[1][0] < t - WINDOW_S:
            self.window.popleft()
        if t - self._prev_check < 0.024:
            return False
        self._prev_check = t
        self.stats = {p: dwell([v[p] for _, v in self.window]) for p in self.ports}
        valid = set(self.ports) - self.lost
        stable = bool(valid) and all(p in eligible and self._stable(p) for p in valid)
        if not stable:
            self.still = self.anchor = None
            self.hold = 0.0
        elif self.anchor is None or any(
            abs(self.stats[p][0] - self.anchor[p]) > max(5, self._limit(p) * 0.55) for p in valid
        ):
            self.anchor = {p: s[0] for p, s in self.stats.items()}
            self.still = self.window[0][0]
        self.hold = max(0, t - self.still) if self.still is not None else 0.0
        self.ready = stable and len(self.window) >= MIN_POINTS and self.hold >= WINDOW_S - 0.00001
        return True

    def push(self, frame, eligible):
        if not self.collecting:
            return
        if not any(p in eligible for p in self.ports):
            self.fail("所选通道全部中断，请等信号恢复后重试")
            return
        t = frame.t
        if self.first_t is None:
            self.first_t = t
        self.age = t - self.first_t
        self.last_t = t
        self.current = {p: frame.adc[p - 1] for p in self.ports}
        if any(
            abs(self.current[p] - self.stats[p][0]) > self._limit(p)
            for p in self.stats
            if p not in self.lost
        ):
            self.ready = self.finishable = False
        self.n += 1
        if self.started:
            self.samples.append((t, self.current))
        if not self._window_stats(t, self.current, eligible):
            return
        valid = set(self.ports) - self.lost
        if not valid:
            self.fail("信号中断，请检查端口状态")
            return
        if self.stage == "start":
            if self.auto and self.ready and self.hold >= START_S:
                self._start()
        else:
            for p in valid:
                # The rolling median rejects a spike while retaining a real
                # overshoot. Curve fitting below uses the full, denser trace.
                x = self.stats[p][0]
                self.lo[p] = min(self.lo[p], x)
                self.hi[p] = max(self.hi[p], x)
                self.spans[p] = self.hi[p] - self.lo[p]
            if self.motion_at is None and any(
                self.spans[p] >= max(10, 0.33 * self.thresholds[p]) for p in valid
            ):
                self.motion_at = t
            moved = self.motion_at is not None
            far = any(self.spans[p] >= self.thresholds[p] for p in valid)
            self.finishable = self.ready and moved and far and len(self.samples) >= MIN_POINTS
            self.stage = "hold" if self.finishable else "move"
            self._set_text()
            if (
                self.auto
                and self.finishable
                and self.hold >= FINISH_S
                and t - self.motion_at >= 1.15
            ):
                self.finish()
                return
        if self.age >= self.limit or self.n >= 12000:
            self.timeout()

    def timeout(self):
        if not self.collecting:
            return
        # A deadline is a failure, never an implicit press of Confirm end.
        # Only push can automatically accept the complete dwell interval.
        for p in self.ports:
            if p in self.lost:
                self.reasons[p] = "信号中断"
            elif not self.started:
                self.reasons[p] = "未锁定稳定起点"
            elif self.spans[p] < self.thresholds[p]:
                self.reasons[p] = "变化量不足"
            elif self.auto and self.hold < FINISH_S:
                self.reasons[p] = "终点未稳定满 0.8 秒"
            else:
                self.reasons[p] = "未确认稳定终点"
        self.fail("已到时并停止。可手动取点或重试，不会自动重录。")

    def fail(self, message):
        self.stage = "failed"
        self.note = message
        self._set_text()

    def _fit(self, p):
        start, stop = self.started[1][p], self.final[1][p]
        sigma = max(self.started[2][p], self.final[2][p])
        needed = self.thresholds[p] = max(MIN_RANGE, round(10 * sigma))
        if p in self.lost or p in self.since:
            raise ValueError("采集中信号中断")
        if self.spans[p] < needed:
            raise ValueError(f"变化不足 {needed} ADC")
        # Manual control points specify poses, independent of how long the
        # operator waits between clicks. A real peak must still be represented.
        times = np.array([t for t, _ in self.samples])
        raw = np.array([x[p] for _, x in self.samples], dtype=float)
        width = min(7, max(3, 2 * (len(raw) // 140) + 1))
        clean = np.median(
            np.lib.stride_tricks.sliding_window_view(np.pad(raw, width // 2, mode="edge"), width),
            axis=1,
        )
        if not self.auto:
            values = [start, stop]
            if self.half:
                values.insert(1, self.half[1][p])
            peak = max(clean.max() - max(values), min(values) - clean.min())
            if peak > max(16, self.spans[p] * 0.12, 6 * sigma):
                raise ValueError("经过磁极，请在折返点加记中点")
            vals = np.interp(np.linspace(0, 1, N), np.linspace(0, 1, len(values)), values)
        else:
            margin = max(4 * sigma, 5)
            first = np.flatnonzero(abs(clean - start) > margin)
            last = np.flatnonzero(abs(clean - stop) > margin)
            if not first.size or not last.size or last[-1] - first[0] < 3:
                raise ValueError("动作中间的有效样本太少")
            left = times[max(0, first[0] - 2)]
            right = times[min(len(times) - 1, last[-1] + 2)]
            if right - left < 0.16:
                raise ValueError("移动太快，缺少中间数据")
            vals = np.interp(np.linspace(left, right, N), times, clean)
        vals[0], vals[-1] = start, stop
        sensor = fit_sensor(p, vals, sigma)
        if not sensor.enabled:
            raise ValueError("多次折返或噪声过大")
        if self.spread:
            if sensor.peak is not None:
                raise ValueError("横摆出现折返，请从一侧移到另一侧")
            sensor = Sensor(p, tuple(np.linspace(start, stop, N).tolist()), sigma)
        return sensor

    def finish(self):
        if not self.collecting or not self.started or not self.ready:
            raise ValueError("请先锁定起点并保持终点稳定")
        self.final = self._point()
        self.fits = {}
        self.reasons = {}
        for p in self.ports:
            try:
                self.fits[p] = self._fit(p)
            except ValueError as exc:
                self.reasons[p] = str(exc)
        # One folded channel alone cannot distinguish opening from closing.
        # A partner must be selected and healthy when applying the profile.
        for group in GROUPS:
            ps = [self.profile.sensors[i].port for i in group]
            folded = [p for p in ps if p in self.fits and self.fits[p].peak is not None]
            for p in folded:
                if not any(q in self.fits and self.fits[q].peak is None for q in ps):
                    self.reasons[p] = "过峰曲线缺少同指单调参考，请两路一起标"
                    del self.fits[p]
        if not self.fits:
            self.fail("本次没有可应用的曲线。检查下方原因，或用手动取点。")
        elif self.reasons:
            self.stage = "partial"
            self.note = "只应用通过的端口，其他端口的原曲线不变。"
            self._set_text()
        else:
            self.stage = "valid"
            self.note = ""

    def candidate(self, eligible, adc):
        if self.stage not in ("partial", "valid") or not self.fits:
            raise ValueError("没有可保存的曲线")
        for p, s in self.fits.items():
            if p not in eligible or not Inverse(s).candidates(adc[p - 1]):
                raise ValueError(f"P{p:02} 当前值超出新曲线或信号中断，未写入")
        return Profile(
            tuple(self.fits.get(s.port, s) for s in self.profile.sensors), "右手 · 实测标定"
        )
