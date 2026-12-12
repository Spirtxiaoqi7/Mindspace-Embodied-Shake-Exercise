"""Classify solved MuJoCo contacts independently from task semantics."""

from math import hypot

import mujoco as mj
import numpy as np

TOUCH_N = 0.01
SUPPORT_N = 0.0001
POINT_LIMIT = 12


def clearance(model, data, kind, geom, rim):
    """Lowest collision surface above the Z=0 table, including tilt and rim."""
    center_z = data.geom_xpos[geom, 2]
    size = model.geom_size[geom]
    if kind == "sphere":
        return float(center_z - size[0])
    x, y, z = data.geom_xmat[geom, 6:9]
    if kind == "box":
        return float(center_z - abs(x) * size[0] - abs(y) * size[1] - abs(z) * size[2])
    if kind == "cylinder":
        side = center_z - hypot(x, y) * size[0] - abs(z) * size[1]
        bottom = np.min(data.geom_xpos[rim, 2] - model.geom_size[rim, 0])
        return float(min(side, bottom))
    raise ValueError(f"Unknown analytic shape {kind!r}")


class Contacts:
    """A frame of scalar normal loads. All sums use *all* constraint points.

    The transmission budget applies only to displayed samples. The solver,
    touch decision and aggregate loads never use the decimated point list.
    """

    def __init__(self, model, fingers, bench, item_geoms):
        self.model = model
        self.names = [model.geom(i).name for i in range(model.ngeom)]
        self.fingers, self.bench, self.items = fingers, bench, item_geoms
        self.wrench = np.zeros(6, dtype=np.float64)

    def read(self, data):
        """Read immediately after mj_forward to synchronize geometry and forces."""
        totals = {"grip": 0.0, "support": 0.0, "self": 0.0, "bench": 0.0}
        touch, thumbs, others = set(), [], []
        points = []
        depth = 0.0
        for i, contact in enumerate(data.contact):
            a, b = map(int, contact.geom)
            mj.mj_contactForce(self.model, data, i, self.wrench)
            normal_n = max(0.0, float(self.wrench[0]))
            depth = max(depth, -contact.dist)
            if a in self.items or b in self.items:
                other = b if a in self.items else a
                kind = "support" if other == self.bench else "grip"
                if kind == "grip" and normal_n >= TOUCH_N:
                    digit = self.fingers[other]
                    touch.add(digit)
                    # Orient normals from hand into item for antipodal tests.
                    n = contact.frame[:3] if a == other else -contact.frame[:3]
                    if digit == 0:
                        thumbs.append(n)
                    elif digit < 5:
                        others.append(n)
            else:
                kind = "bench" if self.bench in (a, b) else "self"
            totals[kind] += normal_n
            points.append((i, kind, normal_n, a, b))

        self.totals, self.points, self.depth = totals, points, depth
        self.touch = touch
        self.on_table = totals["support"] >= SUPPORT_N
        # A negative dot product requires loaded fingers pushing from
        # different sides. It does not by itself establish force closure.
        self.opposed = any(float(t @ n) < 0 for t in thumbs for n in others)

    def _visible(self):
        if len(self.points) <= POINT_LIMIT:
            return self.points
        # Show at least one sample for each contacting pair before using
        # space for additional points. A twelve-point can rim is one pair.
        keep, rest, seen = [], [], set()
        for row in sorted(self.points, key=lambda x: -x[2]):
            _, kind, _, a, b = row
            pair = (
                ("support",)
                if kind == "support"
                else tuple(sorted((int(self.model.geom_bodyid[a]), int(self.model.geom_bodyid[b]))))
            )
            (rest if pair in seen else keep).append(row)
            seen.add(pair)
        return (keep + rest)[:POINT_LIMIT]

    def snapshot(self, data):
        points = []
        for i, kind, normal_n, a, b in self._visible():
            c = data.contact[i]
            points.append(
                {
                    "p": c.pos.round(7).tolist(),
                    "normal": c.frame[:3].round(6).tolist(),
                    "forceN": round(normal_n, 6),
                    "depthMm": round(max(0.0, -c.dist * 1000), 5),
                    "gapMm": round(c.dist * 1000, 5),
                    "marginMm": round(c.includemargin * 1000, 5),
                    "a": self.names[a],
                    "b": self.names[b],
                    "kind": kind,
                }
            )
        # Link names drive the painted surface, independently of point budget.
        links = {
            self.names[a if a in self.fingers else b].split("__")[0]
            for _, kind, force, a, b in self.points
            if kind == "grip" and force >= TOUCH_N
        }
        loads = self.totals
        return {
            "contactLinks": sorted(links),
            "contactPoints": points,
            "contactCount": len(self.points),
            "omittedContacts": len(self.points) - len(points),
            "maxDepthMm": round(self.depth * 1000, 5),
            "forceN": round(sum(loads.values()), 6),
            "gripForceN": round(loads["grip"], 6),
            "itemBenchForceN": round(loads["support"], 6),
            "handBenchForceN": round(loads["bench"], 6),
            "benchForceN": round(loads["support"] + loads["bench"], 6),
            "selfForceN": round(loads["self"], 6),
        }
