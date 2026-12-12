"""Rebuild display meshes and collision envelopes from the archived O6 right hand.

Run with `python -m mese.hand.prepare_assets`. The shipped URDF and its STL
files are sufficient. --source accepts another copy of the same upstream asset
directory. The running application never imports the mesh processing stack.
"""

import argparse
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import ConvexHull

from .collision_shapes import SPECS, item_shapes

MODEL = Path(__file__).resolve().with_name("model")
URDF = "linkerhand_o6_right.urdf"


def _cut(mesh, axis, mm):
    """Split through triangles at the actual plane. Vertex bins leave cracks."""
    normal = np.eye(3)[axis]
    at = normal * mm / 1000

    def half(n):
        v, f, _ = trimesh.intersections.slice_faces_plane(mesh.vertices, mesh.faces, n, at)
        return trimesh.Trimesh(vertices=v, faces=f, process=False)

    return half(-normal), half(normal)


def components(name, mesh):
    """O6 CAD-specific cuts in link coordinates. Do not reuse on other hands."""
    if name == "rh_hand_base_link":
        # Separate the concave thumb socket from the palm core. The pivot
        # barrel occupies 25..38 mm. A single hull bridges across its recess.
        core, rest = _cut(mesh, 0, 6.6)
        inner, rest = _cut(rest, 1, 9.5)
        mount, top = _cut(rest, 2, 53)
        lower, mount = _cut(mount, 2, 25)
        pin, upper = _cut(mount, 2, 38)
        return core, inner, top, lower, pin, upper
    if name == "rh_thumb_metacarpals":
        root, shaft = _cut(mesh, 2, 6)
        shaft, tip = _cut(shaft, 2, 37.5)
        rim, tip = _cut(tip, 2, 43.5)
        return root, shaft, rim, tip
    if name == "rh_thumb_distal":
        root, shaft = _cut(mesh, 2, 9)
        shaft, tip = _cut(shaft, 2, 28)
        return root, shaft, tip
    return (mesh,)


def _envelope(mesh):
    # Quantize only after computing the hull. The second pass triangulates
    # the exact rounded coordinates that go to MuJoCo, with outward winding.
    points = np.round(mesh.vertices[ConvexHull(mesh.vertices).vertices], 7)
    hull = ConvexHull(points)
    faces = hull.simplices.copy()
    a, b, c = points[faces].transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    inward = np.sum(cross * hull.equations[:, :3], axis=1) < 0
    faces[inward] = faces[inward][:, (0, 2, 1)]
    return {"vertices": points.tolist(), "triangles": faces.tolist()}


def _surface(key, mesh, destination):
    count = 46000 if "hand_base" in key else min(11500, len(mesh.faces))
    if count < len(mesh.faces):
        mesh = mesh.simplify_quadric_decimation(face_count=count, aggression=4)
    vertices = np.asarray(mesh.vertices, dtype="<f4")
    triangles = np.asarray(mesh.faces, dtype="<u4")
    (destination / (key + ".mesh")).write_bytes(vertices.tobytes() + triangles.tobytes())
    return {
        "vertices": len(vertices),
        "triangles": len(triangles),
        "bounds": mesh.bounds.tolist(),
    }


def _mesh_path(link):
    for group in ("visual", "collision"):
        origin = link.find(f"{group}/origin")
        node = link.find(f"{group}/geometry/mesh")
        if origin.get("xyz") != "0 0 0" or origin.get("rpy") != "0 0 0":
            raise ValueError(f"{link.get('name')} needs a non-identity mesh transform")
        if node.get("scale", "1 1 1") != "1 1 1":
            raise ValueError("This asset generator requires STL coordinates in metres")
    ref = link.find("visual/geometry/mesh").get("filename")
    if link.find("collision/geometry/mesh").get("filename") != ref:
        raise ValueError("Expected the same visual and collision geometry")
    return ref


def _write(path, content):
    path.write_text(json.dumps(content, separators=(",", ":"), allow_nan=False), encoding="utf-8")


def rebuild(source=MODEL, destination=MODEL):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    (destination / "meshes").mkdir(parents=True, exist_ok=True)
    if MODEL != destination:
        for notice in ("LICENSE", "LEGACY-NOTICE.txt", "README.md"):
            shutil.copyfile(MODEL / notice, destination / notice)
    xml = (source / URDF).read_text(encoding="utf-8")
    if "<!-- MESE Research" not in xml:
        xml = xml.replace(
            "<robot",
            "<!-- MESE Research modification: four long digits share index STL geometry. -->\n<robot",
            1,
        )
    surfaces, parts, links, refs, files, groups = {}, {}, {}, {}, {}, {}
    for link in ET.fromstring(xml).findall("link"):
        name = link.get("name")
        ref = _mesh_path(link)
        src = source / ref
        mesh = trimesh.load(src)
        key = (
            name.split("_")[-1]
            if any(f in name for f in ("index", "middle", "ring", "pinky"))
            else name
        )
        links[name] = key
        if key in surfaces:
            # Long digits share CAD geometry to within 10 nm. Check faces too.
            match = np.array_equal(mesh.faces, refs[key].faces) and np.allclose(
                mesh.vertices, refs[key].vertices, atol=1e-8, rtol=0
            )
            if not match:
                raise ValueError(f"Geometry for {name} differs from {files[key]}")
            xml = xml.replace(f'filename="{ref}"', f'filename="{files[key]}"')
            continue
        files[key] = ref
        target = destination / ref
        if src != target:
            shutil.copyfile(src, target)
        refs[key] = mesh
        surfaces[key] = _surface(key, mesh, destination)
        groups[key] = []
        for i, submesh in enumerate(components(name, mesh)):
            part = f"{key}__{i}" if i else key
            groups[key].append(part)
            parts[part] = _envelope(submesh)

    links_to_parts = {name: groups[key] for name, key in links.items()}
    manifest = {"links": links, "parts": surfaces, "components": links_to_parts}
    (destination / URDF).write_text(xml, encoding="utf-8", newline="\n")
    _write(destination / "meshes.json", manifest)
    _write(destination / "hulls.json", {k: v["vertices"] for k, v in parts.items()})
    _write(
        destination / "collision.json",
        {
            "units": "m",
            "links": links,
            "components": links_to_parts,
            "parts": parts,
            "objects": {k: list(item_shapes(v)) for k, v in SPECS.items()},
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MODEL)
    parser.add_argument("--destination", type=Path, default=MODEL)
    args = parser.parse_args()
    rebuild(args.source, args.destination)
