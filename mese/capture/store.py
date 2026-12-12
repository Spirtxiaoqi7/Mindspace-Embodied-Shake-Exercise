"""Each episode is a portable SQLite file. Only the writer thread touches its
writable connection. Each committed block remains readable after an interrupted run.
"""

import csv
import hashlib
import io
import json
import queue
import re
import sqlite3
import threading
import uuid
import zipfile
import zlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def metadata(db, key, value):
    db.execute("insert or replace into info values (?, ?)", (key, encoded(value)))


class Recorder:
    """Never hide a truncated episode. Backpressure ends it with an explicit error."""

    def __init__(self, path, manifest):
        self.path = path
        self.id = path.stem
        self.frames = 0
        self.written = 0
        self.success = False
        self.upright = False
        self.sources = set()
        self.samples = 0
        self.error = ""
        self.closed = threading.Event()
        self.queue = queue.Queue(maxsize=2000)
        self.thread = threading.Thread(target=self._write, name="mese-episode", daemon=True)
        self.manifest = manifest
        self.thread.start()

    def append(self, snapshot):
        if self.closed.is_set():
            return
        try:
            self.queue.put_nowait((self.frames, snapshot))
            self.frames += 1
        except queue.Full:
            self.finish("写入队列已满，采集提前结束")

    def finish(self, error=""):
        if error:
            self.error = error
        self.closed.set()

    def _write(self):
        try:
            with closing(sqlite3.connect(self.path)) as db:
                db.executescript("""
                    pragma synchronous=normal;
                    create table info (key text primary key, data blob);
                    create table frames (i integer primary key, data blob);
                """)
                metadata(db, "manifest", self.manifest)
                db.commit()
                profile = None
                while not self.closed.is_set() or not self.queue.empty():
                    try:
                        index, frame = self.queue.get(timeout=0.025)
                    except queue.Empty:
                        continue
                    profile = frame["input"].get("profileVersion")
                    data = zlib.compress(encoded(frame), 1)
                    db.execute("insert into frames values (?,?)", (index, data))
                    self.written = index + 1
                    self.success = frame["world"]["placed"]
                    self.upright = frame["world"]["uprightPlaced"]
                    self.sources.update(frame["input"]["sources"])
                    self.samples += len(frame["input"].get("deviceFrames", ()))
                    if self.written % 50 == 0:
                        db.commit()
                metadata(
                    db,
                    "result",
                    {
                        "n": self.written,
                        "error": self.error,
                        "placed": self.success,
                        "uprightPlaced": self.upright,
                        "sources": sorted(self.sources),
                        "lastProfileVersion": profile,
                        "complete": not bool(self.error),
                        "deviceSamples": self.samples,
                    },
                )
                db.commit()
        except Exception as exc:
            self.finish(f"写入失败，{exc}")

    def status(self):
        return dict(
            id=self.id,
            n=self.frames,
            written=self.written,
            deviceSamples=self.samples,
            single=self.manifest["single"],
            task=self.manifest["task"],
            finalizing=self.closed.is_set(),
            error=self.error,
        )


class Archive:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def start(self, manifest):
        now = datetime.now(UTC)
        name = now.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
        return Recorder(
            self.root / f"{name}.sqlite",
            {**manifest, "id": name, "created": now.isoformat(timespec="milliseconds")},
        )

    def _path(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", name):
            raise ValueError("记录编号格式错误")
        path = self.root / (name + ".sqlite")
        if not path.is_file():
            raise FileNotFoundError("记录不存在")
        return path

    def _open(self, name):
        return closing(sqlite3.connect(self._path(name).as_uri() + "?mode=ro", uri=True))

    def manifest(self, name):
        with self._open(name) as db:
            items = {k: json.loads(data) for k, data in db.execute("select key,data from info")}
            if "result" not in items:
                n = db.execute("select count(*) from frames").fetchone()[0]
                items["result"] = {"n": n, "complete": False, "error": "记录未完整结束"}
        return {**items["manifest"], **items["result"]}

    def listing(self, exclude=""):
        result = []
        for path in sorted(
            self.root.glob("*.sqlite"), key=lambda p: p.stat().st_mtime_ns, reverse=True
        ):
            if path.stem == exclude:
                continue
            try:
                meta = self.manifest(path.stem)
                row = {
                    k: meta[k]
                    for k in (
                        "id",
                        "task",
                        "created",
                        "hz",
                        "item",
                        "n",
                        "complete",
                        "error",
                        "placed",
                        "uprightPlaced",
                        "sources",
                        "source",
                        "deviceSamples",
                        "condition",
                    )
                    if k in meta
                }
                row["bytes"] = path.stat().st_size
                result.append(row)
            except (KeyError, ValueError, sqlite3.Error):
                continue
        return result

    def _rows(self, name, start=0, count=2**31, stride=1):
        with self._open(name) as db:
            for i, blob in db.execute(
                """select i,data from frames
                    where i>=? and (i-?)%?=0 order by i limit ?""",
                (start, start, stride, count),
            ):
                yield i, zlib.decompress(blob)

    def window(self, name, start=0, count=1, stride=1):
        if not (0 <= start < 2**31 and 1 <= count <= 100 and 1 <= stride <= 1000):
            raise ValueError("回放窗口需在 1 至 100 帧之间，步长须在 1 至 1000 之间")
        return [
            {"i": i, **json.loads(frame)} for i, frame in self._rows(name, start, count, stride)
        ]

    def export(self, name, destination):
        """Generate on demand from committed frames without loading a run in memory."""
        meta = self.manifest(name)
        digest = hashlib.sha256()
        with zipfile.ZipFile(
            destination, "w", zipfile.ZIP_DEFLATED, compresslevel=2, allowZip64=True
        ) as z:
            with z.open("frames.jsonl", "w", force_zip64=True) as data:
                for _, raw in self._rows(name):
                    line = raw + b"\n"
                    digest.update(line)
                    data.write(line)
            axes = meta["axes"]
            with z.open("signals.csv", "w", force_zip64=True) as buf:
                with io.TextIOWrapper(buf, encoding="utf-8", newline="") as text:
                    out = csv.writer(text)
                    out.writerow(
                        [
                            "frame",
                            "seq",
                            "epoch",
                            "sim_us",
                            "host_us",
                            "cycle",
                            *[f"P{i:02}" for i in range(1, 17)],
                            *[f"input_P{i:02}" for i in range(1, 17)],
                            *["decoded_" + k for k in axes],
                            *["target_" + k for k in axes],
                            *["actual_" + k for k in axes],
                            "lift",
                            "height_mm",
                            "opposed",
                            "placed",
                            "upright_placed",
                            "lost",
                            "contact_N",
                            "target_error_mm",
                        ]
                    )
                    for i, raw in self._rows(name):
                        row = json.loads(raw)
                        w = row["world"]
                        out.writerow(
                            [
                                i,
                                row["seq"],
                                row["epoch"],
                                row["simUs"],
                                row["hostUs"],
                                row["cycle"],
                                *row["adc"],
                                *row["input"]["sources"],
                                *row["axes"],
                                *row["target"],
                                *w["measured"],
                                row["lift"],
                                w["height"],
                                int(w["opposed"]),
                                int(w["placed"]),
                                int(w["uprightPlaced"]),
                                int(w["lost"]),
                                w.get("gripForceN"),
                                w.get("targetErrorMm"),
                            ]
                        )
            # One line per actual decoded packet. Reusing the latest sample at
            # 200 Hz must never fabricate extra observations on slower links.
            if meta.get("deviceSamples") or not meta.get("complete"):
                with z.open("device.csv", "w", force_zip64=True) as buf:
                    with io.TextIOWrapper(buf, encoding="utf-8", newline="") as text:
                        out = csv.writer(text)
                        out.writerow(
                            [
                                "frame",
                                "mode",
                                "protocol",
                                "wire_id",
                                "device_epoch",
                                "device_seq",
                                "sample_ns",
                                "arrival_ns",
                                *[f"P{i:02}" for i in range(1, 17)],
                            ]
                        )
                        for i, raw in self._rows(name):
                            source = json.loads(raw)["input"]
                            for sample in source.get("deviceFrames", ()):
                                out.writerow(
                                    [
                                        i,
                                        source["mode"],
                                        source["protocol"],
                                        sample["id"],
                                        sample["epoch"],
                                        sample["seq"],
                                        sample["timeNs"],
                                        sample["arrivalNs"],
                                        *sample["adc"],
                                    ]
                                )
            meta["framesSha256"] = digest.hexdigest()
            z.writestr("manifest.json", json.dumps(meta, ensure_ascii=False, indent=2))
