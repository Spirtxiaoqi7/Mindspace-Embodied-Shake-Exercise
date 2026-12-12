"""Sensitivity check with independent fixture and sensor perturbations.

The decoder is calibrated before changing the simulated P09 curve.
"""

import argparse
import json
from pathlib import Path
from random import Random

from ..glove import Glove
from .evaluate import assess_grasp
from .physics import SPECS, World
from .signals import SignalSource

SEED = 1203618


def run():
    rng = Random(SEED)
    rows = []
    for item, spec in SPECS.items():
        for trial in range(20):
            seed = rng.randrange(10**8)
            glove = Glove()
            glove.sim = SignalSource(seed=seed)
            glove.reset()
            source = glove.sim
            source.hz = (55, 100, 200, 200)[trial % 4]
            source.noise = round(rng.uniform(1, 5), 2)
            peak = rng.choice((0.45, 0.475, 0.525, 0.55))
            source.set_curve(9, 1000, 300, peak, 0.8)
            offset = [round(rng.uniform(-0.001, 0.001), 6) for _ in range(2)]
            actual = dict(
                spec,
                at=[
                    spec["at"][0] + offset[0],
                    spec["at"][1] + offset[1],
                    spec["at"][2],
                ],
                mass=round(spec["mass"] * rng.uniform(0.90, 1.10), 6),
            )
            result = assess_grasp(glove, World(item, actual))
            result["held"] = result.pop("lift")
            rows.append(
                {
                    "item": item,
                    "hz": source.hz,
                    "seed": seed,
                    "peak": peak,
                    "adc_sigma": source.noise,
                    "offset_m": offset,
                    "mass_kg": actual["mass"],
                    **result,
                }
            )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Optional per-trial JSON path")
    args = parser.parse_args()
    rows = run()
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(
        "60 perturbed cycles",
        {
            k: sum(r[k] for r in rows)
            for k in ("held", "placed", "upright_placed", "lost", "false_open")
        },
    )
    print("mean error (pp)", round(sum(r["mean_error_pp"] for r in rows) / len(rows), 3))
    print(
        "failed",
        [(r["item"], r["seed"], r["touch_end"]) for r in rows if not r["placed"]],
    )
