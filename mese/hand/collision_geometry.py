"""Independent CAD ↔ renderer ↔ solver geometry checks.

Development dependencies only: trimesh, scipy, rtree and python-fcl.
FCL traverses triangle BVHs. It does not reuse MuJoCo collision decisions.
"""

import argparse
import itertools
import json
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import fcl
import mujoco as mj
import numpy as np
import scipy
import trimesh
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from .collision import TOUCH_N
from .collision_shapes import item_shapes
from .physics import BASE, CONTROL_HZ, LIFT, LINKS, MODEL, SPECS, World
from .signals import PERIODS, stimulus

SEED = 618
URDF = MODEL / "linkerhand_o6_right.urdf"
STRIDE = 20
PIVOT = "rh_thumb_metacarpals"


def _stats_mm(values):
    values = np.asarray(values) * 1000
    if not values.size:
        return {"samples": 0}
    p50, p95, peak = np.percentile(values, [50, 95, 100])
    return {
        "samples": len(values),
        "median": round(p50.item(), 6),
        "p95": round(p95.item(), 6),
        "max": round(peak.item(), 6),
    }


def _load():
    doc = ET.parse(URDF)
    meta = json.loads((MODEL / "meshes.json").read_text())
    cad, display = {}, {}
    for link in doc.findall("link"):
        name = link.get("name")
        key = LINKS[name]
        ref = link.find("visual/geometry/mesh").get("filename")
        if ref != link.find("collision/geometry/mesh").get("filename"):
            raise ValueError(f"{name} requires separate collision geometry")
        if key in cad:
            continue
        cad[key] = trimesh.load(MODEL / ref)
        n = meta["parts"][key]["vertices"]
        buf = (MODEL / (key + ".mesh")).read_bytes()
        v = np.frombuffer(buf, dtype="<f4", count=n * 3).reshape(-1, 3)
        f = np.frombuffer(buf, dtype="<u4", offset=n * 12).reshape(-1, 3)
        display[key] = trimesh.Trimesh(vertices=v, faces=f, process=False)
    return cad, display


def _rotation(quat):
    return Rotation.from_quat(np.roll(quat, -1)).as_matrix()


def kinematics():
    """Independent URDF FK with fixed-axis xyz roll/pitch/yaw."""
    rng = np.random.default_rng(SEED)
    joints = ET.parse(URDF).findall("joint")
    samples = 128
    w = World()
    errors = defaultdict(float)
    for _ in range(samples):
        lift = rng.uniform(0, LIFT)
        w.d.qpos[0] = lift
        side, ahead, h = w.spec["at"]
        frames = {
            BASE: (
                np.array((ahead, side, h + lift)),
                np.array([[0, 0, -1], [-1, 0, 0], [0, 1, 0]]),
            )
        }
        q = {}
        for j in joints:
            name = j.get("name")
            parent, child = (j.find(k).get("link") for k in ("parent", "child"))
            mimic = j.find("mimic")
            lim = j.find("limit")
            if mimic is None:
                q[name] = rng.uniform(float(lim.get("lower")), float(lim.get("upper")))
            else:
                q[name] = q[mimic.get("joint")] * float(mimic.get("multiplier", 1)) + float(
                    mimic.get("offset", 0)
                )
            w.d.joint(name).qpos[0] = q[name]
            p, r = frames[parent]
            origin = j.find("origin")
            offset = np.fromstring(origin.get("xyz"), sep=" ")
            fixed = Rotation.from_euler("xyz", np.fromstring(origin.get("rpy"), sep=" "))
            axis = np.fromstring(j.find("axis").get("xyz"), sep=" ")
            joint = Rotation.from_rotvec(axis * q[name])
            frames[child] = (p + r @ offset, r @ (fixed * joint).as_matrix())
        mj.mj_forward(w.m, w.d)
        w._measure()
        sent = w.snapshot()["poses"]
        for i, name in enumerate(LINKS):
            p, r = frames[name]
            b = w.d.body(name)
            for tag, pos, rot in [
                ("solver", b.xpos, b.xmat.reshape(3, 3)),
                ("wire", np.array(sent[i][:3]), _rotation(sent[i][3:])),
            ]:
                dist = np.linalg.norm(p - pos) * 1000
                angle = Rotation.from_matrix(r.T @ rot).magnitude()
                errors[tag + "Mm"] = max(errors[tag + "Mm"], dist)
                errors[tag + "Rad"] = max(errors[tag + "Rad"], angle)
    return {
        "seed": SEED,
        "poses": samples,
        "linkTransforms": samples * len(LINKS),
        "max": {k: float(v) for k, v in errors.items()},
    }


def _geom_vertices(model, geom):
    m = model.mesh(model.geom_dataid[geom])
    start, n = int(m.vertadr[0]), int(m.vertnum[0])
    local = model.mesh_vert[start : start + n]
    return local @ _rotation(model.geom_quat[geom]).T + model.geom_pos[geom]


def _support(v, dirs):
    # A true set of small surface checks, not a continuous Hausdorff bound.
    return np.concatenate([np.max(v @ d.T, axis=0) for d in np.array_split(dirs, 8)])


def geometry(cad, display):
    meta = json.loads((MODEL / "collision.json").read_text())
    w = World()
    model = w.m
    dirs = np.random.default_rng(SEED).normal(size=(256, 3))
    dirs = np.vstack((np.eye(3), -np.eye(3), dirs / np.linalg.norm(dirs, axis=1)[:, None]))
    rows = {}
    overlay_errors = []
    for name, key in LINKS.items():
        compiled = []
        for i, part in enumerate(meta["components"][name]):
            geom = model.geom(name if not i else f"{name}__{i}").id
            v = _geom_vertices(model, geom)
            overlay = np.asarray(meta["parts"][part]["vertices"])
            overlay_errors.append(np.max(np.abs(_support(v, dirs) - _support(overlay, dirs))))
            compiled.append(v)
        if key in rows:
            continue
        source, visible = cad[key], display[key]
        original = _support(source.vertices, dirs)
        distances = []
        for a, b in ((source, visible), (visible, source)):
            points = trimesh.sample.sample_surface(a, 1024, seed=SEED)[0]
            for sample in np.array_split(points, 8):
                distances.extend(b.nearest.on_surface(sample)[1])
        rows[key] = {
            "cadTriangles": len(source.faces),
            "visibleTriangles": len(visible.faces),
            "collisionPieces": len(compiled),
            "cadToVisibleSymmetricSurfaceMm": _stats_mm(distances),
            "visibleSupportErrorMm": float(
                np.max(np.abs(original - _support(visible.vertices, dirs))) * 1000
            ),
            "collisionSupportErrorMm": float(
                np.max(np.abs(original - _support(np.vstack(compiled), dirs))) * 1000
            ),
        }
    return {
        "seed": SEED,
        "directions": len(dirs),
        "overlayToCompiledMaxSupportErrorMm": float(max(overlay_errors) * 1000),
        "parts": rows,
        "urdfMassKg": float(sum(model.body_mass[model.body(n).id] for n in LINKS)),
    }


def _triangle_model(vertices, faces):
    m = fcl.BVHModel()
    m.beginModel(len(faces), len(vertices))
    m.addSubModel(np.ascontiguousarray(vertices), np.ascontiguousarray(faces, dtype=np.int32))
    m.endModel()
    return fcl.CollisionObject(m)


def _objects(surfaces):
    return {
        name: _triangle_model(surfaces[key].vertices, surfaces[key].faces)
        for name, key in LINKS.items()
    }


def _intersects(a, b):
    return bool(fcl.collide(a, b, fcl.CollisionRequest(), fcl.CollisionResult()))


def _pose(collections, w, names=LINKS):
    for name in names:
        b = w.d.body(name)
        tf = fcl.Transform(b.xmat.reshape(3, 3), b.xpos)
        for objects in collections:
            objects[name].setTransform(tf)


def _proxy_gap(w, a, b):
    ids1 = np.flatnonzero(w.m.geom_bodyid == w.m.body(a).id)
    ids2 = np.flatnonzero(w.m.geom_bodyid == w.m.body(b).id)
    return min(mj.mj_geomDistance(w.m, w.d, i, j, 0.02, None) for i in ids1 for j in ids2)


def socket(cad, raw, shown):
    """Test 441 independent legal hinge combinations on the thumb pivot."""
    w = World()
    whole = {}
    for name in (BASE, PIVOT):
        v = cad[name].vertices
        whole[name] = _triangle_model(v, ConvexHull(v).simplices)
    rows = Counter()
    deepest = 0.0
    for yaw, pitch in itertools.product(np.linspace(0, 1.36, 21), np.linspace(0, 0.58, 21)):
        w.d.joint("rh_thumb_cmc_yaw").qpos[0] = yaw
        w.d.joint("rh_thumb_cmc_pitch").qpos[0] = pitch
        w.d.joint("rh_thumb_ip").qpos[0] = pitch * 1.86
        mj.mj_forward(w.m, w.d)
        _pose((raw, shown, whole), w, (BASE, PIVOT))
        ref = _intersects(raw[BASE], raw[PIVOT])
        visible = _intersects(shown[BASE], shown[PIVOT])
        gap = _proxy_gap(w, BASE, PIVOT)
        deepest = max(deepest, -gap)
        single = _intersects(whole[BASE], whole[PIVOT])
        rows["poses"] += 1
        rows["cadTouch"] += ref
        rows["visibleTouch"] += visible
        for tag, detected in (("singleHull", single), ("splitHull", gap < 0)):
            rows[tag + "Touch"] += detected
            rows[tag + "FalsePositive"] += int(detected and not ref)
            rows[tag + "FalseNegative"] += int(not detected and ref)
    return {**rows, "maxStaticOverlapMm": round(deepest * 1000, 5)}


def _signed_distance(item_local, spec):
    """Analytic object-side signed distance at sampled link vertices."""
    if spec["kind"] == "sphere":
        return np.linalg.norm(item_local, axis=1) - spec["size"][0]
    if spec["kind"] == "box":
        d = np.abs(item_local) - spec["size"]
    else:
        d = np.column_stack(
            (
                np.linalg.norm(item_local[:, :2], axis=1) - spec["size"][0],
                abs(item_local[:, 2]) - spec["size"][1],
            )
        )
    return np.linalg.norm(np.maximum(d, 0), axis=1) + np.minimum(np.max(d, axis=1), 0)


def _contact_stats(locals_by_key, meshes):
    distances = []
    for key, local in locals_by_key.items():
        for points in np.array_split(np.asarray(local), 1 + len(local) // 256):
            distances.extend(meshes[key].nearest.on_surface(points)[1])
    return _stats_mm(distances)


def dynamic(case, cad, display, raw, shown):
    """Direct servo stimulus. Compare default contact, tuned tips and no self contact."""
    empty = case.startswith("empty")
    item = "can" if empty else case
    spec = dict(SPECS[item])
    if case in ("empty-default-compliance", "empty-self-disabled"):
        spec["tipMarginM"] = 0.0
    w = World(item, custom=spec, rated_slew=case == "empty-rated-step")
    if empty:
        # Initial condition only. Never edit the object after stepping begins.
        w.d.qpos[-7] = 0.2
    if case == "empty-self-disabled":
        w.m.geom_conaffinity[list(w.fingers)] = 5
    pairs, adjacent = [], []
    for a, b in itertools.combinations(LINKS, 2):
        i, j = w.m.body(a).id, w.m.body(b).id
        parent = w.m.body_parentid[i] == j or w.m.body_parentid[j] == i
        (adjacent if parent else pairs).append((a, b))
    counters = Counter()
    contacts = defaultdict(list)
    overlap = defaultdict(Counter)
    floor_min = float("inf")
    visual_penetration = 0.0
    abrupt = case in ("empty-step", "empty-rated-step")
    ticks = 500 if abrupt else round(PERIODS["grasp"] * CONTROL_HZ) - 1
    analytic = next(item_shapes(spec))
    for i in range(ticks):
        axes, lift = ([1.0] * 6, 0.0) if abrupt else stimulus("grasp", i / CONTROL_HZ)
        w.step(axes, lift)
        _pose((raw, shown), w)
        counters["frames"] += 1
        for tag, objects in (("cad", raw), ("visible", shown)):
            hit = False
            for a, b in pairs:
                if _intersects(objects[a], objects[b]):
                    hit = True
                    overlap[tag][a + " / " + b] += 1
            counters[tag + "NonAdjacentOverlapFrames"] += int(hit)
        counters["loadedSelfContactFrames"] += int(w.contacts.totals["self"] >= TOUCH_N)
        if i % STRIDE:
            continue
        counters["surfaceFrames"] += 1
        for a, b in adjacent:
            if _intersects(raw[a], raw[b]):
                overlap["adjacentExcludedCad"][a + " / " + b] += 1
        item_body = w.d.body("item")
        for name, key in LINKS.items():
            body = w.d.body(name)
            world = display[key].vertices @ body.xmat.reshape(3, 3).T + body.xpos
            floor_min = min(floor_min, world[:, 2].min())
            rel = (world - item_body.xpos) @ item_body.xmat.reshape(3, 3)
            # Reject far vertices first. The analytic shapes all fit inside
            # this local AABB, including tilted boxes in their own frame.
            if w.spec["kind"] == "cylinder":
                r, h = w.spec["size"]
                extents = (r, r, h)
            else:
                extents = w.spec["size"]
            inner = rel[np.all(np.abs(rel) < extents, axis=1)]
            if len(inner):
                visual_penetration = max(
                    visual_penetration, -_signed_distance(inner, analytic).min()
                )
        for ix, kind, force, a, b in w.contacts.points:
            if kind != "grip" or force < TOUCH_N:
                continue
            geom = a if a in w.fingers else b
            body = w.d.body(w.m.geom_bodyid[geom])
            p = w.d.contact[ix].pos
            contacts[LINKS[body.name]].append((p - body.xpos) @ body.xmat.reshape(3, 3))
    return {
        **counters,
        "nonAdjacentPairsPerFrame": len(pairs),
        "adjacentExcludedPairsPerFrame": len(adjacent),
        "intersectionFramesByPair": {k: dict(v) for k, v in overlap.items()},
        "loadedContactMidpointToCadMm": _contact_stats(contacts, cad),
        "loadedContactMidpointToVisibleMm": _contact_stats(contacts, display),
        "minVisibleFloorGapMm": round(float(floor_min * 1000), 5),
        "maxVisibleVertexInItemMm": round(float(visual_penetration * 1000), 5),
    }


def run():
    cad, display = _load()
    raw, shown = _objects(cad), _objects(display)
    return {
        "versions": {
            "mujoco": mj.__version__,
            "trimesh": trimesh.__version__,
            "scipy": scipy.__version__,
            "numpy": np.__version__,
            "python-fcl": fcl.__version__,
        },
        "kinematics": kinematics(),
        "geometry": geometry(cad, display),
        "thumbSocket": socket(cad, raw, shown),
        "nonAdjacentPairSampleRateHz": CONTROL_HZ,
        "surfaceAndAdjacentSampleRateHz": CONTROL_HZ / STRIDE,
        "dynamic": {
            name: dynamic(name, cad, display, raw, shown)
            for name in (
                *SPECS,
                "empty",
                "empty-default-compliance",
                "empty-self-disabled",
                "empty-step",
                "empty-rated-step",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence/hand-geometry.json"))
    args = parser.parse_args()
    result = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(result["kinematics"])
    print(result["thumbSocket"])
    for case, row in result["dynamic"].items():
        print(
            case,
            row["visibleNonAdjacentOverlapFrames"],
            row["loadedContactMidpointToVisibleMm"],
        )
