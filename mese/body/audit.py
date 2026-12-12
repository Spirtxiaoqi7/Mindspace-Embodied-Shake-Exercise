"""Reproducible CPU checks of CAD envelopes, contact response and control limits."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import mujoco as mj
import numpy as np

from ..hand.physics import BASE, MODEL
from .model import ASSETS, MOUNT_POS, MOUNT_QUAT, STEP, WRIST
from .world import BodyWorld

OPEN = (0.0,) * 6
SHOULDER = "right_shoulder_pitch_joint"


def _rotation(quaternion):
    matrix = np.empty(9)
    mj.mju_quat2Mat(matrix, np.array(quaternion, dtype=float))
    return matrix.reshape(3, 3)


def _surface(buffer, part):
    offset, n = part.get("offset", 0), part["vertices"]
    xyz = np.frombuffer(buffer, "<f4", n * 3, offset).reshape(-1, 3)
    faces = np.frombuffer(buffer, "<u4", part["triangles"] * 3, offset + xyz.nbytes).reshape(-1, 3)
    if not np.isfinite(xyz).all() or faces.max() >= n:
        raise ValueError("Invalid visual mesh")
    return xyz, faces


def _directions():
    """Axes plus a deterministic Fibonacci grid of unit support directions."""
    i = np.arange(64) + 0.5
    azimuth = np.pi * (3 - np.sqrt(5)) * i
    z = 1 - i / 32
    r = np.sqrt(1 - z * z)
    points = np.column_stack((r * np.cos(azimuth), r * np.sin(azimuth), z))
    return np.vstack((points, np.eye(3), -np.eye(3))).T


def _supports(xyz, directions):
    # Bound temporary matrix size on small machines.
    return np.maximum.reduce(
        [(xyz[i : i + 1024] @ directions).max(axis=0) for i in range(0, len(xyz), 1024)]
    )


def mesh_fit(world):
    """Compare rendered and solver support functions in the same world frame."""
    m, d = world.m, world.d
    mj.mj_forward(m, d)
    data = (ASSETS / "g1.mesh").read_bytes()
    parts = json.loads((ASSETS / "visual.json").read_text())["parts"]
    directions = _directions()
    errors, rendered, floor, top = {}, set(), [], []
    for part in parts:
        name, link = part["name"], part["link"]
        vertices, _ = _surface(data, part)
        body, geom = d.body(link), d.geom(name)
        local = vertices @ _rotation(part["quat"]).T + part["pos"]
        view = local @ body.xmat.reshape(3, 3).T + body.xpos
        rendered.add(link)
        if name.endswith("_ankle_roll_link"):
            floor.append(view[:, 2].min())
        top.append(view[:, 2].max())
        # MuJoCo recenters every compiled mesh and changes its principal axes.
        # Apply its actual geom transform before comparing with the renderer.
        idx = m.geom_dataid[m.geom(name).id]
        start, count = m.mesh_vertadr[idx], m.mesh_vertnum[idx]
        configured = m.mesh_vert[start : start + count] @ geom.xmat.reshape(3, 3).T + geom.xpos
        error = np.abs(_supports(view, directions) - _supports(configured, directions))
        errors[name] = float(error.max() * 1000)
    hand = json.loads((MODEL / "meshes.json").read_text())
    for name in hand["links"]:
        rendered.add(name)
    return {
        "g1_surfaces": len(parts),
        "g1_triangles": sum(i["triangles"] for i in parts),
        "o6_links": len(hand["links"]),
        "rendered_links": len(rendered),
        "unrendered_links": sorted(set(world.spec()["links"]) - rendered),
        "directions_per_surface": directions.shape[1],
        "max_support_error_mm": round(max(errors.values()), 8),
        "worst_surface": max(errors, key=errors.get),
        "sole_minimum_z_mm": [round(float(z * 1000), 6) for z in floor],
        "head_top_z_m": round(float(max(top)), 6),
    }


def wrist_fit(world):
    """Relative transform and closest convex clearance of the fixed O6 mount."""
    m, d = world.m, world.d
    mj.mj_forward(m, d)
    wrist, palm = d.body(WRIST), d.body(BASE)
    inverse = wrist.xmat.reshape(3, 3).T
    pos = inverse @ (palm.xpos - wrist.xpos)
    rot = inverse @ palm.xmat.reshape(3, 3)
    gap = min(
        mj.mj_geomDistance(m, d, m.geom(WRIST).id, int(i), 0.5, None)
        for i in np.flatnonzero(m.geom_bodyid == m.body(BASE).id)
    )
    return {
        "mount_mm": (pos * 1000).round(6).tolist(),
        "translation_error_m": float(np.linalg.norm(pos - MOUNT_POS)),
        "rotation_matrix_error": float(np.linalg.norm(rot - _rotation(MOUNT_QUAT))),
        "convex_clearance_mm": round(gap * 1000, 7),
        "isolated_wrist_kg": float(m.body(WRIST).mass[0]),
        "o6_urdf_kg": round(float(m.body(BASE).subtreemass[0]), 8),
    }


def _finger_gap(world, link, fixture):
    """Signed gap to the post side using actual rendered triangle edges."""
    meta = json.loads((MODEL / "meshes.json").read_text())
    key = meta["links"][link]
    vertices, faces = _surface((MODEL / f"{key}.mesh").read_bytes(), meta["parts"][key])
    frame = world.d.body(link)
    points = vertices @ frame.xmat.reshape(3, 3).T + frame.xpos
    if points[:, 2].min() < 0 or points[:, 2].max() > fixture["height"]:
        raise ValueError("Finger outside post sidewall measurement region")
    xy = points[:, :2] - [fixture["x"], fixture["y"]]
    a = xy[faces].reshape(-1, 2)
    edge = xy[np.roll(faces, -1, axis=1)].reshape(-1, 2) - a
    u = np.clip(-(a * edge).sum(axis=1) / np.maximum((edge * edge).sum(axis=1), 1e-18), 0, 1)
    closest = np.linalg.norm(a + u[:, None] * edge, axis=1).min()
    return round(float(1000 * (closest - fixture["radius"])), 5)


def post_check(world):
    """One direct change of shoulder angle, then restore its home target."""
    world.reset()
    world.fixture(True)
    world.step(0.6, OPEN)
    initial = world.snapshot()
    world.apply({SHOULDER: -0.27})
    world.step(0.6, OPEN)
    touch = world.snapshot()
    pairs = []
    for c in touch["contacts"]:
        if "fixture" not in (c["a"], c["b"]):
            continue
        link = c["b"] if c["a"] == "fixture" else c["a"]
        gap = _finger_gap(world, link, touch["fixture"])
        pairs.append(
            {
                "link": link,
                "normal_force_n": c["force_n"],
                "depth_mm": c["depth_mm"],
                "visual_gap_mm": gap,
                "disagreement_mm": round(abs(gap + c["depth_mm"]), 6),
            }
        )
    world.apply({SHOULDER: -0.20})
    world.step(0.6, OPEN)
    release = world.snapshot()
    world.fixture(False)
    return {
        "fixture": touch["fixture"],
        "command_rad": -0.27,
        "hold_seconds": 0.6,
        "before": [r for r in initial["contacts"] if "fixture" in (r["a"], r["b"])],
        "touch": pairs,
        "released": [r for r in release["contacts"] if "fixture" in (r["a"], r["b"])],
    }


def limit_check(world):
    """Independent step inputs from home. This measures solver response, not reachability."""
    peak = {"floor": {}, "self": {}}
    warnings, finite, cases = 0, True, 0
    worst_velocity = 0.0
    spec = world.spec()
    for joint in spec["joints"]:
        for end in ("min", "max"):
            world.reset()
            world.apply({joint["name"]: joint[end]})
            cases += 1
            for sample in range(120):
                world.step(0.005, OPEN)
                # Re-evaluate the exact endpoint of every 5 ms sample.
                mj.mj_forward(world.m, world.d)
                worst_velocity = max(worst_velocity, np.abs(world.d.qvel[:29]).max())
                for point in world.d.contact:
                    a, b = [world._geom_links[g] for g in point.geom]
                    kind = "floor" if "floor" in (a, b) else "self"
                    depth = -1000 * float(point.dist)
                    if depth > peak[kind].get("depth_mm", 0):
                        peak[kind] = {
                            "depth_mm": depth,
                            "pair": [a, b],
                            "joint": joint["name"],
                            "bound": end,
                            "elapsed_ms": (sample + 1) * 5,
                        }
            warnings += int(world.d.warning.number.sum())
            finite &= bool(np.isfinite(world.d.qpos).all() and np.isfinite(world.d.qvel).all())
    for worst in peak.values():
        worst["depth_mm"] = round(worst["depth_mm"], 5)
    return {
        "input_count": cases,
        "seconds_each": 0.6,
        "sample_hz": 200,
        "all_finite": finite,
        "mujoco_warnings": warnings,
        "max_g1_speed_rad_s": round(float(worst_velocity), 4),
        "peak_contact_depth": peak,
    }


def evaluate():
    world = BodyWorld()
    world.step(0.6, OPEN)
    neutral = world.snapshot()
    physics = {
        "mujoco": mj.__version__,
        "physics_hz": int(1 / STEP),
        "gravity_m_s2": world.m.opt.gravity.tolist(),
        "fixed_base": world.spec()["fixedBase"],
        "moving_coordinates": world.m.nq,
        "controlled_coordinates": world.m.nu,
        "total_modeled_mass_kg": round(mj.mj_getTotalmass(world.m), 8),
        "neutral_contacts": neutral["contacts"],
        "max_neutral_error_rad": round(
            max(abs(q - u) for q, u in zip(neutral["q"], neutral["target"], strict=True)), 7
        ),
    }
    fit, mount = mesh_fit(world), wrist_fit(world)
    touch = post_check(world)
    world.reset()
    world.apply({"right_shoulder_roll_joint": 0.30})
    world.step(0.6, OPEN)
    impact = world.snapshot()
    blocked = {
        "target_rad": 0.30,
        "measured_rad": round(float(world.d.joint("right_shoulder_roll_joint").qpos[0]), 6),
        "contacts": [c for c in impact["contacts"] if "floor" not in (c["a"], c["b"])],
    }
    limits = limit_check(world)
    files = ("g1.xml", "g1.mesh", "hulls.npz", "visual.json")
    return {
        "physics": physics,
        "visual_fit": fit,
        "wrist_fit": mount,
        "post_trial": touch,
        "shoulder_self_contact": blocked,
        "joint_limit_trials": limits,
        "sha256": {
            name: hashlib.sha256((ASSETS / name).read_bytes()).hexdigest() for name in files
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write evidence/body_validation.json")
    args = parser.parse_args()
    text = json.dumps(evaluate(), indent=2, allow_nan=False) + "\n"
    if args.write:
        dest = Path(__file__).resolve().parents[2] / "evidence" / "body_validation.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
