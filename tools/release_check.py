"""Verify the Research distribution, its example episode and the plotted sample stream.

Run from the root with python -m tools.release_check dist --write after local QA.
Never package an entire output directory. The explicit asset list excludes local data.
"""

import argparse
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

from examples.dataset import validate
from tools.hand_package import check as verify_glove

ROOT = Path(__file__).resolve().parents[1]
ASSETS = (
    "MESE.exe",
    "MESE-walkthrough.mp4",
    "MESE-site.mp4",
    "MESE-synthetic.zip",
    "MESE-right-hand.zip",
)
SUMS = "SHA256SUMS.txt"


def verify_episode(path, trace_path):
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    with zipfile.ZipFile(path) as archive:
        if sorted(archive.namelist()) != ["frames.jsonl", "manifest.json", "signals.csv"]:
            raise ValueError("Unexpected file in public episode")
        meta = validate(archive)
        if (
            meta["n"] != len(trace["samples"])
            or meta["n"] != 1660
            or meta["hz"] != trace["sampleHz"]
            or meta["hz"] != 200
            or meta["framesSha256"] != trace["frameHash"]
            or meta["source"] != "simulation"
            or meta["sources"] != ["sim"]
            or meta["deviceSamples"]
            or meta["sensorInputs"]
            or not meta["uprightPlaced"]
            or meta["item"] != "can"
        ):
            raise ValueError("Expected the same synthetic can cycle as the public replay")
        with archive.open("signals.csv") as f:
            if (
                sum(1 for _ in csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig")))
                != meta["n"] + 1
            ):
                raise ValueError("CSV count does not match JSONL")
        with archive.open("frames.jsonl") as stream:
            for i, line in enumerate(stream):
                frame = json.loads(line)
                source = frame["input"]
                if (
                    frame["observations"]
                    or frame["sensors"]
                    or frame["leases"]
                    or frame["events"]
                    or source["mode"] != "off"
                    or source["active"]
                    or source["deviceFrames"]
                    or source["deviceAdc"] is not None
                    or source["selected"]
                    or source["sources"] != ["sim"] * 16
                ):
                    raise ValueError(f"Unexpected source or event on public frame {i}")
                w = frame["world"]
                status = (
                    "released"
                    if w["uprightPlaced"]
                    else "air"
                    if w["height"] > 1
                    else "touch"
                    if w["opposed"]
                    else "rest"
                )
                expected = [
                    *frame["adc"][6:9],
                    round(frame["target"][3], 4),
                    w["measured"][3],
                    w["height"],
                    round(w["gripForceN"], 2),
                    w["contactCount"],
                    status,
                ]
                if trace["samples"][i] != expected:
                    raise ValueError(f"Replay differs from archived sample {i}")
    return meta["framesSha256"]


def checksums(folder):
    lines = []
    for name in sorted(ASSETS):
        path = folder / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise ValueError(f"Missing local release file {name}")
        with path.open("rb") as stream:
            signature = stream.read(12)
            if (path.suffix == ".exe" and signature[:2] != b"MZ") or (
                path.suffix == ".mp4" and signature[4:8] != b"ftyp"
            ):
                raise ValueError(f"Unexpected file type for {name}")
            stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {name}\n")
    return "".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT / "dist")
    parser.add_argument("--write", action="store_true", help="create the release checksum file")
    args = parser.parse_args()
    verify_glove(args.folder / "MESE-right-hand.zip")
    digest = verify_episode(args.folder / "MESE-synthetic.zip", ROOT / "docs/assets/trace.json")
    print("Verified 1660 synchronized, synthetic-only samples", digest)
    text = checksums(args.folder)
    path = args.folder / SUMS
    if args.write:
        path.write_text(text, encoding="ascii", newline="\n")
    elif text != path.read_text(encoding="ascii"):
        raise ValueError("Release SHA-256 mismatch")
    print(text, end="")


if __name__ == "__main__":
    main()
