"""Known per-link truth with either the fingertip or proximal sensor leading.

The simulator UI, the object, the time offset, and the expected pose are not
inputs to Decoder. Repeat with --first and --count for fresh random cases.
"""

import argparse
import json
from pathlib import Path
from random import Random

import numpy as np

from .decoder import Decoder
from .signals import SignalSource, ramp


def trial(seed):
    rng = Random(12345 + seed)
    hz = rng.choice([55, 100, 200])
    lag = rng.choice([0, -0.05, 0.05, -0.10, 0.10, -0.18, 0.18])
    duration = rng.choice([0.45, 0.7, 1.1])
    peak = rng.choice([0.28, 0.4, 0.5, 0.61, 0.77])
    polarity = rng.choice([-1, 1])
    sigma = rng.uniform(1, 4)
    top = rng.choice([peak, peak, 1.0, 1.0, 1.0, 0.72])
    src = SignalSource(seed=seed)
    src.set_curve(9, 1240, polarity * 335, peak, 0.8)
    decoder = Decoder(src.profile)
    errors, estimates, targets = [], [], []

    def drive(t):
        return top * (ramp(t, 0.3, 0.3 + duration) - ramp(t, 0.85 + duration, 0.9 + duration * 2))

    for i in range(round((1.3 + 2 * duration) * hz)):
        t = i / hz
        adc = [0] * 16
        near, tip = drive(t), drive(t - lag)
        for k, pos in ((7, near), (8, tip)):
            voltage = src.profile.sensors[k].read(pos)
            adc[k] = round(voltage + src.rng.gauss(0, sigma))
        value = decoder.step(t, adc).axes[3]
        expected = 0.52 * near + 0.48 * tip
        estimates.append(value)
        targets.append(expected)
        errors.append(abs(value - expected))
    x = np.array(estimates)
    truth = np.array(targets)
    return {
        "seed": seed,
        "hz": hz,
        "tip_lag_ms": round(lag * 1000),
        "duration_s": duration,
        "peak": peak,
        "sign": polarity,
        "sigma": round(sigma, 3),
        "top": top,
        "mean_pp": round(100 * float(np.mean(errors)), 4),
        "p95_pp": round(100 * float(np.percentile(errors, 95)), 4),
        "max_pp": round(100 * max(errors), 4),
        "max_step_pp": round(100 * float(np.max(np.abs(np.diff(x)))), 4),
        "false_open": int(np.sum((truth > 0.85) & (x < 0.30))),
        "false_close": int(np.sum((truth < 0.15) & (x > 0.70))),
        "overshoot": int(np.sum(x > top + 0.16)),
    }


def summarize(rows):
    return {
        "trials": len(rows),
        "trial_mean_pp": round(float(np.mean([r["mean_pp"] for r in rows])), 3),
        "p95_of_means_pp": round(float(np.percentile([r["mean_pp"] for r in rows], 95)), 3),
        "worst_trial": max(rows, key=lambda r: r["mean_pp"]),
        "worst_frame": max(rows, key=lambda r: r["max_pp"]),
        "means_above_5pp": sum(r["mean_pp"] > 5 for r in rows),
        **{k: sum(r[k] for r in rows) for k in ("false_open", "false_close", "overshoot")},
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--first", type=int, default=1024)
    cli.add_argument("--count", type=int, default=1024)
    cli.add_argument("--out", type=Path, default=Path("evidence/hand-skew.json"))
    cli.add_argument("--include-rows", action="store_true", help="Save all seed results")
    args = cli.parse_args()
    if args.count < 1:
        cli.error("--count must be positive")
    trials = [trial(seed) for seed in range(args.first, args.first + args.count)]
    summary = summarize(trials)
    print(json.dumps(summary))
    report = {"first": args.first, "count": args.count, "summary": summary}
    if args.include_rows:
        report["rows"] = trials
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
