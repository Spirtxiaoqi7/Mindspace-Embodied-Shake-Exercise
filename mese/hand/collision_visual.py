"""Measure rendered Three.js object and hand distances to transmitted contacts.

Run from the repository root with Node 24 and the Python runtime dependencies.
The Node inspector builds the actual scene graph without creating a GPU context.
"""

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

from .collision import TOUCH_N
from .physics import CONTROL_HZ, LINKS, SPECS, World
from .signals import PERIODS, stimulus

ROOT = Path(__file__).resolve().parents[2]
STRIDE = 20


def samples():
    for item in SPECS:
        w = World(item)
        for i in range(round(PERIODS["grasp"] * CONTROL_HZ) - 1):
            w.step(*stimulus("grasp", i / CONTROL_HZ))
            if i % STRIDE == 0:
                yield w.snapshot()


def _distances(points):
    values = np.percentile(points, [50, 95, 100])
    return {
        "samples": len(points),
        "median": round(float(values[0]), 6),
        "p95": round(float(values[1]), 6),
        "max": round(float(values[2]), 6),
    }


def run():
    data = {
        "cfg": {"specs": SPECS, "links": list(LINKS)},
        "frames": list(samples()),
        "threshold": TOUCH_N,
    }
    proc = subprocess.run(
        ["node", "tools/audit_hand_render.mjs"],
        cwd=ROOT,
        input=json.dumps(data, allow_nan=False).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=120,
    )
    result = json.loads(proc.stdout)
    result["controlHz"] = CONTROL_HZ
    result["sampleHz"] = CONTROL_HZ / STRIDE
    for name, row in result["cases"].items():
        size = SPECS[name]["size"]
        nominal = [size[0], size[0], size[-1]] if len(size) < 3 else size
        row["nominalSizeMm"] = [round(x * 2000, 3) for x in nominal]
        row["sizeWithDecorationMm"] = [round(x, 6) for x in row["sizeWithDecorationMm"]]
        for key in ("handDistancesMm", "objectDistancesMm"):
            row[key] = _distances(row[key])
        extent_error = np.subtract(row["sizeWithDecorationMm"], row["nominalSizeMm"])
        row["maxExtentErrorMm"] = round(float(np.max(np.abs(extent_error))), 6)
        if row["maxExtentErrorMm"] > 0.05:
            raise ValueError(f"{name} display extent deviates by more than 0.05 mm")
        if row["objectDistancesMm"]["max"] > 0.25:
            raise ValueError(f"{name} contact marker is over 0.25 mm from the object")
        if row["handDistancesMm"]["max"] > 1.25:
            raise ValueError(f"{name} contact marker is over 1.25 mm from the hand")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence/hand-render.json"))
    args = parser.parse_args()
    result = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
