"""Passive serial selection. Enumeration and serial I/O never run on the sim tick.

Enumerate periodically. Opening is restricted to the active manual choice, a
registered port, or the native Espressif USB VID/PID used by XIAO ESP32-C3.
A USB match permits a probe, not signal adoption. Verify the 16-ADC protocol.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import deque
from dataclasses import dataclass

from serial.tools.list_ports import comports

from ..hand.wire import Frame, SerialInput


@dataclass(frozen=True)
class Endpoint:
    port: str
    name: str
    key: str
    xiao: bool = False

    def summary(self):
        return {"port": self.port, "name": self.name, "xiao": self.xiao}


def endpoints():
    rows = []
    for p in comports():
        # A board can be assigned a different COM number when reconnected.
        # Avoid exporting the USB serial in any API or recording.
        identity = p.serial_number or f"{p.device}/{p.location}/{p.description}"
        key = hashlib.sha256(f"{p.vid}/{p.pid}/{identity}".encode()).hexdigest()[:24]
        name = p.description or p.device
        if p.serial_number:
            name = name.replace(p.serial_number, "…")
        rows.append(Endpoint(p.device, name, key, (p.vid, p.pid) == (0x303A, 0x1001)))
    return sorted(rows, key=lambda e: e.port)


@dataclass(frozen=True)
class Batch:
    """One hardware epoch and one wire protocol per batch."""

    ports: tuple[Endpoint, ...] = ()
    endpoint: Endpoint | None = None
    generation: int = 0
    fmt: str = ""
    frames: tuple[Frame, ...] = ()
    error: str = ""
    bad: int = 0
    missed: int | None = None
    dropped: int = 0


class SerialDiscovery:
    """This thread owns each serial object from open to close.

    A generation fence discards a late probe after a mode change. Only short
    state transfers happen under lock. All setup, enumeration, blocking reads
    and teardown occur outside it. Frames are drained in timestamp order.
    """

    def __init__(
        self,
        *,
        registered=(),
        enumerate_ports=endpoints,
        open_port=SerialInput,
        scan_interval=1.0,
        timeout=1.45,
        retry=1.5,
    ):
        self._find = enumerate_ports
        self._open = open_port
        self._registered = frozenset(registered)
        self._scan_interval = scan_interval
        self._timeout = timeout
        self._retry = retry
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._command = (0, "off", "")
        self._generation = 0
        self._ports = ()
        self._queue = deque(maxlen=1024)
        self._reset()

    def _reset(self, error=""):
        self._queue.clear()
        self._active = None
        self._fmt = ""
        self._error = error
        self._bad = self._lost = self._overruns = 0
        self._missed = None
        self._generation += 1

    def configure(self, mode, port=""):
        with self._lock:
            self._command = (self._command[0] + 1, mode, port)
            self._reset()
        self._wake.set()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="mese-hall-discovery")
        self._thread.start()

    def close(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2.5)
        with self._lock:
            self._reset()

    def poll(self):
        with self._lock:
            batch = Batch(
                ports=self._ports,
                endpoint=self._active,
                generation=self._generation,
                fmt=self._fmt,
                frames=tuple(self._queue),
                error=self._error,
                bad=self._bad,
                missed=self._missed,
                dropped=self._overruns + self._lost,
            )
            self._queue.clear()
        return batch

    def _publish(self, command, port, stream, frames):
        with self._lock:
            if self._command != command:
                return
            fmt = stream.framer.fmt
            if (self._active, self._fmt) != (port, fmt):
                self._reset()
            self._active = port
            self._fmt = fmt
            self._error = ""
            self._bad = stream.framer.bad
            self._missed = stream.framer.missing if fmt == "H16" else None
            self._lost = stream.lost
            self._overruns += max(0, len(self._queue) + len(frames) - self._queue.maxlen)
            self._queue.extend(frames)

    def _allowed(self, port, mode, manual):
        if mode == "auto":
            return port.xiao or port.port in self._registered
        return mode == "manual" and port.port == manual

    @staticmethod
    def _close_link(stream):
        if stream is not None:
            try:
                stream.close()
            except (OSError, ValueError):
                # Windows can lose the COM handle while a USB device is removed.
                pass

    def _run(self):
        current = stream = port = None
        retry_at = {}
        next_scan = last_frame = 0.0
        candidates = ()
        try:
            while not self._stop.is_set():
                with self._lock:
                    command = self._command
                _, mode, manual = command
                now = time.perf_counter()
                if current != command:
                    self._close_link(stream)
                    current, stream, port = command, None, None
                    retry_at.clear()
                    next_scan = 0.0
                try:
                    if now >= next_scan:
                        next_scan = now + self._scan_interval
                        candidates = tuple(self._find())
                        with self._lock:
                            self._ports = candidates
                        if port and port not in candidates:
                            raise OSError("USB 设备已拔出")
                    if stream is None:
                        # Recheck after a potentially slow OS enumeration.
                        # A request to stop probing takes effect before open.
                        with self._lock:
                            if self._stop.is_set() or command != self._command:
                                continue
                        port = next(
                            (
                                p
                                for p in candidates
                                if self._allowed(p, mode, manual)
                                and now >= retry_at.get(p.port, 0.0)
                            ),
                            None,
                        )
                        if port:
                            stream = self._open(port.port)
                            last_frame = time.perf_counter()
                    if stream is not None:
                        if stream.error:
                            raise OSError("连接中断")
                        frames = tuple(stream.drain())
                        if frames and stream.framer.fmt in ("ASCII", "H16"):
                            if self._fmt and self._fmt != stream.framer.fmt:
                                raise OSError("数据协议已切换")
                            last_frame = time.perf_counter()
                            self._publish(command, port, stream, frames)
                        elif now - last_frame > self._timeout:
                            raise OSError("未持续收到 16 路整帧")
                except (OSError, ValueError, RuntimeError) as exc:
                    self._close_link(stream)
                    if port:
                        retry_at[port.port] = time.perf_counter() + self._retry
                    # Never display a hardware ID or a serial stack trace in UI.
                    reason = str(exc)
                    if reason not in (
                        "USB 设备已拔出",
                        "连接中断",
                        "未持续收到 16 路整帧",
                        "数据协议已切换",
                    ):
                        reason = "串口忙或不可用" if port else "暂时无法枚举串口"
                    error = (port.port + " · " if port else "") + reason + "，将自动重试"
                    stream, port = None, None
                    with self._lock:
                        if command == self._command:
                            self._reset(error)
                self._wake.wait(0.003 if stream else 0.12)
                self._wake.clear()
        finally:
            self._close_link(stream)
