"""Create the public synthetic episode and matching research-page preview.

Run from repository root with python -m tools.build_trace
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from examples.dataset import validate
from mese.camera import Camera
from mese.runtime import Runtime

ROOT = Path(__file__).resolve().parents[1]


def synthetic(directory, destination):
    r = Runtime(directory, discover=False)
    try:
        # Advance the real application pipeline offline on a 5 ms logical clock.
        r.record("Round can · synthetic Hall inputs · nominal bench", single=True)
        for _ in range(1659):
            r.step()
        writer = r.recorder
        assert writer.closed.is_set()
        writer.thread.join(20)
        if writer.thread.is_alive() or writer.error:
            raise RuntimeError(writer.error or "writer did not close")
        r.archive.export(writer.id, destination)
    finally:
        r.close()


def preview(zip_path, folder):
    with zipfile.ZipFile(zip_path) as z:
        m = validate(z)
        assert m["sources"] == ["sim"] and not m["sensorInputs"] and not m["deviceSamples"]
        assert m["uprightPlaced"] and m["n"] == 1660 and m["item"] == "can"
        data = {
            "sampleHz": m["hz"],
            "videoHz": 20,
            "frameHash": m["framesSha256"],
            "columns": [
                "P07",
                "P08",
                "P09",
                "middleTarget",
                "middleMeasured",
                "heightMm",
                "gripN",
                "contactCount",
                "status",
            ],
            "samples": [],
        }
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            from imageio_ffmpeg import get_ffmpeg_exe

            ffmpeg = get_ffmpeg_exe()
        cmd = [
            ffmpeg,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-r",
            "20",
            "-i",
            "pipe:0",
            "-an",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-g",
            "5",
            "-crf",
            "15",
            "-movflags",
            "+faststart",
            str(folder / "bench.mp4"),
        ]
        camera = Camera()
        try:
            with (
                subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder,
                z.open("frames.jsonl") as stream,
            ):
                for i, line in enumerate(stream):
                    f = json.loads(line)
                    w = f["world"]
                    assert f["input"]["mode"] == "off" and not f["observations"] and not f["leases"]
                    status = (
                        "released"
                        if w["uprightPlaced"]
                        else "air"
                        if w["height"] > 1
                        else "touch"
                        if w["opposed"]
                        else "rest"
                    )
                    data["samples"].append(
                        [
                            *f["adc"][6:9],
                            round(f["target"][3], 4),
                            w["measured"][3],
                            w["height"],
                            round(w["gripForceN"], 2),
                            w["contactCount"],
                            status,
                        ]
                    )
                    if i % 10 == 0:
                        image = camera.pool.submit(camera.render, f, "hand").result()
                        encoder.stdin.write(image)
                        if i == 740:
                            (folder / "bench.png").write_bytes(image)
                encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError("video encode failed")
        finally:
            camera.close()
    out = folder / "trace.json"
    out.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(
        "Synthetic cycle",
        len(data["samples"]),
        "frames · peak height",
        max(r[5] for r in data["samples"]),
        "mm",
    )
    print("Episode SHA-256", hashlib.sha256(zip_path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs/assets")
    parser.add_argument("--episode", type=Path, default=ROOT / "dist/MESE-synthetic.zip")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.episode.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="MESE-synthetic-") as tmp:
        synthetic(tmp, args.episode)
    preview(args.episode, args.out)


if __name__ == "__main__":
    main()
