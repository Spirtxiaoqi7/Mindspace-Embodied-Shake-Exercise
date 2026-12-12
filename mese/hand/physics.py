"""An O6 without a robot arm. The object has 6 free DoF, including during lifting.
Coordinates are metres, Z up. Only six servos and a bench lift are commanded.
"""

import json
import math
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import mujoco as mj
import numpy as np

from .collision import TOUCH_N, Contacts, clearance
from .collision_shapes import SPECS, item_shapes

MODEL = Path(__file__).with_name("model")
_MESHES = json.loads((MODEL / "meshes.json").read_text(encoding="utf-8"))
LINKS = _MESHES["links"]
COMPONENTS = _MESHES["components"]
BASE = "rh_hand_base_link"
AXES = ("thumb_flex", "thumb_swing", "index", "middle", "ring", "little")
JOINTS = (
    "rh_thumb_cmc_pitch",
    "rh_thumb_cmc_yaw",
    "rh_index_mcp_pitch",
    "rh_middle_mcp_pitch",
    "rh_ring_mcp_pitch",
    "rh_pinky_mcp_pitch",
)
NAMES = ("thumb", "index", "middle", "ring", "pinky")
CONTROL_HZ = 200
SUBSTEPS = 8
LIFT = 0.064
RATED_RAD_S = (0.66, 1.36, 1.30, 1.30, 1.30, 1.30)
TIP_MARGIN = 0.0002
UPRIGHT_DEG = 15.0
TARGET_RADIUS = 0.060


def _numbers(values):
    return " ".join(f"{n:.9g}" for n in values)


def _hand(root, world, offset, *, lift=True, torque_limit=0.6, tip_margin=TIP_MARGIN):
    """Keep URDF frames and mimic coefficients. The G1 mount omits the bench slide."""
    urdf = ET.parse(MODEL / "linkerhand_o6_right.urdf")
    hulls = json.loads((MODEL / "hulls.json").read_text())
    asset = root.find("asset")
    for name, pts in hulls.items():
        ET.SubElement(asset, "mesh", name=name, vertex=_numbers(np.asarray(pts).flatten()))
    link_info = {link.get("name"): link for link in urdf.findall("link")}
    equalities = root.find("equality")
    actuators = root.find("actuator")
    x, z, h = offset
    base = ET.SubElement(world, "body", name=BASE, pos=_numbers([z, x, h]), xyaxes="0 -1 0 0 0 1")
    if lift:
        ET.SubElement(
            base,
            "joint",
            name="lift",
            type="slide",
            axis="0 1 0",
            range=f"0 {LIFT}",
            damping="4",
        )
        ET.SubElement(
            actuators,
            "position",
            name="lift",
            joint="lift",
            kp="8000",
            kv="118",
            ctrlrange=f"0 {LIFT}",
            forcerange="-50 50",
        )

    def add_link(body, name):
        if lift:
            body.set("gravcomp", "1")
        inertial = link_info[name].find("inertial")
        tensor = inertial.find("inertia")
        ET.SubElement(
            body,
            "inertial",
            pos=inertial.find("origin").get("xyz"),
            mass=inertial.find("mass").get("value"),
            fullinertia=" ".join(tensor.get(k) for k in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")),
        )
        # Hand=2, object=1, bench=4. Keep every nonadjacent self pair.
        # MuJoCo filters same-body and immediate parent/child housings.
        for i, key in enumerate(COMPONENTS[name]):
            ET.SubElement(
                body,
                "geom",
                name=f"{name}__{i}" if i else name,
                type="mesh",
                mesh=key,
                contype="2",
                conaffinity="7",
                friction="1.25 .004 .0003",
            )
        for j in urdf.findall("joint"):
            if j.find("parent").get("link") != name:
                continue
            child_name = j.find("child").get("link")
            joint_name = j.get("name")
            origin = j.find("origin")
            child = ET.SubElement(
                body,
                "body",
                name=child_name,
                pos=origin.get("xyz"),
                euler=origin.get("rpy"),
            )
            limit = j.find("limit")
            extent = f"{limit.get('lower')} {limit.get('upper')}"
            ET.SubElement(
                child,
                "joint",
                name=joint_name,
                axis=j.find("axis").get("xyz"),
                range=extent,
                damping=".007",
                armature=".00005",
                frictionloss=".002",
                solreflimit=".003 1",
                solimplimit=".98 .999 .001",
            )
            if joint_name in JOINTS:
                ET.SubElement(
                    actuators,
                    "position",
                    name=joint_name,
                    joint=joint_name,
                    kp="2.4",
                    kv=".055",
                    ctrlrange=extent,
                    forcerange=_numbers((-torque_limit, torque_limit)),
                )
            else:
                mimic = j.find("mimic")
                if mimic is None:
                    raise ValueError(f"No motor or mimic for {joint_name}")
                ratio = mimic.get("multiplier", "1")
                offset_value = mimic.get("offset", "0")
                ET.SubElement(
                    equalities,
                    "joint",
                    joint1=joint_name,
                    joint2=mimic.get("joint"),
                    polycoef=f"{offset_value} {ratio} 0 0 0",
                    solref=".004 1",
                )
            add_link(child, child_name)

    add_link(base, BASE)
    if tip_margin > 0:
        _tip_contacts(root, tip_margin)


def _tip_contacts(root, margin):
    """Keep hard fingertips apart under finite-step contact compliance.

    Only distal thumb vs distal finger pairs get a 0.2 mm numerical contact
    layer. Neither the object nor the bench receives an enlarged surface.
    """
    contact = root.find("contact")
    if contact is None:
        contact = ET.SubElement(root, "contact")
    option = root.find("option")
    step = float(option.get("timestep", ".002")) if option is not None else 0.002
    for thumb in COMPONENTS["rh_thumb_distal"]:
        for finger in NAMES[1:]:
            ET.SubElement(
                contact,
                "pair",
                geom1=thumb,
                geom2=f"rh_{finger}_distal",
                margin=str(margin),
                condim="4",
                friction="1.25 1.25 .004 .0003 .0003",
                solref=_numbers((2 * step, 0.8)),
                solimp=".92 .99 .0001",
            )


def build(spec):
    step = 1.0 / (SUBSTEPS * CONTROL_HZ)
    root = ET.fromstring(f"""<mujoco model="O6 grip lab">
      <compiler angle="radian" eulerseq="XYZ" autolimits="true" balanceinertia="true"/>
      <option timestep="{step}" integrator="implicitfast" solver="Newton" cone="elliptic"
              impratio="10" iterations="40" tolerance="1e-9"/>
      <default><geom condim="4" solref=".004 1" solimp=".96 .995 .001"/></default>
      <asset/><worldbody/><equality/><actuator/>
    </mujoco>""")
    world = root.find("worldbody")
    _hand(
        root,
        world,
        spec["at"],
        torque_limit=spec.get("torqueLimitNm", 0.6),
        tip_margin=spec.get("tipMarginM", TIP_MARGIN),
    )
    ET.SubElement(
        world,
        "geom",
        name="bench",
        type="plane",
        size=".4 .4 .01",
        contype="4",
        conaffinity="11",
        condim="6",
        friction=".95 .004 .00065",
    )
    height = spec["size"][-1]
    item = ET.SubElement(world, "body", name="item", pos=f"0 0 {height + 0.0001}")
    ET.SubElement(item, "freejoint", name="item_free")
    shape, *rim = item_shapes(spec)
    for geom in [*rim, shape]:
        support = geom.get("benchOnly", False)
        ET.SubElement(
            item,
            "geom",
            name=geom["name"],
            type=geom["kind"],
            size=_numbers(geom["size"]),
            pos=_numbers(geom["at"]),
            mass="0" if support else str(spec["mass"]),
            contype="0" if support else "1",
            conaffinity="4" if support else "6",
            friction="1 .002 .0002" if support else "1.1 .004 .0003",
        )
    model = mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
    # Depth at the pixel centre must match the calibrated pinhole ray.
    # A multisample depth resolve can select an off-centre subpixel.
    model.vis.quality.offsamples = 0
    return model


@lru_cache(maxsize=3)
def compiled(name):
    return build(SPECS[name])


BENCH_CASES = {
    "nominal": "标准工况",
    "lateral-offset": "掌心横向偏移 +16 mm",
    "rated-slew": "按标称关节速度限速",
    "half-torque": "力矩限制 0.30 N·m",
}


def bench_world(item, case="nominal"):
    """Keep the live experiment, replay cameras and mechanical audit identical."""
    if item not in SPECS or case not in BENCH_CASES:
        raise ValueError("未知物品或工况")
    spec = None
    if case == "half-torque":
        spec = dict(SPECS[item], torqueLimitNm=0.3)
    if case == "lateral-offset":
        x, z, h = SPECS[item]["at"]
        spec = dict(SPECS[item], at=[x + 0.016, z, h])
    w = World(item, custom=spec, rated_slew=case == "rated-slew")
    w.condition = case
    return w


class World:
    """One free item on a table. No welds, parenting or object pose commands."""

    def __init__(self, item="can", custom=None, *, rated_slew=False):
        self.item = item
        self.condition = "custom" if custom else "rated-slew" if rated_slew else "nominal"
        self.spec = custom or SPECS[item]
        self.m = build(custom) if custom else compiled(item)
        self.d = mj.MjData(self.m)
        self.ctrl_ids = [self.m.actuator(j).id for j in JOINTS]
        self.hi = self.m.actuator_ctrlrange[self.ctrl_ids, 1]
        self.rated_slew = rated_slew
        if rated_slew:
            speed = np.asarray(RATED_RAD_S) / self.hi / CONTROL_HZ
            self.slew = (-speed, speed)
        else:
            self.slew = (-4.0 / CONTROL_HZ, 5.0 / CONTROL_HZ)
        self.joint_ids = [int(self.m.joint(j).qposadr[0]) for j in JOINTS]
        self.body_ids = [self.m.body(name).id for name in (*LINKS, "item")]
        self.fingers = {}
        for link in LINKS:
            digit = next((i for i, n in enumerate(NAMES) if n in link), 5)
            for geom in np.flatnonzero(self.m.geom_bodyid == self.m.body(link).id):
                self.fingers[int(geom)] = digit
        self.bench, self.object = self.m.geom("bench").id, self.m.geom("item").id
        self.object_body = self.m.body("item").id
        self.item_geoms = set(np.flatnonzero(self.m.geom_bodyid == self.object_body))
        self.rim = np.asarray(sorted(self.item_geoms - {self.object}), dtype=int)
        self.contacts = Contacts(self.m, self.fingers, self.bench, self.item_geoms)
        self.reset()

    def reset(self):
        mj.mj_resetData(self.m, self.d)
        mj.mj_forward(self.m, self.d)
        self.request = self.hold_time = self.raised_time = 0.0
        self.highest = self.rest_time = 0.0
        self.ever_lifted = self.placed = self.lost = self.engaged = False
        self.unsupported = self.air_release = 0.0
        self.servo = np.zeros(6)
        self._measure()

    def _measure(self):
        self.contacts.read(self.d)
        self.touch = self.contacts.touch
        self.on_table = self.contacts.on_table
        self.opposed = self.contacts.opposed
        self.gap = clearance(self.m, self.d, self.spec["kind"], self.object, self.rim)
        self.height = max(0.0, self.gap)

    def step(self, axes, lift=0.0, *, on_substep=None):
        """Gravity and contacts move the item. Finite servo response is simulated
        downstream of the decoder, without modifying recorded O6 requests.

        For auditing only, on_substep(model, data) observes the contacts used
        by each just-completed solver substep. It must not mutate either input.
        """
        axes = np.asarray(axes, dtype=float)
        if axes.shape != (6,) or not np.isfinite(axes).all() or not np.isfinite(lift):
            raise ValueError("Expected six finite hand commands and one finite lift command")
        self.request += max(-0.00058, min(0.00058, LIFT * min(1.0, max(0.0, lift)) - self.request))
        self.d.ctrl[0] = self.request
        # A low-frequency glove may move several tenths in one update. Avoid
        # commanding a discontinuous spring equilibrium into a contact.
        self.servo += np.clip(np.clip(axes, 0.0, 1.0) - self.servo, *self.slew)
        self.d.ctrl[self.ctrl_ids] = self.hi * self.servo
        if on_substep is None:
            mj.mj_step(self.m, self.d, nstep=SUBSTEPS)
        else:
            for _ in range(SUBSTEPS):
                mj.mj_step(self.m, self.d)
                on_substep(self.m, self.d)
        # mj_step leaves derived kinematics at the start of the final substep.
        # Synchronize visible poses, forces and joint measurements at t[k].
        mj.mj_forward(self.m, self.d)
        self._measure()
        self.highest = max(self.highest, self.height)
        self.hold_time = self.hold_time + 1 / CONTROL_HZ if self.opposed else 0
        self.engaged |= self.hold_time >= 0.08
        self.raised_time = (
            self.raised_time + 1 / CONTROL_HZ
            if (self.opposed and not self.on_table and self.height >= 0.025)
            else 0
        )
        self.ever_lifted |= self.raised_time >= 0.20
        # Dropping the item from the air must not pass a place-and-release test
        # merely because it comes to rest on the table some time later.
        self.unsupported = (
            self.unsupported + 1 / CONTROL_HZ
            if (self.engaged and not self.opposed and not self.on_table and self.height > 0.012)
            else 0.0
        )
        self.air_release = (
            self.air_release + 1 / CONTROL_HZ
            if (
                self.engaged
                and not self.on_table
                and self.height > 0.003
                and self.contacts.totals["grip"] < TOUCH_N
            )
            else 0.0
        )
        self.lost |= self.unsupported >= 0.045 or self.air_release >= 0.015
        self.rest_time = (
            self.rest_time + 1 / CONTROL_HZ
            if (
                self.on_table
                and not self.touch
                and np.linalg.norm(self.d.qvel[-6:-3]) < 0.02
                and np.linalg.norm(self.d.qvel[-3:]) < 0.9
                and np.linalg.norm(self.d.xpos[self.object_body, :2]) < TARGET_RADIUS
            )
            else 0
        )
        self.placed = self.ever_lifted and not self.lost and self.rest_time >= 0.15

    def snapshot(self):
        ids = self.body_ids
        poses = np.column_stack((self.d.xpos[ids], self.d.xquat[ids])).round(6)
        measured = self.d.qpos[self.joint_ids] / self.hi
        tilt_cos = float(self.d.xmat[self.object_body, 8])
        symmetric = self.spec["kind"] == "sphere"
        tilt_deg = math.degrees(math.acos(min(1.0, max(-1.0, tilt_cos))))
        upright = None if symmetric else tilt_deg <= UPRIGHT_DEG
        return {
            **self.contacts.snapshot(self.d),
            "poses": poses.tolist(),
            "measured": measured.round(4).tolist(),
            "contact": sorted(self.touch),
            "onTable": self.on_table,
            "opposed": self.opposed,
            "lifted": bool(self.ever_lifted),
            "placed": bool(self.placed),
            "lost": bool(self.lost),
            "height": round(self.height * 1000, 1),
            "clearanceMm": round(self.gap * 1000, 4),
            "tiltCos": round(tilt_cos, 5),
            "tiltDeg": None if symmetric else round(tilt_deg, 2),
            "upright": upright,
            "uprightPlaced": bool(self.placed and (symmetric or upright)),
            "targetErrorMm": round(math.hypot(*self.d.xpos[self.object_body, :2]) * 1000, 3),
            "ratedSlew": bool(self.rated_slew),
            "condition": self.condition,
            "highest": round(self.highest * 1000, 1),
            "lift": round(float(self.d.qpos[0]) / LIFT, 4),
            "item": self.item,
        }
