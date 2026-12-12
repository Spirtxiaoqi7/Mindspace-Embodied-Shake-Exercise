"""Reproducible free-body grasp, negative control and sensitivity experiments.

Commands are six normalized servo requests. This isolates mechanics from the
Hall decoder, which is covered independently by collision_regression.
"""

import argparse
import json
from pathlib import Path

import mujoco as mj
import numpy as np

from .collision import POINT_LIMIT, TOUCH_N
from .physics import (
    BENCH_CASES,
    CONTROL_HZ,
    LIFT,
    RATED_RAD_S,
    SPECS,
    SUBSTEPS,
    TIP_MARGIN,
    World,
    bench_world,
)
from .signals import PERIODS, stimulus

DROP_TICK = round(3.70 * CONTROL_HZ)
CASES = (
    "nominal",
    "open",
    "empty",
    "thumb-only",
    "open-in-air",
    "rated-slew",
    "half-torque",
    "rated-slew-fast",
    "lateral-offset",
)


def fixture(item, case):
    preset = "rated-slew" if case == "rated-slew-fast" else case
    w = bench_world(item, preset if preset in BENCH_CASES else "nominal")
    if case == "empty":
        w.d.qpos[-7] = 0.2
    return w


def commands(case, tick):
    speed = 2 if case == "rated-slew-fast" else 1
    axes, lift = stimulus("grasp", tick / CONTROL_HZ * speed)
    if case == "open":
        axes = [0.0] * 6
    elif case == "thumb-only":
        axes[2:] = [0.0] * 4
    elif case == "open-in-air" and tick >= DROP_TICK:
        axes, lift = [0.0] * 6, 1.0
    return axes, lift


def _joint_errors(w):
    # Exclude the fixture slide and object free joint. Infer mimic pairs
    # directly from the compiled model to avoid relying on joint order.
    hinges = np.flatnonzero(w.m.jnt_type == mj.mjtJoint.mjJNT_HINGE)
    ranges = w.m.jnt_range[hinges]
    q = w.d.qpos[w.m.jnt_qposadr[hinges]]
    limit = max(0.0, np.max(ranges[:, 0] - q), np.max(q - ranges[:, 1]))
    a = w.d.qpos[w.m.jnt_qposadr[w.m.eq_obj1id]]
    b = w.d.qpos[w.m.jnt_qposadr[w.m.eq_obj2id]]
    residual = np.max(np.abs(a - (w.m.eq_data[:, 0] + w.m.eq_data[:, 1] * b)))
    return limit, residual


def trial(item, case):
    w = fixture(item, case)
    dt = 1 / CONTROL_HZ
    duration = PERIODS["grasp"] / (2 if case == "rated-slew-fast" else 1)
    ticks = round(duration * CONTROL_HZ) - 1
    max_forces = dict.fromkeys(w.contacts.totals, 0.0)
    max_depth = dict.fromkeys(w.contacts.totals, 0.0)
    limit = mimic = free_error = 0.0
    first = {}
    free_ticks = weak = samples = max_contacts = 0
    missed_impulses = 0
    any_item_contact = False

    def observe(model, data):
        nonlocal any_item_contact
        any_item_contact |= any(
            a in w.item_geoms or b in w.item_geoms for a, b in data.contact.geom
        )

    prev_air = False
    last_vz = 0.0
    for i in range(ticks):
        any_item_contact = False
        hook = observe if case == "open-in-air" and i >= DROP_TICK else None
        w.step(*commands(case, i), on_substep=hook)
        peak_limit, peak_mimic = _joint_errors(w)
        limit = max(limit, peak_limit)
        mimic = max(mimic, peak_mimic)
        for kind, force in w.contacts.totals.items():
            max_forces[kind] = max(force, max_forces[kind])
        for ix, kind, force, *_ in w.contacts.points:
            max_depth[kind] = max(max_depth[kind], -1000 * w.d.contact[ix].dist)
            if kind == "grip":
                samples += 1
                weak += int(force < TOUCH_N)
        max_contacts = max(max_contacts, len(w.contacts.points))
        for tag, state in (
            ("opposed", w.opposed),
            ("lifted", w.ever_lifted),
            ("lost", w.lost),
            ("placed", w.placed),
        ):
            if state:
                first.setdefault(tag, round((i + 1) * dt, 3))
        # Verify force-free flight via finite differences after release.
        # Report only interior samples of a clear airborne interval.
        air = (
            case == "open-in-air"
            and i > DROP_TICK
            and w.height > 0.005
            and not any(p[1] in ("grip", "support") for p in w.contacts.points)
        )
        vz = w.d.qvel[-4]
        if air and prev_air and any_item_contact:
            missed_impulses += 1
        if air and prev_air and not any_item_contact:
            acc = (vz - last_vz) / dt
            free_error = max(free_error, abs(acc - w.m.opt.gravity[2]))
            free_ticks += 1
        prev_air, last_vz = air, vz

    snapshot = w.snapshot()
    return {
        "item": item,
        "case": case,
        "ticks": ticks,
        "maxContacts": max_contacts,
        "peakNormalSumN": {k: round(float(v), 6) for k, v in max_forces.items()},
        "peakPenetrationMm": {k: round(float(v), 5) for k, v in max_depth.items()},
        "gripPoints": samples,
        "belowTouchThreshold": weak,
        "maxHingeLimitOvershootRad": round(float(limit), 7),
        "maxMimicResidualRad": round(float(mimic), 7),
        "firstSeconds": first,
        "freeFlightDifferences": free_ticks,
        "interFrameContactIntervals": missed_impulses,
        "maxFreeFlightGravityErrorMps2": float(free_error) if free_ticks else None,
        "highestMm": round(float(w.highest) * 1000, 3),
        "finalXYmm": (w.d.xpos[w.object_body, :2] * 1000).round(3).tolist(),
        "finalTiltCos": round(float(w.d.xmat[w.object_body, 8]), 5),
        "finalTiltDeg": snapshot["tiltDeg"],
        "uprightPlaced": snapshot["uprightPlaced"],
        "targetErrorMm": snapshot["targetErrorMm"],
        "lifted": bool(w.ever_lifted),
        "lost": bool(w.lost),
        "placed": bool(w.placed),
        "finalOnTable": bool(w.on_table),
        "finalContact": sorted(w.touch),
    }


def bench_probe():
    """Lower fixture just past the pinky to verify actual hand/plane contact.

    Deliberately overlapping the floor at t=0 would measure correction impulses
    rather than touch. Start on the raised slide and command normal descent.
    """
    spec = dict(SPECS["ball"], at=[0.20, 0.096, 0.039])
    w = World("ball", custom=spec)
    w.request = w.d.qpos[0] = w.d.ctrl[0] = LIFT
    loads = []
    peak = 0.0
    links = set()
    for _ in range(CONTROL_HZ * 2):
        w.step([0.0] * 6, 0.0)
        loads.append(w.contacts.totals["bench"])
        for ix, kind, force, a, b in w.contacts.points:
            if kind != "bench" or force < TOUCH_N:
                continue
            geom = b if a == w.bench else a
            links.add(w.m.geom(geom).name)
            peak = max(peak, -w.d.contact[ix].dist * 1000)
    return {
        "contactGeoms": sorted(links),
        "peakHandBenchN": round(max(loads), 6),
        "restHandBenchN": round(loads[-1], 6),
        "peakHandBenchDepthMm": round(float(peak), 5),
        "opposed": bool(w.opposed),
        "objectLifted": bool(w.ever_lifted),
    }


def abrupt_close(rated_slew=False):
    """Step input to the bench servo limiter, with no grasp object in reach."""
    w = World("can", rated_slew=rated_slew)
    w.d.qpos[-7] = 0.2
    depths = []
    peak = 0.0
    for _ in range(500):
        w.step([1.0] * 6)
        d = max(
            [-w.d.contact[ix].dist for ix, k, *_ in w.contacts.points if k == "self"],
            default=0.0,
        )
        depths.append(max(0.0, d * 1000))
        peak = max(peak, w.contacts.totals["self"])
    return {
        "frames": len(depths),
        "peakSelfForceN": round(float(peak), 5),
        "peakSelfDepthMm": round(float(max(depths)), 5),
        "framesWithHullOverlap": int(np.count_nonzero(depths)),
        "placed": bool(w.placed),
    }


def run():
    return {
        "mujoco": mj.__version__,
        "source": "Direct six-axis bench servo commands without the Hall decoder",
        "controlHz": CONTROL_HZ,
        "solverHz": CONTROL_HZ * SUBSTEPS,
        "tipPairMarginMm": TIP_MARGIN * 1000,
        "touchN": TOUCH_N,
        "visualPointBudget": POINT_LIMIT,
        "ratedSlewRadSec": list(RATED_RAD_S),
        "benchProbe": bench_probe(),
        "abruptClose": abrupt_close(),
        "ratedAbruptClose": abrupt_close(rated_slew=True),
        "trials": [trial(item, case) for case in CASES for item in SPECS],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence/hand-contact.json"))
    args = parser.parse_args()
    result = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(result["benchProbe"])
    print(result["abruptClose"])
    print(result["ratedAbruptClose"])
    for row in result["trials"]:
        print(row["case"], row["item"], row["firstSeconds"], row["highestMm"])
