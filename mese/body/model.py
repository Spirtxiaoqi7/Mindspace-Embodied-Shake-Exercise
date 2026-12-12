"""Fixed-pelvis G1 + O6 dynamics. The web scene uses these exact link frames."""

import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import mujoco as mj
import numpy as np

from ..hand.physics import BASE, _hand

ASSETS = Path(__file__).with_name("assets")
WRIST = "right_wrist_yaw_link"
# O6 base pose relative to the G1 right wrist yaw frame. Quaternion order w,x,y,z.
# The flange face is at x=41.5002 mm, y=-3 mm. The O6 base mesh reaches
# z=-0.0086 mm in its own frame. Keep the two surfaces tangent to within 2 µm.
MOUNT_POS = (0.04151, -0.003, 0.0)
MOUNT_QUAT = (0.52413392, 0.47464054, 0.52413392, 0.47464054)
STEP = 0.00125
FIXTURE_RADIUS = 0.045
FIXTURE_RANGE = {"x": (0.20, 0.80), "y": (-0.60, 0.60), "height": (0.25, 1.40)}
FIXTURE_HOME = {"enabled": False, "x": 0.475, "y": -0.23, "height": 0.84, "radius": FIXTURE_RADIUS}
# STL sole bottom is 35.409 mm below the ankle. At zero joint angles the
# ankle is 756.864 mm below the pelvis. A small numerical preload seats both
# soles without fitting a stand or fictitious free-base stabilizer.
PELVIS_Z = 0.7922637


def _text(values):
    return " ".join(map(str, values))


def _rig():
    root = ET.parse(ASSETS / "g1.xml").getroot()
    root.set("model", "MESE | G1 29 + O6")
    root.find("compiler").attrib.update(eulerseq="XYZ", autolimits="true", balanceinertia="true")
    root.find("option").attrib.update(
        gravity="0 0 -9.81",
        timestep=str(STEP),
        solver="Newton",
        cone="elliptic",
        impratio="10",
        iterations="40",
        tolerance="1e-9",
    )
    root.find("default").insert(
        0,
        ET.Element(
            "geom",
            {
                "solref": ".004 1",
                "solimp": ".96 .995 .001",
                "condim": "4",
            },
        ),
    )
    root.remove(root.find("keyframe"))
    world = root.find("worldbody")
    # Stiffer G1 shells reduce overlap after direct large-amplitude commands.
    # Leave the hand and fixture at the softer contact setting above.
    shell = {"solref": ".0025 1", "solimp": ".98 .997 .001"}
    root.find(".//default[@class='collision']/geom").attrib.update(shell)
    ET.SubElement(
        world, "geom", name="floor", type="plane", size="0 0 .1", friction=".8 .005 .0001", **shell
    )
    # A kinematic test post extends through the floor. Moving its top plane
    # adjusts the exposed length per MjData, without mutating the shared model.
    post = ET.SubElement(world, "body", name="fixture", mocap="true", pos="0 0 -3")
    half_length = FIXTURE_RANGE["height"][1] / 2
    ET.SubElement(
        post,
        "geom",
        name="fixture",
        type="cylinder",
        density="0",
        size=f"{FIXTURE_RADIUS} {half_length}",
        friction=".7 .004 .0001",
    )
    pelvis = world.find("body[@name='pelvis']")
    pelvis.set("pos", f"0 0 {PELVIS_Z}")
    pelvis.remove(pelvis.find("freejoint"))

    # A saturated PD motor loses its derivative action on a large set-point
    # jump. A viscous term outside the saturating actuator reduces that impact
    # without changing requested targets or creating intermediate waypoints.
    for actuator in root.findall("actuator/position"):
        joint = world.find(".//joint[@name='" + actuator.get("joint") + "']")
        force = float(actuator.get("forcerange").split()[1])
        joint.set("damping", str(force / 8))

    # Render the full original surfaces separately. For dynamics, use the same
    # convex envelopes including the otherwise cosmetic left hand and both
    # complete shoes (the upstream model gives each sole four point supports).
    for body in pelvis.iter("body"):
        for geom in body.findall("geom"):
            if geom.get("class") != "visual" or geom.get("mesh") == "right_rubber_hand":
                body.remove(geom)
            else:
                geom.set("class", "collision")
                geom.set("name", geom.get("mesh"))

    # Each shin surrounds its own two-axis ankle yoke. A convex whole-shoe
    # shell fills that recess. Exclude only the local housings, retaining
    # cross-leg, shin/ground, and shoe/ground interactions.
    contact = ET.SubElement(root, "contact")
    # The waist ball joint consists of three serial hinges in nested shells.
    ET.SubElement(contact, "exclude", body1="pelvis", body2="waist_yaw_link")
    ET.SubElement(contact, "exclude", body1="waist_yaw_link", body2="torso_link")
    for side in ("left", "right"):
        # A fixed pelvis belongs to the static world, so MuJoCo's usual
        # immediate parent/child filter no longer covers the hip bearings.
        ET.SubElement(contact, "exclude", body1="pelvis", body2=f"{side}_hip_pitch_link")
        ET.SubElement(
            contact, "exclude", body1=f"{side}_knee_link", body2=f"{side}_ankle_roll_link"
        )
    asset = root.find("asset")
    for item in asset.findall("mesh"):
        asset.remove(item)
    with np.load(ASSETS / "hulls.npz", allow_pickle=False) as hulls:
        for name in sorted({i.get("mesh") for i in world.iter("geom") if i.get("mesh")}):
            ET.SubElement(asset, "mesh", name=name, vertex=_text(hulls[name].ravel()))
    return root


def _attach_hand(root):
    wrist = root.find(f".//body[@name='{WRIST}']")
    # Menagerie g1.xml includes the 170 g rubber hand in this link. Substitute
    # the isolated wrist inertia from Unitree's revision 1.0 URDF (see docs).
    wrist.find("inertial").attrib = {
        "mass": "0.08457647",
        "pos": "0.02200381568 -0.00049485096 0.00053861123",
        "fullinertia": "0.00004929128828 0.00005973338134 0.00003928083826 "
        "0.00000045735494 0.00000445867591 -0.00000043217198",
    }
    ET.SubElement(root, "equality")
    ET.SubElement(root.find("default"), "default", {"class": "o6"})
    _hand(root, wrist, (0, 0, 0), lift=False)
    palm = wrist.find(f"body[@name='{BASE}']")
    palm.attrib.pop("xyaxes", None)
    palm.attrib.update(pos=_text(MOUNT_POS), quat=_text(MOUNT_QUAT), childclass="o6")


@lru_cache(maxsize=1)
def compiled():
    """Share read-only geometry, never share MjData between worlds."""
    root = _rig()
    _attach_hand(root)
    model = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
    # Depth at the pixel centre must match the calibrated pinhole ray.
    # A multisample depth resolve can select an off-centre subpixel.
    model.vis.quality.offsamples = 0
    return model
