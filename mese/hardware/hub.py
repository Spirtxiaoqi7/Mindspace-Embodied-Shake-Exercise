"""A single hand interface. All public calls share the owning runtime lock."""

from __future__ import annotations

import time
from collections import deque
from itertools import islice

from ..hand.calibration import Profile, empty_profile
from ..hand.decoder import BAD, Estimate
from .fixture import PATTERNS, Fixture
from .fusion import Fusion
from .profiles import ProfileStore, Sweep, by_role, measured_profile, version
from .qualification import PORTS, STALE_S, OfferGate, Qualifier
from .transport import Batch, SerialDiscovery


class HybridHub:
    """Read-only discovery, consent, calibration and per-sensor late fusion.

    Inject clock and transport for offline replay. The controller owns the
    hub, calls mix once per tick and serializes command/snapshot access.
    """

    def __init__(
        self, data=None, discover=True, *, registered=(), transport=None, clock=time.perf_counter
    ):
        self._clock = clock
        self._io = transport if transport is not None else SerialDiscovery(registered=registered)
        self._store = ProfileStore(data)
        self._mapping = PORTS
        self._fusion = Fusion()
        self._ports = ()
        self._nonce = 0
        self._epoch = 0
        self._wire_id = 0
        self._wire = deque(maxlen=1500)
        self._samples = []
        self._sweep = None
        self._mode("auto" if discover else "off")

    def start(self):
        self._io.start()

    def close(self):
        self._io.close()
        self._mode("off")

    @property
    def enabled(self):
        return self.mode != "off"

    def _mode(self, mode, port="", pattern="middle"):
        if mode not in ("auto", "manual", "demo", "off"):
            raise ValueError("未知接入模式")
        if mode == "manual" and (
            not isinstance(port, str) or port not in {p.port for p in self._ports}
        ):
            raise ValueError("请从当前设备列表选择一个串口")
        if not isinstance(pattern, str) or pattern not in PATTERNS:
            raise ValueError("未知的试验信号")
        self.mode = mode
        self._manual = port if mode == "manual" else ""
        self._io.configure(mode if mode != "demo" else "off", self._manual)
        self._demo = Fixture(self._clock(), pattern) if mode == "demo" else None
        self._key = None
        self._batch = Batch()
        self._samples = []
        self._selected = set()
        self._ignored = set()
        self._note = ""
        self._profile_error = ""
        self._clear_stream()
        self._set_profile(self._demo.profile if self._demo else empty_profile())

    def _clear_stream(self):
        self._epoch += 1
        self._wire.clear()
        self._health = Qualifier()
        self._offers = OfferGate()
        self._pending_ports = ()
        self._offer_after = 0.0
        self._fusion.reset()
        self._latest = None
        self._arrivals = deque(maxlen=1024)
        self._n = 0
        self._connected = False
        self._prompt = None
        self._candidate_at = None
        if self._sweep:
            self._sweep = None
            self._note = "信号中断，已取消本次标定"
        if self._demo:
            self._demo.sweep = None

    def _set_profile(self, profile):
        self._profile = by_role(profile, self._mapping)
        self._version = version(self._profile)
        self._calibrated = frozenset(s.port for s in self._profile.sensors if s.enabled)
        self._fusion.reset()

    def export_profile(self):
        return self._profile.as_dict()

    def _change_device(self, key):
        self._key = key
        self._profile_error = ""
        self._selected.clear()
        self._ignored.clear()
        self._note = ""
        try:
            self._set_profile(self._demo.profile if self._demo else self._store.load(key))
        except (ValueError, TypeError, OSError, RecursionError):
            self._set_profile(empty_profile())
            self._profile_error = "本机标定文件无法读取，当前仅预览实测值"

    def _bind(self, batch):
        previous = self._batch
        self._batch = batch
        if batch.endpoint is None:
            if previous.endpoint is not None:
                self._clear_stream()
            return
        key = f"{batch.endpoint.key}/{batch.fmt}"
        if key != self._key or batch.generation != previous.generation or not previous.endpoint:
            self._clear_stream()
            if key != self._key:
                self._change_device(key)

    def _observe(self, frame):
        last = self._latest
        if last and (
            frame.t <= last.t
            or frame.t - last.t > STALE_S
            or frame.arrival - last.arrival > STALE_S
        ):
            self._clear_stream()
        self._latest = frame
        self._wire_id += 1
        packet = {
            "id": self._wire_id,
            "epoch": self._epoch,
            "seq": frame.seq,
            "timeNs": round(frame.t * 1e9),
            "arrivalNs": round(frame.arrival * 1e9),
            "adc": list(frame.adc),
        }
        self._samples.append(packet)
        self._wire.append(packet)
        self._connected = True
        self._n += 1
        self._arrivals.append(frame.arrival)
        while len(self._arrivals) > 2 and self._arrivals[0] < frame.arrival - 1.5:
            self._arrivals.popleft()
        eligible = self._health.push(frame.t, frame.adc)
        if not self._demo:
            # A large USB batch spans device time but supplies only one
            # arrival. Wait for continuing input before opening a dialog.
            self._offers.observe(frame.arrival, eligible)
        if self._sweep:
            try:
                self._sweep.push(frame, eligible)
            except ValueError as exc:
                self._cancel_sweep()
                self._note = str(exc)
        self._fusion.observe(frame, self._profile, eligible & self._selected & self._calibrated)

    def _offer(self, now):
        if self._sweep:
            self._candidate_at = self._prompt = None
            return
        ready = self._health.ready if self._demo else self._offers.ready
        candidates = tuple(sorted(ready - self._selected - self._ignored))
        if self._prompt and not self._demo:
            if all(p in candidates for p in self._prompt["ports"]):
                # Do not change the meaning of an already visible button.
                # Later arrivals get their own offer once this one is resolved.
                return
            # Hide stale choices immediately. Allow other unstable wires to
            # settle before presenting a smaller replacement group.
            self._offer_after = now + 0.60
            self._prompt = None
        if not candidates:
            self._candidate_at = self._prompt = None
            return
        if self._prompt and tuple(self._prompt["ports"]) == candidates:
            return
        if self._candidate_at is None or self._pending_ports != candidates:
            self._candidate_at = now
            self._pending_ports = candidates
            self._prompt = None
        if now >= self._offer_after and now - self._candidate_at >= 0.12:
            self._nonce += 1
            self._prompt = {
                "id": self._nonce,
                "ports": list(candidates),
                "demo": self._demo is not None,
            }

    def mix(self, sim_estimate: Estimate, sim_profile: Profile) -> Estimate:
        now = self._clock()
        # A new list keeps previously queued episode frames immutable.
        self._samples = []
        mapping = tuple(s.port for s in sim_profile.sensors)
        if mapping != self._mapping:
            self._mapping = mapping
            self._cancel_sweep()
            self._set_profile(self._profile)
            self._selected.clear()
            self._ignored.clear()
            self._prompt = self._candidate_at = None
            self._note = "手部映射变化，已按物理端口保留标定，请重新选择通道"
        batch = self._io.poll()
        self._ports = batch.ports
        if self._demo:
            batch = self._demo.poll(now)
        elif not self.enabled:
            batch = Batch()
        self._bind(batch)
        if batch.endpoint:
            for frame in batch.frames:
                self._observe(frame)
        if self._connected and now - self._latest.arrival > STALE_S:
            self._clear_stream()
        self._offer(now)
        return self._fusion.combine(sim_estimate, mapping, "demo" if self._demo else "serial", now)

    def _cancel_sweep(self):
        self._sweep = None
        if self._demo:
            self._demo.sweep = None

    def _commit(self, profile):
        if self._demo:
            profile = Profile(profile.sensors, "试验设备 · 拟合曲线")
        else:
            try:
                self._store.save(self._key, profile)
            except OSError as exc:
                raise ValueError("无法写入本机标定，已保留原曲线") from exc
        self._profile_error = ""
        self._set_profile(profile)

    def _calibrate(self, phase, spread):
        if phase == "cancel":
            self._cancel_sweep()
            return "已取消本次标定"
        if phase == "start":
            if self._sweep:
                raise ValueError("已有一轮标定在采集")
            if type(spread) is not bool:
                raise ValueError("横摆选项需要布尔值")
            self._sweep = Sweep(self._profile, self._selected & self._health.ready, spread)
            self._offer(self._clock())
            if self._demo:
                self._demo.sweep = self._clock()
            return "请从一端匀速移到另一端，首尾各停半秒"
        if phase == "finish" and self._sweep:
            capture = self._sweep
            self._cancel_sweep()
            profile, ports = capture.finish()
            self._commit(profile)
            return "已标定 " + "、".join(f"P{p:02}" for p in ports)
        raise ValueError("请先开始本轮标定")

    def _consent(self, op, data):
        if self._sweep:
            raise ValueError("请先结束当前标定")
        if op == "select":
            ports = data.get("ports")
            if (
                not isinstance(ports, list)
                or len(ports) > 16
                or any(type(p) is not int or p not in PORTS for p in ports)
                or len(set(ports)) != len(ports)
            ):
                raise ValueError("请选择不重复的 P01–P16 端口号")
            self._selected = set(ports)
            self._ignored = set(self._health.ready - self._selected)
        else:
            prompt_id = data.get("id")
            if not self._prompt or type(prompt_id) is not int or self._prompt["id"] != prompt_id:
                raise ValueError("候选通道已变动，请查看最新提示")
            if op == "dismiss":
                self._ignored.update(self._prompt["ports"])
            else:
                self._selected.update(self._prompt["ports"])
        self._prompt = self._candidate_at = None
        if not self._fusion.admitted <= self._selected:
            self._fusion.reset()
        if op == "dismiss":
            return "已保留当前输入，可随时手动选择"
        if (self._selected & self._health.ready) - self._calibrated:
            return "已选择通道，未标定端口继续模拟，请先标定"
        return "已更新接入通道" if self._selected else "全部通道已恢复模拟"

    def command(self, data: dict) -> str:
        if not isinstance(data, dict):
            raise TypeError("需要硬件命令对象")
        message = self._dispatch(data.get("op"), data)
        self._note = message
        return message

    def _dispatch(self, op, data):
        if op == "mode":
            self._mode(data.get("mode"), data.get("port", ""), data.get("pattern", "middle"))
            return {
                "auto": "已启用自动发现",
                "manual": "正在等候串口数据",
                "off": "已关闭设备接入",
                "demo": "已启用合成试验设备",
            }[self.mode]
        if op == "demo":
            pattern = data.get("pattern")
            if not isinstance(pattern, str) or pattern not in PATTERNS:
                raise ValueError("未知试验信号")
            if not self._demo or (pattern == "raw") != (self._demo.pattern == "raw"):
                self._mode("demo", pattern=pattern)
            else:
                self._cancel_sweep()
                self._demo.pattern = pattern
            return "已切换试验信号"
        if not self._connected or self._clock() - self._latest.arrival > STALE_S:
            if op == "select" and data.get("ports") == []:
                return self._consent(op, data)
            raise ValueError("请先连接有连续数据的设备")
        if op in ("accept", "dismiss", "select"):
            return self._consent(op, data)
        if op == "calibrate":
            return self._calibrate(data.get("phase"), data.get("spread", False))
        if op == "profile":
            if self._sweep:
                raise ValueError("请先结束当前标定")
            profile = measured_profile(data.get("data"), allow_demo=self._demo is not None)
            self._commit(profile)
            return "标定已按物理端口载入"
        raise ValueError("未知硬件命令")

    def _channels(self):
        m = self._fusion.measured
        state = {p: m.states[i] for i, p in enumerate(self._mapping)} if m else {}
        for p in PORTS:
            reason = self._health.status[p - 1] if self._connected else "offline"
            if reason == "ready":
                if p not in self._calibrated:
                    reason = "uncalibrated"
                elif p in self._fusion.admitted and state.get(p) in BAD:
                    reason = "range" if state[p] == "fault" else "ambiguous"
            yield {
                "port": p,
                "adc": self._latest.adc[p - 1] if self._latest else None,
                "status": reason,
                "source": self._fusion.sources[p - 1],
                "selected": p in self._selected,
                "calibrated": p in self._calibrated,
                "static": self._health.static[p - 1],
            }

    def snapshot(self):
        channels = list(self._channels())
        elapsed = self._arrivals[-1] - self._arrivals[0] if self._arrivals else 0
        batch = self._batch
        return {
            "enabled": self.enabled,
            "mode": self.mode,
            "connected": self._connected,
            "device": batch.endpoint.port if batch.endpoint else self._manual,
            "pattern": self._demo.pattern if self._demo else None,
            "ports": [p.summary() for p in self._ports],
            "frames": self._n,
            "epoch": self._epoch,
            "wireId": self._wire_id,
            "hz": round((len(self._arrivals) - 1) / elapsed, 1) if elapsed else 0,
            "active": sorted(self._fusion.active),
            "available": sorted(self._health.ready),
            "awaiting": sorted((self._health.ready & self._selected) - self._calibrated),
            "selected": sorted(self._selected),
            "channels": channels,
            "problem": [
                c["port"]
                for c in channels
                if c["status"] in ("bounce", "noise", "duplicate", "spike", "range", "ambiguous")
            ],
            "pairs": [list(pair) for pair in self._health.pairs],
            "prompt": {**self._prompt, "ports": self._prompt["ports"][:]} if self._prompt else None,
            "note": self._note,
            "error": batch.error or self._profile_error,
            "sweep": self._sweep.summary() if self._sweep else None,
            "profileVersion": self._version,
            "protocol": batch.fmt,
            "bad": batch.bad,
            "missed": batch.missed,
            "dropped": batch.dropped,
        }

    def raw_since(self, cursor: int):
        """ADC preview has its own cursor, independent of pausing physics."""
        count = min(max(self._wire_id - cursor, 0), len(self._wire), 500)
        return [
            [p["id"], p["timeNs"] // 1000, p["adc"]]
            for p in reversed(list(islice(reversed(self._wire), count)))
        ]

    def provenance(self):
        frame = self._latest
        return {
            "mode": self.mode,
            "protocol": self._batch.fmt,
            "connected": self._connected,
            "epoch": self._epoch,
            "profileVersion": self._version,
            "selected": sorted(self._selected),
            "mapping": list(self._mapping),
            "deviceAdc": list(frame.adc) if frame else None,
            "deviceSeq": frame.seq if frame else None,
            "deviceBatchSize": len(self._samples),
            "deviceFrames": self._samples,
            "wireStats": {
                "bad": self._batch.bad,
                "missed": self._batch.missed,
                "dropped": self._batch.dropped,
            },
            "deviceTimeNs": round(frame.t * 1e9) if frame else None,
            "deviceArrivalNs": round(frame.arrival * 1e9) if frame else None,
            **self._fusion.provenance(self._mapping),
        }
