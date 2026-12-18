"""Synthetic ZED-like RGB-D takes, so the whole pipeline runs without hardware.

Ray-casts a small analytic scene (a jumping figure, a spinning ball, a checker
floor and a striped cylindrical studio wall) from one or more virtual ZED 2i
cameras placed on a ring around the subject. Output is a normal take
(see bundle.py), indistinguishable in format from a real capture.

    python -m bt mock --out captures/demo                 # single ZED 2i
    python -m bt mock --out captures/ring --cameras 4     # 4-camera 360 rig
"""
from __future__ import annotations

import argparse
import math
from typing import List, Tuple

import numpy as np

from .bundle import CameraInfo, Take
from .geometry import look_at, orbit_eye

PIVOT = np.array([0.0, 0.0, -3.0])
FLOOR_Y = -1.0
WALL_R = 6.0
WALL_TOP = 3.0
LIGHT = np.array([0.4, 0.8, 0.5]) / np.linalg.norm([0.4, 0.8, 0.5])


# ------------------------------------------------------------------- scene
# Synthetic skeleton, shaped like the ZED SDK body-tracking output (world metres).
# Joint names follow the subject's own left/right (the figure faces +Z, i.e. cam0).
SKELETON_FORMAT = "MOCK_16"
SKELETON_NAMES = [
    "pelvis", "chest", "neck", "head",
    "left_shoulder", "left_elbow", "left_hand",
    "right_shoulder", "right_elbow", "right_hand",
    "left_hip", "left_knee", "left_foot",
    "right_hip", "right_knee", "right_foot",
]
SKELETON_BONES = [
    [0, 1], [1, 2], [2, 3], [2, 4], [4, 5], [5, 6], [2, 7], [7, 8], [8, 9],
    [0, 10], [10, 11], [11, 12], [0, 13], [13, 14], [14, 15],
]


def _pose(t: float, duration: float):
    """Joint positions (world) of the animated performer at time t (s)."""
    # one jump centred in the clip -> the natural freeze moment
    s = min(1.0, max(0.0, (t - 0.3 * duration) / (0.4 * duration)))
    lift = 0.45 * math.sin(math.pi * s)
    raise_amt = math.sin(math.pi * s)  # arms go up during the jump
    twist = math.radians(25.0) * math.sin(2 * math.pi * t / duration)
    base = PIVOT + np.array([0.0, lift, 0.0])
    c, s_ = math.cos(twist), math.sin(twist)

    def at(p):  # body-local offset -> world (twist about the vertical axis)
        return base + np.array([c * p[0] + s_ * p[2], p[1], -s_ * p[0] + c * p[2]])

    j = {
        "pelvis": at([0.0, -0.05, 0.0]),
        "chest": at([0.0, 0.33, 0.0]),
        "neck": at([0.0, 0.58, 0.0]),
        "head": at([0.0, 0.76, 0.0]),
    }
    for side, name in ((1.0, "left"), (-1.0, "right")):  # +X is the figure's left
        shoulder = np.array([side * 0.33, 0.45, 0.0])
        ang = math.radians(15.0 + 140.0 * raise_amt)  # 0 = hanging down
        dirv = np.array([side * math.sin(ang), -math.cos(ang), 0.0])
        j[name + "_shoulder"] = at(shoulder)
        j[name + "_elbow"] = at(shoulder + 0.26 * dirv)
        j[name + "_hand"] = at(shoulder + 0.52 * dirv)
        j[name + "_hip"] = at([side * 0.15, -0.30, 0.0])
        j[name + "_knee"] = at([side * 0.15, -0.52, 0.0])
        j[name + "_foot"] = at([side * 0.15, -0.86 + 0.25 * raise_amt, 0.08])
    return j


def skeleton(t: float, duration: float) -> List[List[float]]:
    j = _pose(t, duration)
    return [[round(float(v), 5) for v in j[n]] for n in SKELETON_NAMES]


def _figure(t: float, duration: float) -> List[Tuple[np.ndarray, float, Tuple[int, int, int], str]]:
    """Spheres (centre, radius, rgb, tag) of the animated subject at time t (s)."""
    j = _pose(t, duration)
    out = [
        (j["pelvis"], 0.30, (210, 70, 50), "torso"),
        (j["chest"], 0.27, (230, 120, 40), "chest"),
        (j["head"], 0.17, (240, 200, 170), "head"),
        (j["left_knee"], 0.14, (40, 60, 140), "leg"),
        (j["right_knee"], 0.14, (40, 60, 140), "leg"),
        (j["left_foot"], 0.12, (30, 30, 30), "foot"),
        (j["right_foot"], 0.12, (30, 30, 30), "foot"),
    ]
    for name in ("left", "right"):
        out.append((j[name + "_elbow"], 0.09, (230, 120, 40), "arm"))
        out.append((j[name + "_hand"], 0.08, (240, 200, 170), "hand"))
    # a ball circling the performer
    ba = 2 * math.pi * t / duration * 1.5
    ball = PIVOT + np.array([0.85 * math.sin(ba), -0.2 + 0.5 * abs(math.sin(2.5 * ba)), 0.85 * math.cos(ba)])
    out.append((ball, 0.14, (250, 220, 40), "ball"))
    return out


def _ray_spheres(o, d, spheres):
    """Nearest sphere hit for rays o + t*d (d unnormalised, t = camera Z depth)."""
    n = d.shape[0]
    best_t = np.full(n, np.inf)
    best_i = np.full(n, -1)
    a = np.einsum("ij,ij->i", d, d)
    for i, (c, r, _, _) in enumerate(spheres):
        oc = o - c
        b = 2.0 * (d @ oc)
        cc = float(oc @ oc) - r * r
        disc = b * b - 4.0 * a * cc
        ok = disc >= 0
        t = np.full(n, np.inf)
        t[ok] = (-b[ok] - np.sqrt(disc[ok])) / (2.0 * a[ok])
        t[t <= 1e-3] = np.inf
        closer = t < best_t
        best_t[closer] = t[closer]
        best_i[closer] = i
    return best_t, best_i


def render_view(cam: CameraInfo, t: float, duration: float, rng=None, noise: bool = True):
    """Return (rgb uint8, depth_m float32 (0 = invalid), subject mask bool) for one camera."""
    w, h = cam.width, cam.height
    vs, us = np.mgrid[0:h, 0:w]
    dc = np.stack([(us - cam.cx) / cam.fx, (vs - cam.cy) / cam.fy, np.ones_like(us, float)], -1).reshape(-1, 3)
    R = cam.pose[:3, :3]
    o = cam.pose[:3, 3]
    d = dc @ R.T  # world directions with unit camera-Z component -> t == depth

    spheres = _figure(t, duration)
    t_sph, i_sph = _ray_spheres(o, d, spheres)

    # floor (y = FLOOR_Y)
    with np.errstate(divide="ignore", invalid="ignore"):
        t_floor = (FLOOR_Y - o[1]) / d[:, 1]
        p_floor = o + t_floor[:, None] * d
    t_floor[(t_floor <= 1e-3) | ~np.isfinite(t_floor) | (np.hypot(p_floor[:, 0] - PIVOT[0], p_floor[:, 2] - PIVOT[2]) > WALL_R)] = np.inf

    # studio wall: inside of a vertical cylinder around the pivot
    ox, oz = o[0] - PIVOT[0], o[2] - PIVOT[2]
    a = d[:, 0] ** 2 + d[:, 2] ** 2
    b = 2 * (ox * d[:, 0] + oz * d[:, 2])
    c = ox * ox + oz * oz - WALL_R * WALL_R
    disc = b * b - 4 * a * c
    with np.errstate(divide="ignore", invalid="ignore"):
        t_wall = (-b + np.sqrt(np.maximum(disc, 0))) / (2 * a)
    yw = o[1] + t_wall * d[:, 1]
    t_wall[(disc < 0) | (t_wall <= 1e-3) | (yw > WALL_TOP) | (yw < FLOOR_Y)] = np.inf

    t_all = np.stack([t_sph, t_floor, t_wall], 1)
    kind = np.argmin(t_all, 1)
    depth = t_all[np.arange(len(kind)), kind]
    hit = np.isfinite(depth)
    p = o + np.where(hit, depth, 0)[:, None] * d

    color = np.zeros((len(depth), 3))
    color[:] = (25, 28, 35)  # "sky": no depth, like a ZED beyond range
    # spheres
    m = hit & (kind == 0)
    if m.any():
        idx = i_sph[m]
        centers = np.array([s[0] for s in spheres])[idx]
        radii = np.array([s[1] for s in spheres])[idx]
        base = np.array([s[2] for s in spheres], float)[idx]
        nrm = (p[m] - centers) / radii[:, None]
        tags = np.array([s[3] for s in spheres])[idx]
        local = nrm
        # stripes on torso/chest, checker on the ball, so rotation is readable
        stripe = (np.floor((p[m][:, 1] - PIVOT[1]) * 12) % 2 == 0) & np.isin(tags, ["torso", "chest"])
        base[stripe] *= 0.65
        ballm = tags == "ball"
        if ballm.any():
            lon = np.arctan2(local[ballm, 0], local[ballm, 2]) + t * 6.0
            lat = np.arcsin(np.clip(local[ballm, 1], -1, 1))
            chk = (np.floor(lon / (math.pi / 4)) + np.floor(lat / (math.pi / 4))) % 2 == 0
            bb = base[ballm]
            bb[chk] = (40, 90, 220)
            base[ballm] = bb
        face = (tags == "head") & (local[:, 2] > 0.75)  # a nose-ish mark facing +Z
        base[face] = (200, 40, 60)
        shade = 0.35 + 0.65 * np.clip(nrm @ LIGHT, 0, 1)
        color[m] = base * shade[:, None]
    # floor checker
    m = hit & (kind == 1)
    if m.any():
        chk = (np.floor(p[m][:, 0] / 0.5) + np.floor(p[m][:, 2] / 0.5)) % 2 == 0
        col = np.where(chk[:, None], [[200, 200, 190]], [[90, 95, 100]]).astype(float)
        r = np.hypot(p[m][:, 0] - PIVOT[0], p[m][:, 2] - PIVOT[2])
        col *= (1.0 - 0.5 * np.clip(r / WALL_R, 0, 1))[:, None]
        color[m] = col
    # wall stripes coloured by angle around the pivot (shows orbit direction)
    m = hit & (kind == 2)
    if m.any():
        ang = np.degrees(np.arctan2(p[m][:, 0] - PIVOT[0], p[m][:, 2] - PIVOT[2])) % 360
        hue = ang / 360.0
        rgb = np.stack([0.5 + 0.5 * np.cos(2 * np.pi * (hue + k / 3.0)) for k in range(3)], 1)
        band = (np.floor(ang / 15.0) % 2 == 0)[:, None]
        tick = (np.abs(((p[m][:, 1] - FLOOR_Y) % 1.0) - 0.5) < 0.02)[:, None]
        col = 255 * rgb * np.where(band, 0.85, 0.55)
        col = np.where(tick, 240.0, col)
        color[m] = col

    depth = np.where(hit, depth, 0.0)
    subject = hit & (kind == 0)
    if noise and rng is not None:
        z = depth
        depth = z * (1.0 + rng.normal(0.0, 0.002, z.shape) * np.maximum(z, 0.5))
        drop = rng.random(z.shape) < 0.004
        depth[drop] = 0.0
        depth[~hit] = 0.0
        color = color + rng.normal(0.0, 2.0, color.shape)
    rgb = np.clip(color, 0, 255).astype(np.uint8).reshape(h, w, 3)
    return rgb, depth.astype(np.float32).reshape(h, w), subject.reshape(h, w)


def ring_cameras(
    count: int, width: int, height: int, radius: float = 3.0, elevation_deg: float = 0.0
) -> List[CameraInfo]:
    """ZED 2i-like cameras evenly spaced around the pivot; cam0 sits on +Z."""
    fx = 0.41 * width  # ~ZED 2i HD720 rectified focal length, scaled
    cams = []
    for k in range(count):
        eye = orbit_eye(PIVOT, radius, 360.0 * k / count, elevation_deg)
        pose = look_at(eye, PIVOT)
        cams.append(
            CameraInfo(
                id="cam%d" % k,
                width=width,
                height=height,
                fx=fx,
                fy=fx,
                cx=(width - 1) / 2.0,
                cy=(height - 1) / 2.0,
                world_from_cam=pose.tolist(),
                serial=None,
                model="ZED2i-mock",
            )
        )
    return cams


def generate(
    out,
    frames: int = 60,
    fps: float = 30.0,
    cameras: int = 1,
    width: int = 640,
    height: int = 360,
    radius: float = 3.0,
    elevation_deg: float = 0.0,
    seed: int = 0,
    noise: bool = True,
    name: str = None,
    progress: bool = False,
) -> Take:
    cams = ring_cameras(cameras, width, height, radius, elevation_deg)
    take = Take.create(
        out,
        name=name or "mock",
        source="mock",
        fps=fps,
        cameras=cams,
        pivot=PIVOT.tolist(),
        extra={"generator": "bt.mock_capture", "seed": seed, "noise": noise},
    )
    take.set_body_info(SKELETON_FORMAT, SKELETON_BONES, SKELETON_NAMES)
    duration = frames / float(fps)
    for f in range(frames):
        t = f / float(fps)
        for ci, cam in enumerate(cams):
            rng = np.random.default_rng(seed * 100003 + f * 101 + ci)
            rgb, depth, mask = render_view(cam, t, duration, rng, noise)
            take.write_frame(cam.id, f, rgb, depth, mask, timestamp_ms=t * 1000.0)
        take.write_bodies(f, [{"id": 0, "keypoints": skeleton(t, duration), "confidence": [99.0] * len(SKELETON_NAMES)}])
        if progress and (f % 10 == 0 or f == frames - 1):
            print("  frame %d/%d" % (f + 1, frames), flush=True)
    take.save_meta()
    return take


# --------------------------------------------------------------------- CLI
def register(subparsers) -> None:
    p = subparsers.add_parser("mock", help="generate a synthetic ZED-like take (no hardware)")
    p.add_argument("--out", required=True, help="take directory to create")
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--cameras", type=int, default=1, help="number of ring cameras (1 = single ZED 2i)")
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=360)
    p.add_argument("--radius", type=float, default=3.0, help="camera distance to subject (m)")
    p.add_argument("--elevation", type=float, default=0.0, help="ring camera elevation (deg)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--clean", action="store_true", help="no simulated sensor noise")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    take = generate(
        args.out,
        frames=args.frames,
        fps=args.fps,
        cameras=args.cameras,
        width=args.width,
        height=args.height,
        radius=args.radius,
        elevation_deg=args.elevation,
        seed=args.seed,
        noise=not args.clean,
        progress=True,
    )
    print("wrote %d frames x %d camera(s) to %s" % (take.frame_count, len(take.cameras), take.root))
    return 0
