"""Run deterministic interface probes without opening serial hardware.

The optional local capture has frames and arrival_s arrays. The JSON report
only includes aggregate timing, connector numbers and diagnostic counts.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from itertools import pairwise
from pathlib import Path
from statistics import mean

from ..hand.calibration import empty_profile, fit_sweep, simulation_profile
from ..hand.decoder import Decoder
from ..hand.wire import Frame
from .fixture import CURVES, PATTERNS, Fixture
from .hub import HybridHub
from .profiles import Sweep
from .qualification import Qualifier
from .transport import Batch, Endpoint


def fixture_case(pattern):
    profile = simulation_profile()
    raw = tuple(round(s.read(0.08)) for s in profile.sensors)
    sim = Decoder(profile).step(0, raw)
    tick = 0
    hub = HybridHub(discover=False, clock=lambda: tick / 200)
    # No call to start. The serial worker is never scheduled.
    hub.command({"op": "demo", "pattern": pattern})
    case = {"pattern": pattern, "firstPromptMs": None, "offer": [], "activeBeforeConsent": []}
    segment = []
    for tick in range(781 if pattern == "middle" else 321):
        mixed = hub.mix(sim, profile)
        if tick <= 240:
            state = hub.snapshot()
            if state["prompt"] and case["firstPromptMs"] is None:
                case["firstPromptMs"] = tick * 5
            if state["active"] or mixed.raw != sim.raw:
                raise RuntimeError("An input bypassed the consent step")
            if tick == 240 and state["prompt"]:
                case["offer"] = state["prompt"]["ports"]
                hub.command({"op": "accept", "id": state["prompt"]["id"]})
        if tick == 320:
            state = hub.snapshot()
            case.update(
                active=state["active"],
                pendingCalibration=state["awaiting"],
                problem=state["problem"],
                paired=state["pairs"],
                sourceFrames=state["frames"],
                deviceHz=state["hz"],
            )
        if pattern == "middle" and 640 <= tick <= 752 and tick % 2 == 0:
            provenance = hub.provenance()
            if provenance["axisSources"][3] != "demo" or 9 not in provenance["active"]:
                raise RuntimeError("The measurement dropped out during the return segment")
            amplitude = abs(mixed.raw[8] - CURVES.sensors[8].values[0])
            segment.append((amplitude, mixed.axes[3]))
    if segment:
        poses = [p for _, p in segment]
        case["postPeak"] = {
            "samples": len(segment),
            "windowMs": [3200, 3760],
            "p09DistanceFromRestAdc": [segment[0][0], segment[-1][0]],
            "normalizedMiddleFlexion": [round(poses[0], 4), round(poses[-1], 4)],
            "largestBackwardStep": round(max(0, max(a - b for a, b in pairwise(poses))), 4),
        }
    return case


def offer_case(pattern):
    """Run the serial prompt path on a synthetic 54 Hz stream with no I/O."""

    class Input:
        def configure(self, mode, port):
            pass

        def poll(self):
            frames = ()
            seq = tick * 54 // 200
            if not tick or seq != (tick - 1) * 54 // 200:
                # Each 1.2 s cycle has 870 ms high, 150 ms partial and
                # 180 ms empty, unless a channel is explicitly kept steady.
                phase = tick % 240
                row = [0] * 16
                if phase < 174 or pattern == "steady":
                    row[1:3] = [1250, 1560]
                if phase < 204 or pattern != "intermittent":
                    row[4] = 1660
                frames = (Frame(seq / 54, tuple(row), seq, tick / 200),)
            return Batch(
                endpoint=Endpoint("fixture", "fixture", "fixture"), fmt="ASCII", frames=frames
            )

    profile = simulation_profile()
    sim = Decoder(profile).step(0, tuple(round(s.read(0.1)) for s in profile.sensors))
    tick = 0
    hub = HybridHub(transport=Input(), clock=lambda: tick / 200)
    shown = {}
    candidates = set()
    for tick in range(1440):
        hub.mix(sim, profile)
        snapshot = hub.snapshot()
        candidates.update(snapshot["available"])
        message = snapshot["prompt"]
        if message:
            shown.setdefault(message["id"], {"atMs": tick * 5, "ports": message["ports"]})
    return {
        "pattern": pattern,
        "everElectricallyQualified": sorted(candidates),
        "prompts": list(shown.values()),
    }


def calibration_summary():
    """Measure calibration bias due to the initial movement into position."""
    starts = range(120, 400, 7)
    baseline, settled, peaks = [], [], []
    for start in starts:
        fixture = Fixture(0, "raw")
        observed = Qualifier()
        capture = Sweep(empty_profile(), {8, 9}, False)
        for i in range(start - 100, start + 320):
            if i == start:
                fixture.sweep = i / 100
            for frame in fixture.poll(i / 100).frames:
                valid = observed.push(frame.t, frame.adc)
                if i >= start:
                    capture.push(frame, valid)
        original = fit_sweep(capture.frames, empty_profile())
        fitted, ports = capture.finish()
        if ports != [8, 9]:
            raise RuntimeError("The synthetic sweep lost a flexion channel")
        peaks.append(fitted.sensors[8].peak)
        for p in (8, 9):
            target = CURVES.sensors[p - 1].values
            for profile, errors in ((original, baseline), (fitted, settled)):
                errors.extend(
                    abs(x - y) for x, y in zip(target, profile.sensors[p - 1].values, strict=True)
                )
    return {
        "scope": "synthetic fit against known forward curves, no physical accuracy estimate",
        "startPhaseSweepCount": len(starts),
        "framesPerSweep": 320,
        "ports": [8, 9],
        "untrimmedMeanAbsoluteAdcError": round(mean(baseline), 3),
        "fittedMeanAbsoluteAdcError": round(mean(settled), 3),
        "knownPeakIndex": CURVES.sensors[8].peak,
        "fittedPeakIndexRange": [min(peaks), max(peaks)],
    }


def capture_summary(record):
    q = Qualifier()
    pairs = Counter()
    bounce = Counter()
    ever_valid = set()
    eligible_frames = 0
    samples = record["frames"]
    timepoints = record["arrival_s"]
    if len(samples) < 2 or timepoints[-1] <= timepoints[0]:
        raise ValueError("A capture needs at least two distinct arrival times")
    prior = float("-inf")
    for t, row in zip(timepoints, samples, strict=True):
        if not math.isfinite(t) or t < prior:
            raise ValueError("Expected monotonically increasing arrival times in seconds")
        if len(row) != 16 or any(type(x) is not int or not 0 <= x <= 4095 for x in row):
            raise ValueError("Expected sixteen unsigned 12-bit ADC fields")
        ready = q.push(t, tuple(row))
        prior = t
        eligible_frames += bool(ready)
        ever_valid.update(ready)
        bounce.update(i + 1 for i, status in enumerate(q.status) if status == "bounce")
        pairs.update(tuple(pair) for pair in q.pairs)
    duration = timepoints[-1] - timepoints[0]
    return {
        "scope": "aggregate diagnostics only, no sensor ground truth",
        "frames": len(samples),
        "durationSeconds": round(duration, 3),
        "hostHz": round((len(samples) - 1) / duration, 3),
        "anyQualifiedFrames": eligible_frames,
        "everQualifiedPorts": sorted(ever_valid),
        "bounceFrameCounts": [{"port": p, "count": n} for p, n in sorted(bounce.items())],
        "pairFrameCounts": [{"ports": list(p), "count": n} for p, n in sorted(pairs.items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help="Optional, local legacy ADC recording")
    parser.add_argument("--output", type=Path, help="Write the summary to a UTF-8 JSON file")
    args = parser.parse_args()
    report = {
        "schema": "mese.hardware.audit.v1",
        "simulationTickHz": 200,
        "virtualDeviceHz": 100,
        "syntheticCases": [fixture_case(p) for p in PATTERNS],
        "calibrationFixture": calibration_summary(),
        "syntheticSerialOffers": {
            "rateHz": 54,
            "durationSeconds": 7.2,
            "cases": [offer_case(pattern) for pattern in ("steady", "intermittent", "oneSteady")],
        },
    }
    if args.capture:
        report["offlineCapture"] = capture_summary(json.loads(args.capture.read_bytes()))
    result = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
