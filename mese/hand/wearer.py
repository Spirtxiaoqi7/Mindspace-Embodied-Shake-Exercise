"""A proportional right hand for glove visualization, not independent joint sensing.
Local millimetres. Origin at wrist, X toward thumb, Y distal, Z toward palm.
Index 0 wrist, then four points per digit: thumb, index, middle, ring, little.
"""

from math import cos, radians, sin

# Bases and lengths adapted from the hand preview's proportions.
FINGERS = (
    ((25, 87, 1), (39, 23, 19), 9, 15, 9),
    ((6, 91, 0), (43, 27, 21), 0, 12, 6),
    ((-13, 87, 1), (40, 25, 19), -6, 12, 3),
    ((-31, 78, 3), (31, 19, 16), -13, 16, 0),
)


def _extend(p, v):
    return [a + b for a, b in zip(p, v, strict=True)]


def wearer(roles):
    """Both linkage transducers influence all three flexion angles."""
    points = [[0.0, 0.0, 0.0]]
    joints = []
    swing, base, pad1, pad2 = roles[12:16]
    p = [24.0, 35.0, 6.0]
    points.append(p)
    # Opposing the thumb rotates the plane of its multi-segment chain.
    theta = radians(55 - 19 * swing)
    flex = (
        18 + 31 * swing + 11 * base,
        18 * (0.55 * base + 0.45 * pad1),
        38 * (0.35 * pad1 + 0.65 * pad2),
    )
    joints.append([swing * 80, *flex])
    bend = 0.0
    for j, length in enumerate((42, 31, 23)):
        bend += radians(flex[j])
        yaw = theta - radians((0, 79, 115)[j] * swing)
        pitch = bend - radians((0, 40, 96)[j] * swing)
        p = _extend(
            p, (length * sin(yaw) * cos(pitch), length * cos(yaw) * cos(pitch), length * sin(pitch))
        )
        points.append(p)
    for origin, lengths, spread, splay, slot in FINGERS:
        deviation, proximal, distal = roles[slot : slot + 3]
        mass = (proximal + distal) * 0.5
        side = (spread + (deviation - 0.5) * 2 * splay) * (1.0 - 0.88 * mass)
        flex = (
            76 * (0.79 * proximal + 0.21 * distal),
            94 * (0.32 * proximal + 0.68 * distal),
            58 * (0.22 * proximal + 0.78 * distal),
        )
        joints.append([side, *flex])
        yaw = radians(side)
        bend = 0.0
        p = origin
        points.append(p)
        for length, degrees in zip(lengths, flex, strict=True):
            bend += radians(degrees)
            p = _extend(
                p,
                (length * sin(yaw) * cos(bend), length * cos(yaw) * cos(bend), length * sin(bend)),
            )
            points.append(p)
    return {
        "points": [[round(v, 3) for v in p] for p in points],
        "joints": [[round(v, 2) for v in row] for row in joints],
    }
