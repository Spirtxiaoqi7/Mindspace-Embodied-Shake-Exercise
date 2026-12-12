"""Reproducible offline drawings and fabrication sources for one R7.3 glove.

Run python -m tools.hand_package. Only known drawing and engineering files
are allowed. Local editor state, machine profiles and device data stay out.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from tools.verify_hand import HW, ROOT, VIEWS
from tools.verify_hand import main as verify_geometry


def sources():
    for name in (
        "parts.csv",
        "parts.json",
        "ports.csv",
        "MESE-R73.3mf",
        "README.md",
        "firmware/hall16_c3/hall16_c3.ino",
    ):
        yield HW / name
    for part in json.loads((HW / "parts.json").read_bytes())["parts"]:
        yield HW / "parts" / (part["id"] + ".stl")
    carrier = HW / "carrier"
    for name in ("fp-lib-table", "sym-lib-table", "Carrier.kicad_sym", "UPSTREAM-LICENSE.txt"):
        yield carrier / name
    for suffix in ("kicad_pro", "kicad_pcb", "kicad_sch"):
        yield carrier / ("BIT618_Hall16_R1." + suffix)
    yield from sorted((carrier / "Carrier.pretty").glob("*.kicad_mod"))
    for name in [
        "B_Cu.gbl",
        "B_Mask.gbs",
        "B_Silkscreen.gbo",
        "F_Cu.gtl",
        "F_Mask.gts",
        "F_Silkscreen.gto",
        "Edge_Cuts.gm1",
        "NPTH.drl",
        "PTH.drl",
    ]:
        yield carrier / "gerber" / ("BIT618_Hall16_R1-" + name)
    for name in (
        "R73.glb",
        "assembly.webp",
        "MESE-R73.pdf",
        "R1-schematic.pdf",
        "M96.png",
        "board.png",
    ):
        yield VIEWS / name
    yield ROOT / "docs" / "hardware.md"
    yield ROOT / "THIRD_PARTY_NOTICES.md"


def files():
    for path in sources():
        if not path.is_file() or path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Unknown package input {path.name}")
        yield path.relative_to(ROOT).as_posix(), path


def check(archive):
    with zipfile.ZipFile(archive) as package:
        members = dict(files())
        if package.namelist() != sorted(members):
            raise ValueError("Unexpected hardware files")
        for name, path in members.items():
            if package.read(name) != path.read_bytes():
                raise ValueError("Hardware file mismatch " + name)
        print(f"Verified {len(members)} engineering files including 50 STLs")


def build(dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w") as archive:
        for name, src in sorted(files()):
            member = zipfile.ZipInfo(name, date_time=(2026, 12, 12, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(
                member, src.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    check(dest)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", type=Path, default=ROOT / "dist" / "MESE-right-hand.zip")
    output = args.parse_args().out
    verify_geometry()
    build(output)
