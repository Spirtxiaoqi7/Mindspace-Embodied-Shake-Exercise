"""Read the installed 16-column ASCII stream or the optional timestamped H16.
No hardware writes. Frames are queued individually even when USB batches them.
"""

import struct
import time
from binascii import crc_hqx
from collections import deque
from dataclasses import dataclass
from queue import Empty, Full, Queue
from threading import Event, Thread

import serial
from serial.tools.list_ports import comports

MAGIC = b"H16\x01"
BODY = struct.Struct("<4sII16H")
SIZE = BODY.size + 2


@dataclass(frozen=True)
class Frame:
    t: float
    adc: tuple
    seq: int
    arrival: float


def encode_h16(seq, tick, values):
    body = BODY.pack(MAGIC, seq, tick, *values)
    return body + struct.pack("<H", crc_hqx(body, 0xFFFF))


def parse_ascii(line):
    fields = line.strip().split()
    if len(fields) != 16 or any(len(x) > 4 or not x.isdigit() for x in fields):
        raise ValueError("不是 16 路 ADC 帧")
    raw = tuple(map(int, fields))
    if max(raw) > 4095:
        raise ValueError("超出 ADC 范围")
    return raw


class Framer:
    def __init__(self):
        self.buf = bytearray()
        self.last_seq = self.tick = self.last = None
        self.fmt = "auto"
        self.bad = self.missing = self.n = self.reboots = 0
        self.last_host = None
        self.periods = deque(maxlen=32)

    def feed(self, chunk, arrival):
        self.buf.extend(chunk)
        packets = []
        while self.buf:
            header = self.buf.find(MAGIC)
            end = self.buf.find(b"\n")
            if header == 0:
                if len(self.buf) < SIZE:
                    break
                block = self.buf[:SIZE]
                if crc_hqx(block[:-2], 0xFFFF) != int.from_bytes(block[-2:], "little"):
                    del self.buf[0]
                    self.bad += 1
                    continue
                del self.buf[:SIZE]
                _, seq, tick, *adc = BODY.unpack_from(block)
                if max(adc) > 4095:
                    self.bad += 1
                    continue
                packets.append((seq, tick, tuple(adc)))
            elif header > 0 and (end < 0 or header < end):
                self.bad += 1
                del self.buf[:header]
            elif end >= 0:
                line = bytes(self.buf[:end])
                del self.buf[: end + 1]
                try:
                    packets.append((None, None, parse_ascii(line)))
                except ValueError:
                    self.bad += 1
            else:
                if len(self.buf) > 180:
                    del self.buf[:-3]
                    self.bad += 1
                break
        if not packets:
            return []
        dt = (arrival - self.last_host) / len(packets) if self.last_host is not None else 0.01
        if 0.001 < dt < 0.2:
            self.periods.append(dt)
        # Legacy ASCII has no device clock. Interpolate coalesced rows only
        # inside the observed USB arrival interval. Never invent ADC samples.
        if self.last_host is None or dt > 0.18:
            dt = sorted(self.periods)[len(self.periods) // 2] if self.periods else 0.01
        self.last_host = arrival
        frames = []
        for i, (seq, tick, raw) in enumerate(packets):
            host = arrival - (len(packets) - i - 1) * dt
            stamp = host
            if seq is not None:
                self.fmt = "H16"
                if self.last_seq is not None:
                    gap = (seq - self.last_seq) & 0xFFFFFFFF
                    delta = (tick - self.tick) & 0xFFFFFFFF
                    if gap == 0:
                        self.bad += 1
                        continue
                    if gap >= 0x80000000 or not 0 < delta < 0x80000000:
                        self.reboots += 1
                        stamp = max(self.last + 0.2, host)
                    else:
                        self.missing += gap - 1
                        stamp = self.last + delta * 1e-6
                self.last_seq, self.tick = seq, tick
            else:
                self.fmt = "ASCII"
                self.tick = self.last_seq = None
                seq = self.n
            if self.last is not None:
                stamp = max(self.last + 0.000001, stamp)
            self.last = stamp
            frames.append(Frame(stamp, raw, seq, arrival))
            self.n += 1
        return frames


def serial_ports():
    return [
        {
            "port": p.device,
            "name": p.description or p.device,
            "xiao": (p.vid, p.pid) == (0x303A, 0x1001),
        }
        for p in comports()
    ]


class SerialInput:
    def __init__(self, port):
        if not any(row["port"] == port for row in serial_ports()):
            raise ValueError("未找到所选串口，请刷新端口")
        self.port = port
        self.framer = Framer()
        self.rows = Queue(maxsize=4096)
        self.lost = 0
        self.error = ""
        self.stop = Event()
        self.wire = serial.Serial(port=None, baudrate=115200, timeout=0.05)
        self.wire.rts = False
        self.wire.dtr = True
        self.wire.port = port
        self.wire.open()
        self.worker = Thread(target=self._read, name="hall16-usb", daemon=True)
        self.worker.start()

    def _read(self):
        try:
            self.wire.reset_input_buffer()
            # Discard the first legacy line if the link opens mid-number.
            starting = True
            while not self.stop.is_set():
                first = self.wire.read(1)
                if not first:
                    continue
                chunk = first + self.wire.read(min(self.wire.in_waiting, 8192))
                for f in self.framer.feed(chunk, time.perf_counter()):
                    if starting:
                        starting = False
                        if self.framer.fmt == "ASCII":
                            continue
                    try:
                        self.rows.put_nowait(f)
                    except Full:
                        self.lost += 1
        except (OSError, ValueError, serial.SerialException) as exc:
            self.error = str(exc)

    def drain(self):
        while True:
            try:
                yield self.rows.get_nowait()
            except Empty:
                break

    def close(self):
        self.stop.set()
        self.worker.join(timeout=0.25)
        self.wire.close()
