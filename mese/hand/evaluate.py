"""Reproducible offline evaluation. No serial port or robot access.
The hidden-response generator uses its own ADC equations. Physics regression
uses the application's Glove clock and runs without UI, hardware or recordings.
"""

import argparse
import itertools
import json
import math
import platform
from collections import Counter
from pathlib import Path
from random import Random

import mujoco
import numpy as np

from ..glove import Glove
from .calibration import clamp, empty_profile, fit_sweep
from .decoder import Decoder
from .physics import CONTROL_HZ, SPECS, World
from .signals import PERIODS, SignalSource


def metrics(errors):
    a = 100 * np.abs(errors)
    return {
        "mean_pp": round(float(a.mean()), 3),
        "p95_pp": round(float(np.percentile(a, 95)), 3),
        "max_pp": round(float(a.max()), 3),
    }


def hidden(t, peak, sign, rng, sigma, drift=0.0):
    # Independent magnet response, not the lab's generator. The two
    # transducers do not share the same transfer function.
    primary = 1130 + 455 * (0.84 * t + 0.16 * t * t)
    p = peak + drift
    if t <= p:
        amp = 1 - ((p - t) / p) ** 1.85
    else:
        amp = 1 - 0.86 * ((t - p) / (1 - p)) ** 1.95
    tip = 1475 + sign * 349 * amp
    row = [0] * 16
    row[7] = round(primary + rng.gauss(0, sigma))
    row[8] = round(tip + rng.gauss(0, sigma))
    return row


def independent_test():
    errors, baseline, half_errors = [], [], []
    outcomes = Counter()
    n = 0
    count = 0
    for peak in (0.28, 0.4, 0.5, 0.61, 0.77):
        for sign in (-1, 1):
            for seed in range(4):
                rng = Random(170 + seed)
                cal = [hidden(clamp((i - 39) / 220), peak, sign, rng, 2) for i in range(300)]
                profile = fit_sweep(cal, empty_profile())
                if profile.sensors[8].peak is None:
                    outcomes["missed_peaks"] += 1
                for drift in (-0.03, 0.03):
                    for mode in ("full", "turn"):
                        d = Decoder(profile)
                        count += 1
                        top = 1 if mode == "full" else peak + drift
                        for i in range(300):
                            q = top * clamp(min((i - 20) / 92, (264 - i) / 93))
                            raw = hidden(q, peak, sign, rng, 3.8, drift)
                            estimate = d.step(i / 100, raw)
                            value = estimate.axes[3]
                            simple = clamp(sign * (raw[8] - 1475) / 349)
                            if mode == "full":
                                errors.append(value - q)
                                baseline.append(simple - q)
                                if q > 0.85:
                                    n += 1
                                    outcomes["false_open_fused"] += int(value < 0.30)
                                    outcomes["false_open_simple"] += int(simple < 0.30)
                            else:
                                half_errors.append(value - q)
                                outcomes["false_close_turn"] += int(value > top + 0.16)
    return {
        "trials": count,
        "full": metrics(errors),
        "partial": metrics(half_errors),
        "one_channel_linear": metrics(baseline),
        "held_frames": n,
        "missed_peaks": outcomes["missed_peaks"],
        "false_open": outcomes["false_open_fused"],
        "simple_false_open": outcomes["false_open_simple"],
        "false_close_turn": outcomes["false_close_turn"],
    }


def bandwidth(hz):
    # Compare against a 1 ms truth grid, including BETWEEN arrivals.
    # A comparison sampled only at the retained instants hides missed motion.
    s = SignalSource(seed=213)
    d = Decoder(s.profile)
    truth, held = [], []
    previous = -1
    for i in range(3500):
        q = sum(
            0.5 - 0.5 * math.cos(2 * math.pi * clamp((i - a) / 276.0))
            for a in range(155, 3100, 440)
        )
        truth.append(q)
        count = i * hz // 1000
        if count != previous:
            previous = count
            s.dials[3] = q
            e = d.step(i * 0.001, s.sample())
        held.append(e.axes[3])
    return dict(
        hz=hz,
        frames=d.n,
        **metrics(np.array(held) - truth),
        closes=sum(int(a < 0.9 <= b) for a, b in itertools.pairwise(held)),
    )


def assess_grasp(glove, world):
    """Run one synthetic cycle with the same sample-and-hold clock as MESE."""
    error = 0.0
    samples = false_open = 0
    ticks = round(PERIODS["grasp"] * CONTROL_HZ / glove.sim.speed) - 1
    for _ in range(ticks):
        previous = glove.decoder.n
        if glove.advance():
            raise RuntimeError("Unexpected cycle reset before the last sample")
        world.step(glove.estimate.axes, glove.sim.lift)
        if glove.decoder.n == previous:
            continue
        reference, estimate = glove.sim.dials[3], glove.estimate.axes[3]
        error += abs(estimate - reference)
        samples += 1
        false_open += int(reference > 0.85 and estimate < 0.30)
    snap = world.snapshot()
    return {
        "samples": samples,
        "mean_error_pp": round(100 * error / samples, 3),
        "false_open": false_open,
        "lift": snap["lifted"],
        "lost": snap["lost"],
        "placed": snap["placed"],
        "upright_placed": snap["uprightPlaced"],
        "tilt_deg": snap["tiltDeg"],
        "target_error_mm": snap["targetErrorMm"],
        "high_mm": snap["highest"],
        "touch_end": snap["contact"],
    }


def physics_runs():
    rows = []
    for item, hz, speed in itertools.product(SPECS, (10, 25, 55, 100, 200), (0.5, 1.0, 1.5, 2.0)):
        glove = Glove()
        glove.settings({"hz": hz, "speed": speed})
        result = assess_grasp(glove, World(item))
        rows.append({"item": item, "hz": hz, "speed": speed, **result})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence/hand-decoder.json"))
    parser.add_argument(
        "--physics", action="store_true", help="Also evaluate 60 synthetic grasp cycles"
    )
    args = parser.parse_args()
    report = {
        "python": platform.python_version(),
        "mujoco": mujoco.__version__,
        "independent": independent_test(),
        "rate": [bandwidth(hz) for hz in (6, 10, 25, 55, 100, 200)],
    }
    print(json.dumps(report, indent=2), flush=True)
    if args.physics:
        report["physics"] = physics_runs()
        print(
            {
                k: sum(r[k] for r in report["physics"])
                for k in ("lift", "placed", "upright_placed", "lost")
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
