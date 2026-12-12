"""Validate a MESE ZIP and derive synchronized model inputs without an active server.

Example:
    python -m examples.dataset session.zip out --views hand side --stride 10
"""

import argparse
import base64
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path


def encoded(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        + b"\n"
    )


def validate(archive):
    meta = json.loads(archive.read("manifest.json"))
    if meta["schema"] != "mese.episode/1" or not meta.get("complete"):
        raise ValueError("Expected a complete mese.episode/1 episode")
    count = samples = 0
    digest = hashlib.sha256()
    previous = None
    with archive.open("frames.jsonl") as stream:
        for line in stream:
            digest.update(line)
            f = json.loads(line)
            if f["run"] != meta["run"] or (previous is not None and f["seq"] != previous + 1):
                raise ValueError(f"Different run or broken frame sequence at {count}")
            if len(f["input"]["sources"]) != 16 or len(f["adc"]) != 16 or len(f["target"]) != 6:
                raise ValueError(f"Invalid frame dimensions at {count}")
            previous = f["seq"]
            count += 1
            samples += len(f["input"].get("deviceFrames", ()))
    if (
        count != meta["n"]
        or samples != meta.get("deviceSamples", 0)
        or digest.hexdigest() != meta["framesSha256"]
    ):
        raise ValueError("Episode count or SHA-256 mismatch")
    if count == 0:
        raise ValueError("No complete frames")
    return meta


def derive(f, i):
    # These are aligned observations and applied targets, not future labels.
    return {
        "i": i,
        "seq": f["seq"],
        "epoch": f["epoch"],
        "cycle": f["cycle"],
        "simUs": f["simUs"],
        "hostUs": f["hostUs"],
        "elapsed": f["elapsed"],
        "state": {
            "bodyRad": f["body"]["q"],
            "handOnBody": f["body"]["hand"],
            "handOnBench": f["world"]["measured"],
            "wearer": f["wearer"],
            "lift": f["world"]["lift"],
            "objectPose": f["world"]["poses"][-1],
        },
        "sensors": {
            "adc": f["adc"],
            "roles": f["roles"],
            "sources": f["input"]["sources"],
            "quality": f["quality"],
            "external": f["sensors"],
        },
        "target": {"bodyRad": f["body"]["target"], "hand": f["target"], "lift": f["lift"]},
        "contact": {"body": f["body"]["contacts"], "bench": f["world"]["contactPoints"]},
        "result": {
            k: f["world"][k]
            for k in ("opposed", "lost", "placed", "uprightPlaced", "height", "targetErrorMm")
        },
        "leases": f["leases"],
    }


def export(source, output, views=(), stride=10, limit=None):
    if stride < 1 or (limit is not None and limit < 1):
        raise ValueError("stride and limit must be positive")
    if len(set(views)) != len(views) or not set(views) <= set(("body", "hand", "wrist", "side")):
        raise ValueError("Specify each supported camera at most once")
    output = Path(output)
    if output.exists():
        raise FileExistsError("Choose a new directory so prior data is preserved")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive, tempfile.TemporaryDirectory(dir=output.parent) as temp:
        meta = validate(archive)
        cam = None
        if views:
            import mujoco

            from mese import __version__
            from mese.camera import Camera

            if meta["mujoco"] != mujoco.__version__ or meta["version"] != __version__:
                raise ValueError("Use the recorded MESE and MuJoCo versions to re-render images")
            cam = Camera()
        root = Path(temp) / "samples"
        root.mkdir()
        for v in views:
            (root / v).mkdir()
        manifest = {
            "schema": "mese.samples/1",
            "episode": meta["id"],
            "task": meta["task"],
            "sourceSha256": meta["framesSha256"],
            "controlHz": meta["hz"],
            "stride": stride,
            "item": meta["item"],
            "condition": meta.get("condition", "nominal"),
            "axes": meta["axes"],
            "roles": meta["roles"],
            "joints": [j["name"] for j in meta["body"]["joints"]],
            "cameras": {},
            "n": 0,
        }
        digest = hashlib.sha256()
        try:
            with (
                archive.open("frames.jsonl") as lines,
                (root / "samples.jsonl").open("wb") as stream,
            ):
                for i, line in enumerate(lines):
                    if i % stride:
                        continue
                    f = json.loads(line)
                    sample = derive(f, i)
                    sample["images"] = {}
                    for v in views:
                        packet = cam.pool.submit(cam.pair, f, v).result()
                        files = {}
                        for field, prefix in (("rgbPng", "rgb"), ("depthMmPng", "depth_mm")):
                            blob = base64.b64decode(packet.pop(field), validate=True)
                            name = f"{v}/{i:07d}_{prefix}.png"
                            (root / name).write_bytes(blob)
                            files[prefix] = {
                                "file": name,
                                "sha256": hashlib.sha256(blob).hexdigest(),
                            }
                        sample["images"][v] = files
                        manifest["cameras"][v] = packet
                    row = encoded(sample)
                    digest.update(row)
                    stream.write(row)
                    manifest["n"] += 1
                    if manifest["n"] == limit:
                        break
        finally:
            if cam is not None:
                cam.close()
        manifest["samplesSha256"] = digest.hexdigest()
        (root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        root.rename(output)
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--views", nargs="*", choices=["hand", "side", "body", "wrist"], default=[])
    parser.add_argument("--stride", type=int, default=10)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    m = export(**vars(args))
    print(f"{m['n']} synchronized samples, {len(m['cameras'])} views to {args.output}")


if __name__ == "__main__":
    main()
