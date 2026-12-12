"""Reproduce the two existing decoder → free object benchmark matrices."""

import argparse
import json
import platform
from pathlib import Path

import mujoco as mj
import numpy as np

from .evaluate import physics_runs
from .holdout import SEED
from .holdout import run as holdout_runs
from .physics import CONTROL_HZ, SUBSTEPS


def run():
    nominal = physics_runs()
    holdout = holdout_runs()
    return {
        "backend": {
            "python": platform.python_version(),
            "mujoco": mj.__version__,
            "numpy": np.__version__,
            "controlHz": CONTROL_HZ,
            "solverHz": CONTROL_HZ * SUBSTEPS,
        },
        "source": "synthetic 16-port Hall ADC → decoder → bench servos → free rigid body",
        "nominal": {
            "trials": len(nominal),
            "lifted": sum(int(r["lift"]) for r in nominal),
            "lost": sum(int(r["lost"]) for r in nominal),
            "placed": sum(int(r["placed"]) for r in nominal),
            "uprightPlaced": sum(int(r["upright_placed"]) for r in nominal),
            "rows": nominal,
        },
        "perturbed": {
            "seed": SEED,
            "trials": len(holdout),
            "lifted": sum(int(r["held"]) for r in holdout),
            "lost": sum(int(r["lost"]) for r in holdout),
            "placed": sum(int(r["placed"]) for r in holdout),
            "falseOpen": sum(int(r["false_open"]) for r in holdout),
            "uprightPlaced": sum(int(r["upright_placed"]) for r in holdout),
            "rows": holdout,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence/hand-regression.json"))
    args = parser.parse_args()
    result = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for group in ("nominal", "perturbed"):
        print(group, {k: v for k, v in result[group].items() if k != "rows"})
