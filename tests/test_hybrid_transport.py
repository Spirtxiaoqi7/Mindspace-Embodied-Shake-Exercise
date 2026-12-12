"""Protocol and threaded discovery checks using in-memory USB endpoints only."""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mese.hand.wire import Framer, encode_h16
from mese.hardware import Endpoint, SerialDiscovery
from mese.hardware.transport import endpoints

UNKNOWN = Endpoint("A", "other", "first")
KNOWN = Endpoint("B", "candidate", "second", True)
ROW = tuple(range(2010, 2026))
ASCII = (" ".join(map(str, ROW)) + "\n").encode()


class Stream:
    """A receive-only fixture. There is deliberately no write method."""

    def __init__(self, chunks):
        self.framer = Framer()
        self.lost = 0
        self.error = ""
        self.closed = threading.Event()
        self.chunks = list(chunks)

    def drain(self):
        if self.chunks:
            return self.framer.feed(self.chunks.pop(0), time.perf_counter())
        return ()

    def close(self):
        self.closed.set()


class DiscoveryTest(unittest.TestCase):
    def make(self, opening, *, find=lambda: (UNKNOWN, KNOWN), **extra):
        worker = SerialDiscovery(
            enumerate_ports=find, open_port=opening, scan_interval=0.01, **extra
        )
        self.addCleanup(worker.close)
        worker.configure("auto")
        worker.start()
        return worker

    def wait_for(self, worker, condition):
        until = time.perf_counter() + 2
        event = threading.Event()
        while time.perf_counter() < until:
            batch = worker.poll()
            if condition(batch):
                return batch
            event.wait(0.003)
        self.fail(f"Timed out waiting for a test endpoint. Last batch {batch}")

    def test_auto_only_opens_recognized_port_and_decodes_split_h16(self):
        ports = []
        first, second = encode_h16(12, 20000, ROW), encode_h16(15, 50000, ROW)
        stream = Stream([first[:15], first[15:] + second])

        def open_probe(p):
            ports.append(p)
            return stream

        worker = self.make(open_probe)
        batch = self.wait_for(worker, lambda b: b.frames)
        self.assertEqual(ports, ["B"])
        self.assertEqual(batch.endpoint, KNOWN)
        self.assertEqual(batch.fmt, "H16")
        self.assertEqual(batch.missed, 2)
        self.assertEqual([f.seq for f in batch.frames], [12, 15])
        self.assertAlmostEqual(batch.frames[1].t - batch.frames[0].t, 0.03)
        self.assertEqual(batch.frames[0].adc, ROW)
        worker.configure("off")
        self.assertTrue(stream.closed.wait(2))
        self.assertIsNone(worker.poll().endpoint)

    def test_legacy_rejects_malformed_rows_and_honours_registered_ports(self):
        ports = []
        stream = Stream([b"1 2 3\n" + ASCII + ASCII])

        def open_probe(p):
            ports.append(p)
            return stream

        worker = self.make(open_probe, registered=["A"])
        batch = self.wait_for(worker, lambda b: b.frames)
        self.assertEqual(ports, ["A"])
        self.assertEqual(batch.fmt, "ASCII")
        self.assertIsNone(batch.missed)
        self.assertEqual(batch.bad, 1)
        self.assertEqual([f.adc for f in batch.frames], [ROW, ROW])
        self.assertEqual(worker.poll().frames, ())

    def test_malformed_only_stream_never_claims_connection(self):
        stream = Stream([b"status\n0 0 0\n"])
        worker = self.make(lambda _: stream, timeout=0.035, retry=1)
        batch = self.wait_for(worker, lambda b: b.error)
        self.assertTrue(stream.closed.is_set())
        self.assertIsNone(batch.endpoint)
        self.assertIn("16", batch.error)

    def test_port_busy_retries_another_candidate(self):
        attempted = []
        stream = Stream([ASCII])
        available = threading.Event()

        def open_probe(p):
            attempted.append(p)
            if p == "A":
                raise OSError("private endpoint identity")
            available.wait(2)
            return stream

        worker = self.make(open_probe, registered=["A"], retry=0.7)
        self.addCleanup(available.set)
        batch = self.wait_for(worker, lambda b: b.error)
        self.assertNotIn("private", batch.error)
        self.assertIn("串口", batch.error)
        available.set()
        batch = self.wait_for(worker, lambda b: b.frames)
        self.assertEqual(attempted, ["A", "B"])
        self.assertEqual(batch.error, "")
        self.assertEqual(batch.endpoint, KNOWN)

    def test_no_late_probe_when_mode_changes_during_enumeration(self):
        entered, release = threading.Event(), threading.Event()
        opened = []

        def find():
            entered.set()
            release.wait(2)
            return (KNOWN,)

        def open_probe(p):
            opened.append(p)
            return Stream([ASCII])

        worker = self.make(open_probe, find=find)
        self.addCleanup(release.set)
        self.assertTrue(entered.wait(2))
        self.assertIsNone(worker.poll().endpoint)
        worker.configure("off")
        release.set()
        self.wait_for(worker, lambda b: b.ports)
        worker.close()
        self.assertEqual(opened, [])

    def test_stale_read_is_fenced_after_changing_ports(self):
        entered, release = threading.Event(), threading.Event()
        slow, fast = Stream([ASCII]), Stream([ASCII])

        def open_probe(p):
            if p == "B":
                entered.set()
                release.wait(2)
                return slow
            return fast

        worker = self.make(open_probe)
        self.addCleanup(release.set)
        self.assertTrue(entered.wait(2))
        worker.configure("manual", "A")
        release.set()
        batch = self.wait_for(worker, lambda b: b.frames)
        self.assertTrue(slow.closed.is_set())
        self.assertEqual(batch.endpoint, UNKNOWN)
        self.assertEqual(len(batch.frames), 1)

    def test_queued_overflow_is_counted(self):
        stream = Stream([ASCII * 1031])
        worker = self.make(lambda _: stream)
        batch = self.wait_for(worker, lambda b: b.frames)
        self.assertEqual(len(batch.frames), 1024)
        self.assertEqual(batch.frames[0].seq, 7)
        self.assertEqual(batch.frames[-1].seq, 1030)
        self.assertEqual(batch.dropped, 7)

    def test_no_usb_serial_in_public_device_description(self):
        device = SimpleNamespace(
            device="A",
            description="device-PLAIN_ID",
            serial_number="PLAIN_ID",
            vid=0x303A,
            pid=0x1001,
        )
        with patch("mese.hardware.transport.comports", return_value=[device]):
            item = endpoints()[0]
            self.assertNotIn("PLAIN_ID", str(item.summary()))
            self.assertNotIn(item.key, str(item.summary()))
            self.assertTrue(item.xiao)


if __name__ == "__main__":
    unittest.main()
