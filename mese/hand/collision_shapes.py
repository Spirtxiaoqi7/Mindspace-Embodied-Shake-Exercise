"""One source of truth for the bench's analytic collision shapes.

Distances use metres and masses use kilograms. Positions in item_shapes are
item-local. A can's 12 lower rim samples touch the table only.
"""

import math

SPECS = {
    # at = lateral offset, longitudinal offset, height of palm above bench
    "can": {
        "kind": "cylinder",
        "size": [0.022, 0.054],
        "mass": 0.058,
        "at": [0.052, 0.094, 0.053],
    },
    "box": {
        "kind": "box",
        "size": [0.021, 0.021, 0.052],
        "mass": 0.050,
        "at": [0.041, 0.092, 0.053],
    },
    "ball": {
        "kind": "sphere",
        "size": [0.031],
        "mass": 0.037,
        "at": [0.046, 0.096, 0.046],
    },
}


def item_shapes(spec):
    """Emit the body and its optional support geoms, in item-local coordinates."""
    size = list(spec["size"])
    kind = spec["kind"]
    if kind == "cylinder":
        size[1] -= 0.0011
    yield {"name": "item", "kind": kind, "size": size, "at": [0.0, 0.0, 0.0]}
    if kind != "cylinder":
        return
    radius = size[0] * 0.92
    for i in range(12):
        angle = i * math.pi / 6
        yield {
            "name": f"rim{i}",
            "kind": "sphere",
            "size": [0.001],
            "at": [
                radius * math.cos(angle),
                radius * math.sin(angle),
                -spec["size"][1] + 0.001,
            ],
            "benchOnly": True,
        }
