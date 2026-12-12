"""Re-render synchronized front images from saved MuJoCo coordinates.

The image represents the simulator's contact geometry. No browser, camera
permissions, network service or physical camera are needed.
"""

import base64
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor

import mujoco as mj
import numpy as np

from .body import BodyWorld
from .hand.physics import bench_world

WIDTH, HEIGHT = 448, 336
VIEWS = {
    "body": ((0.09, 0, 0.65), 2.08, 117, -9),
    "wrist": ((0.36, -0.23, 0.77), 0.50, 80, -16),
    "hand": ((0.05, 0.02, 0.087), 0.342, 52, -26),
    "side": ((0.06, 0.02, 0.087), 0.342, 336, -22),
}


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(array):
    depth = array.ndim == 2
    header = struct.pack(
        ">IIBBBBB", array.shape[1], array.shape[0], 16 if depth else 8, 0 if depth else 2, 0, 0, 0
    )
    if depth:
        array = np.rint(np.clip(array * 1000, 0, 65535)).astype(">u2")
    raw = b"".join(b"\0" + row.tobytes() for row in array)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, 2))
        + _chunk(b"IEND", b"")
    )


def color(name):
    if name in ("item", "fixture") or name.startswith("rim"):
        return [0.97, 0.39, 0.13, 1]
    if name in ("floor", "bench"):
        return [0.34, 0.44, 0.48, 1]
    if any(token in name for token in ("distal", "roll_link", "hip_", "head", "rubber", "wrist")):
        return [0.22, 0.31, 0.34, 1]
    return [0.89, 0.88, 0.83, 1]


def calibration(scene):
    """Monoscopic MuJoCo frustum in the OpenCV pixel-centre convention."""
    cam = mj.mjv_averageCamera(*scene.camera)
    if cam.orthographic or scene.stereo or cam.frustum_center:
        raise ValueError("RGB-D 需要居中的单目透视投影")
    f = HEIGHT * cam.frustum_near / (cam.frustum_top - cam.frustum_bottom)
    cx = (WIDTH - 1) / 2
    cy = HEIGHT * cam.frustum_top / (cam.frustum_top - cam.frustum_bottom) - 0.5
    forward = cam.forward.astype(float)
    right = np.cross(forward, cam.up)
    forward /= np.linalg.norm(forward)
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    transform = np.eye(4)
    transform[:3, :] = np.column_stack((right, down, forward, cam.pos))
    return {
        "K": [[f, 0, cx], [0, f, cy], [0, 0, 1]],
        "cameraToWorld": transform.tolist(),
        "clipM": [cam.frustum_near, cam.frustum_far],
        "pixelFrame": "OpenCV",
        "depth": "axial_mm_uint16",
    }


class Camera:
    """OpenGL contexts stay on a dedicated thread, independent of the physics tick."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="mese-rgbd")
        self.scenes = {}

    def render(self, frame, view="hand", depth=False, *, metadata=None):
        if view not in VIEWS:
            raise ValueError("未知相机")
        body = view in ("body", "wrist")
        # Only the lateral perturbation changes fixed transforms. Profiles
        # that affect actuator limits reuse the standard geometry.
        item = frame["world"]["item"]
        preset = (
            "lateral-offset" if frame["world"].get("condition") == "lateral-offset" else "nominal"
        )
        key = "body" if body else (item, preset)
        if key not in self.scenes:
            if len(self.scenes) >= 3:
                self.scenes.pop(next(iter(self.scenes)))[1].close()
            world = BodyWorld() if body else bench_world(item, preset)
            self.scenes[key] = (world, mj.Renderer(world.m, height=HEIGHT, width=WIDTH))
        world, renderer = self.scenes[key]
        if body:
            world.restore_fixture(frame["body"]["fixture"])
        world.d.qpos[:] = frame["qpos"]["body" if body else "hand"]
        mj.mj_forward(world.m, world.d)
        opt = mj.MjvOption()
        opt.geomgroup[:] = 1
        cam = mj.MjvCamera()
        cam.lookat[:], cam.distance, cam.azimuth, cam.elevation = VIEWS[view]
        renderer.update_scene(world.d, cam, scene_option=opt)
        if metadata is not None:
            metadata.update(calibration(renderer.scene))
            metadata["fovy"] = float(world.m.vis.global_.fovy)
            metadata["world"] = "body" if body else "hand"
        for g in renderer.scene.geoms[: renderer.scene.ngeom]:
            if g.objtype == mj.mjtObj.mjOBJ_GEOM:
                g.rgba[:] = color(world.m.geom(g.objid).name)
        light = renderer.scene.lights[0]
        light.ambient[:] = [0.54, 0.55, 0.57]
        light.diffuse[:] = [0.54, 0.51, 0.46]
        light.specular[:] = [0.22, 0.22, 0.22]
        if depth:
            renderer.enable_depth_rendering()
        try:
            return png(renderer.render())
        finally:
            if depth:
                renderer.disable_depth_rendering()

    def pair(self, frame, view, depth=True):
        image = {
            "width": WIDTH,
            "height": HEIGHT,
            "view": view,
            "geometry": "collision",
            "camera": VIEWS.get(view),
        }
        image["rgbPng"] = base64.b64encode(self.render(frame, view, metadata=image)).decode()
        if depth:
            image["depthMmPng"] = base64.b64encode(self.render(frame, view, True)).decode()
        return image

    def close(self):
        def clean():
            for _, renderer in self.scenes.values():
                renderer.close()
            self.scenes.clear()

        self.pool.submit(clean).result()
        self.pool.shutdown()
