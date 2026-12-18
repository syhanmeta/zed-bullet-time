"""Reference values for tests/js/btmath.test.mjs, computed with bt/geometry.py.

    PYTHONPATH=.deps python tests/js/btmath_expected.py > tests/js/btmath_expected.json

tests/test_export_web.py::test_btmath_fixture_is_current regenerates these and fails
if bt/geometry.py (or bundle.CameraInfo.scaled) drifted from the committed fixture.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bt import geometry as G  # noqa: E402
from bt.bundle import CameraInfo  # noqa: E402


def _m(a):
    return [[float(v) for v in row] for row in np.asarray(a, dtype=np.float64)]


def _v(a):
    return [float(v) for v in np.asarray(a, dtype=np.float64).ravel()]


def build():
    pivot = [0.0, 0.0, -3.0]  # captures/demo + captures/ring4 pivot
    cam0 = G.CV_TO_GL  # single camera: world = cam0's OpenGL frame
    ring_cam2 = [[-1.0, 0.0, 0.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 1.0, -6.0], [0, 0, 0, 1]]

    look_at = []
    for eye, target, up in [
        ([1.0, 2.0, 3.0], [0.0, 0.0, -3.0], None),
        ([0.0, 5.0, -3.0 + 1e-4], [0.0, 0.0, -3.0], None),  # near-vertical, normal branch
        ([5e-10, 5.0, -3.0], [0.0, 0.0, -3.0], None),  # |f x up| < 1e-9 -> fallback branch
        ([0.0, -2.0, -3.0], [0.0, 0.0, -3.0], None),  # straight up, fallback
        ([0.3, 1.1, 0.4], [0.5, 0.2, -3.0], [0.1, 1.0, 0.2]),  # custom (non-unit) up
    ]:
        T = G.look_at(eye, target) if up is None else G.look_at(eye, target, np.asarray(up))
        look_at.append({"eye": eye, "target": target, "up": up, "pose": _m(T)})

    orbit_params = []
    for eye, pv in [([1.2, 0.7, -0.5], [0.5, 0.2, -3.0]), ([0.0, 0.0, 0.0], pivot), ([-2.0, -1.0, -5.0], pivot)]:
        orbit_params.append({"eye": eye, "pivot": pv, "rae": list(G.orbit_params(eye, pv))})

    orbit_ref = []
    for name, ref, yaw, pitch, rs in [
        ("cam0_sweep_plus", cam0, 24.9, 0.0, 1.0),
        ("cam0_sweep_minus", cam0, -20.5, 3.0, 1.0),
        ("cam0_back", cam0, 196.0, 10.0, 1.0),
        ("cam0_clamp", cam0, 30.0, 120.0, 1.0),
        ("ring_cam2", ring_cam2, 90.0, -15.0, 0.8),
    ]:
        T = G.orbit_from_reference(np.asarray(ref, dtype=np.float64), pivot, yaw, pitch, rs)
        orbit_ref.append({"name": name, "ref": _m(ref), "pivot": pivot, "yaw": yaw, "pitch": pitch,
                          "radius_scale": rs, "pose": _m(T), "view": _m(G.CV_TO_GL @ G.invert_pose(T)),
                          "inv": _m(G.invert_pose(T))})

    # Reference camera with an off-centre principal point and fx != fy (like a real ZED 2i).
    full = CameraInfo(id="cam0", width=1280, height=720, fx=700.3, fy=698.1, cx=650.2, cy=355.7)
    web = full.scaled(480, 270)
    pose = G.orbit_from_reference(cam0, pivot, 12.0, 5.0)
    pts = np.array([[0.4, 0.1, -2.9], [0.9, -0.3, -3.4], [0.2, 0.6, -2.5], [-0.7, 0.35, -3.6]])
    pc = G.transform_points(G.invert_pose(pose), pts)
    u, v, z = G.project_points(pc, full.fx, full.fy, full.cx, full.cy)
    uw, vw, _ = G.project_points(pc, web.fx, web.fy, web.cx, web.cy)
    projection = {
        "full": {k: getattr(full, k) for k in ("width", "height", "fx", "fy", "cx", "cy")},
        "web": {k: getattr(web, k) for k in ("width", "height", "fx", "fy", "cx", "cy")},
        "pose": _m(pose), "points": _m(pts), "u": _v(u), "v": _v(v), "z": _v(z), "u_web": _v(uw), "v_web": _v(vw),
    }

    # unproject_depth + transform_points for one pixel of the web camera (what the vertex shader does)
    depth = np.zeros((web.height, web.width), np.float32)
    depth[100, 200] = 2.5
    p_cam, _ = G.unproject_depth(depth, web.fx, web.fy, web.cx, web.cy)
    unproject = {"u": 200, "v": 100, "z": 2.5, "pose": _m(pose),
                 "world": _v(G.transform_points(pose, p_cam.astype(np.float64)))}

    return {"look_at": look_at, "orbit_params": orbit_params, "orbit_from_reference": orbit_ref,
            "projection": projection, "unproject": unproject}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(build(), indent=1) + "\n")
