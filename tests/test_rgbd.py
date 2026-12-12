"""Calibrated sensor images. No access to a physical camera."""

import base64
import tempfile
import unittest
import zlib

import numpy as np

from mese.camera import VIEWS, Camera
from mese.runtime import Runtime


def decode_mm(packet):
    image = base64.b64decode(packet["depthMmPng"], validate=True)
    # The local encoder emits a single IDAT and no PNG row filters.
    assert image[24:26] == bytes([16, 0])
    size = int.from_bytes(image[33:37], "big")
    scanlines = zlib.decompress(image[41 : 41 + size])
    rows = np.frombuffer(scanlines, dtype=np.uint8).reshape(packet["height"], -1)
    assert not np.any(rows[:, 0])
    return rows[:, 1:].copy().view(">u2")


class CalibrationTests(unittest.TestCase):
    def test_pixel_centers_reconstruct_floor(self):
        with tempfile.TemporaryDirectory() as data:
            runtime = Runtime(data, False)
            camera = Camera()
            try:
                for view in VIEWS:
                    packet = camera.pool.submit(camera.pair, runtime.frame, view).result()
                    depth = decode_mm(packet)
                    K = np.array(packet["K"])
                    T = np.array(packet["cameraToWorld"])
                    R = T[:3, :3]
                    self.assertAlmostEqual(np.linalg.det(R), 1, places=6)
                    self.assertTrue(np.allclose(R.T @ R, np.eye(3), atol=1e-6))
                    self.assertEqual(depth.shape, (336, 448))
                    v, u = np.indices(depth.shape)
                    rays = np.stack([u, v, np.ones_like(u)], axis=2) @ np.linalg.inv(K).T
                    z_mm = (rays @ R.T)[:, :, 2] * depth + 1000 * T[2, 3]
                    # Bottom-right crop is unobstructed in all four home views.
                    err = np.max(np.abs(z_mm[-40:, -30:]))
                    self.assertLess(err, 0.5, (view, err))
                    self.assertEqual(
                        packet["world"], "hand" if view in ("hand", "side") else "body"
                    )
            finally:
                camera.close()
                runtime.close()
