"""Verify the public right-hand build against its assembly, carrier and firmware.

Run with Python 3.13, no third-party imports or connected hardware required.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware/right-hand"
VIEWS = ROOT / "docs/hand"
SOIC_TO_HEADER = [
    24,
    8,
    7,
    6,
    5,
    4,
    3,
    2,
    1,
    20,
    21,
    17,
    23,
    22,
    19,
    16,
    15,
    14,
    13,
    12,
    11,
    10,
    9,
    18,
]


def stl(path, item):
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == item["sha256"], path
    (count,) = struct.unpack_from("<I", raw, 80)
    assert count == item["triangles"] and len(raw) == 84 + 50 * count
    vertices = set()
    edges = Counter()
    for tri in struct.iter_unpack("<12x9f2x", raw[84:]):
        a, b, c = tri[:3], tri[3:6], tri[6:]
        assert a != b and b != c and a != c
        vertices.update([a, b, c])
        edges.update([(a, b), (b, c), (c, a)])
    assert all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()), path
    assert [round(max(x) - min(x), 3) for x in zip(*vertices, strict=True)] == item["size"]
    return vertices


def boxes(points):
    return [(min(x), max(x)) for x in zip(*points, strict=True)]


def transform(point, mat):
    return tuple(sum(a * b for a, b in zip(row, (*point, 1), strict=True)) for row in mat[:3])


def check_parts(parts):
    assert len(parts) == len(list((HW / "parts").glob("*.stl"))) == 50
    assert [sum(p["group"] == g for p in parts) for g in range(1, 8)] == [8, 8, 8, 8, 13, 3, 2]
    assert [x["port"] for x in parts if x["port"]] == list(range(1, 17))
    assert sum(x["magnet"] for x in parts) == 16
    with zipfile.ZipFile(HW / "MESE-R73.3mf") as f:
        assert set(f.namelist()) == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"}
        data = ET.fromstring(f.read("3D/3dmodel.model"))
    assert data.get("unit") == "millimeter"
    linked = {
        e.get("objectid"): e.get("transform").split() for e in data.findall(".//{*}build/{*}item")
    }
    members = {e.get("name"): e for e in data.findall(".//{*}object")}
    assert len(linked) == len(members) == 50
    glb = (VIEWS / "R73.glb").read_bytes()
    magic, v, length, size, kind = struct.unpack_from("<4sIII4s", glb)
    assert magic == b"glTF" and v == 2 and length == len(glb) and kind == b"JSON"
    doc = json.loads(glb[20 : 20 + size])
    nodes = {n["name"]: n for n in doc["nodes"]}
    assert sum(n["extras"]["kind"] == "print" for n in nodes.values()) == 50
    assert sum(k.startswith("HALL_body_") for k in nodes) == 16
    assert sum(k.startswith("MAGNET_") for k in nodes) == 16

    def bounds(name):
        prim = doc["meshes"][nodes[name]["mesh"]]["primitives"][0]
        acc = doc["accessors"][prim["attributes"]["POSITION"]]
        return [(a * 1000, b * 1000) for a, b in zip(acc["min"], acc["max"], strict=True)]

    assert abs(bounds("R1_PCB")[1][0] - 12) < 0.01
    for part in parts:
        name = part["id"]
        assert bool(part["port"]) == name.endswith("-H")
        assert part["magnet"] == ("-C" in name)
        verts = stl(HW / "parts" / (name + ".stl"), part)
        xf = part["toPalm"]
        expected = boxes((x, z, -y) for x, y, z in (transform(p, xf) for p in verts))
        for a, b in zip(expected, bounds(name), strict=True):
            assert all(abs(q - r) < 0.002 for q, r in zip(a, b, strict=True)), name
        node = nodes[name]["extras"]
        assert all(node[k] == part[k] for k in ("label", "group", "size", "port", "magnet"))
        e = members[name]
        tf = list(map(float, linked[e.get("id")]))
        assert tf[:9] == [1, 0, 0, 0, 1, 0, 0, 0, 1]
        plate = [
            tuple(float(j.get(axis)) + tf[i + 9] for i, axis in enumerate("xyz"))
            for j in e.findall(".//{*}vertex")
        ]
        assert len(e.findall(".//{*}triangle")) == part["triangles"]
        assert abs(min(p[2] for p in plate)) < 0.005
        assert all(25 <= x <= 350 and 0 <= y <= 320 for x, y, _ in plate)
        # Reindexing vertices is harmless. Verify all three corners of every
        # oriented face after placement, not just independent axis extents.
        raw = (HW / "parts" / (name + ".stl")).read_bytes()
        source = struct.iter_unpack("<12x9f2x", raw[84:])
        for tri, face in zip(source, e.findall(".//{*}triangle"), strict=True):
            for j in range(3):
                original = transform(tri[3 * j : 3 * j + 3], part["placement"])
                vertex = int(face.get("v" + str(j + 1)))
                assert 0 <= vertex < len(plate), name
                assert all(
                    abs(u - v) < 0.002 for u, v in zip(original, plate[vertex], strict=True)
                ), name
    return len(nodes)


def pads():
    pcb = (HW / "carrier/BIT618_Hall16_R1.kicad_pcb").read_text(encoding="utf-8")
    nets = {}
    values = {}
    for footprint in pcb.split("\n\t(footprint ")[1:]:
        ref = re.search(r'property "Reference" "([^"]+)', footprint)[1]
        values[ref] = re.search(r'property "Value" "([^"]+)', footprint)[1]
        nets[ref] = {}
        mp = 0
        for pad in footprint.split("\n\t\t(pad ")[1:]:
            pad = pad.split("\n\t\t)", 1)[0]
            net = (re.findall(r'\(net "([^"]+)', pad) or [""])[0].lstrip("/")
            n = pad.split('"')[1]
            if n == "MP":
                mp += 1
                assert not net
            elif n:
                nets[ref][int(n)] = net
        if ref.startswith("J"):
            assert mp == 2
    for i in range(16):
        assert nets[f"J{i + 1}"] == {1: f"HALL_{i:02}", 2: "GND", 3: "+3V3"}
        assert nets["U2"][i + 1] == f"HALL_{i:02}"
    ctrl = ["GND", "+3V3", "GND", "S0", "S1", "S2", "S3", "MUX_SIG"]
    assert [nets["U2"][j] for j in range(17, 25)] == ctrl
    assert [nets["U1"][j] for j in (4, 5, 11, 6, 3, 12, 13)] == [
        "S0",
        "S1",
        "S2",
        "S3",
        "ADC_D2",
        "+3V3",
        "GND",
    ]
    assert nets["U1"][14].startswith("unconnected-")
    assert [values[k] for k in ("R1", "R2", "C1", "C3")] == ["10k", "22k", "100nF", "1nF"]
    assert values["C2"].startswith("10uF")
    assert nets["R1"] == {1: "MUX_SIG", 2: "ADC_D2"}
    assert nets["R2"] == nets["C3"] == {1: "ADC_D2", 2: "GND"}
    assert nets["C1"] == nets["C2"] == {1: "+3V3", 2: "GND"}
    assert [nets[f"TP{i}"][1] for i in range(1, 4)] == ["+3V3", "GND", "ADC_D2"]
    code = (HW / "firmware/hall16_c3/hall16_c3.ino").read_text()
    assert "{D3,D4,D10,D5}" in code and "analogRead(D2)" in code
    return nets


def main():
    parts = json.loads((HW / "parts.json").read_bytes())["parts"]
    count = check_parts(parts)
    nets = pads()
    with (HW / "ports.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 16
    assert {r["magnet"] for r in rows} == {x["id"] for x in parts if x["magnet"]}
    assert len({r["cover"] for r in rows}) == 16
    for n, r in enumerate(rows):
        assert r["connector"] == f"J{n + 1}" and int(r["U2"]) == n + 1
        assert r["cover"] in {x["id"] for x in parts if "压盖" in x["label"]}
        assert r["cover"].split("-")[0] == r["hall"].split("-")[0] == r["magnet"].split("-")[0]
        assert r["port"] == f"P{n + 1:02}" and r["channel"] == f"C{n}"
        assert SOIC_TO_HEADER[int(r["SOIC24"]) - 1] == n + 1
        assert r["hall"] == [x["id"] for x in parts if x["port"] == n + 1][0]
        assert [x for x in parts if x["id"] == r["magnet"]][0]["magnet"]
    print(
        f"50 STL solids | 50 plate objects | {count} GLB nodes | 16 Hall and magnet pairs | R1 U2: {len(nets['U2'])} pins"
    )


if __name__ == "__main__":
    main()
