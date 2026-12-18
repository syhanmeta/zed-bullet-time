"""Geometry helpers: unprojection, orbit cameras, point splatting, depth meshes.

Conventions (shared with every other module, see DESIGN.md):
  * camera frame: OpenCV (x right, y down, z forward), metres
  * world frame : right-handed, Y up, metres
  * poses       : 4x4 ``world_from_cam`` matrices (camera frame -> world)
  * depth       : Z along the optical axis (what the ZED SDK's MEASURE.DEPTH returns),
                  0 / NaN = invalid
  * pixel (u, v): u = column, v = row, integer = pixel centre (OpenCV)
"""
from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

import numpy as np

# Maps an OpenCV camera frame to an OpenGL-style frame (x right, y up, z back).
CV_TO_GL = np.diag([1.0, -1.0, -1.0, 1.0])
WORLD_UP = np.array([0.0, 1.0, 0.0])


# --------------------------------------------------------------------- basics
def transform_points(T: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Apply a 4x4 rigid transform to (N,3) points."""
    T = np.asarray(T, dtype=np.float64)
    p = np.asarray(pts, dtype=np.float64)
    return p @ T[:3, :3].T + T[:3, 3]


def invert_pose(T: np.ndarray) -> np.ndarray:
    T = np.asarray(T, dtype=np.float64)
    R = T[:3, :3]
    t = T[:3, 3]
    out = np.eye(4)
    out[:3, :3] = R.T
    out[:3, 3] = -R.T @ t
    return out


def unproject_depth(
    depth_m: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
    stride: int = 1,
) -> Tuple[np.ndarray, np.ndarray]:
    """Depth map -> camera-frame points.

    Returns ``(points (N,3) float32, valid (h',w') bool)`` where the grid is the
    strided pixel grid ``depth[::stride, ::stride]`` and points are listed in
    row-major order of the valid grid cells (so ``rgb[::s, ::s][valid]`` gives
    their colours).
    """
    d = np.asarray(depth_m, dtype=np.float32)[::stride, ::stride]
    h, w = d.shape
    vs, us = np.mgrid[0:h, 0:w]
    us = us * stride
    vs = vs * stride
    valid = np.isfinite(d) & (d > 0)
    z = d[valid].astype(np.float64)
    x = (us[valid] - cx) * z / fx
    y = (vs[valid] - cy) * z / fy
    return np.stack([x, y, z], axis=1).astype(np.float32), valid


def project_points(
    pts_cam: np.ndarray, fx: float, fy: float, cx: float, cy: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Camera-frame points -> (u, v, z) (float, no rounding, no culling)."""
    p = np.asarray(pts_cam, dtype=np.float64)
    z = p[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = fx * p[:, 0] / z + cx
        v = fy * p[:, 1] / z + cy
    return u, v, z


# ------------------------------------------------------------------- cameras
def look_at(eye, target, up=WORLD_UP) -> np.ndarray:
    """world_from_cam (OpenCV camera) for a camera at ``eye`` looking at ``target``."""
    eye = np.asarray(eye, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    up = np.asarray(up, dtype=np.float64)
    f = target - eye
    n = np.linalg.norm(f)
    if n < 1e-12:
        raise ValueError("eye and target coincide")
    f /= n
    r = np.cross(f, up)
    if np.linalg.norm(r) < 1e-9:  # looking straight up/down: pick any right vector
        r = np.cross(f, np.array([0.0, 0.0, 1.0]))
    r /= np.linalg.norm(r)
    d = np.cross(f, r)  # image "down"
    T = np.eye(4)
    T[:3, 0] = r
    T[:3, 1] = d
    T[:3, 2] = f
    T[:3, 3] = eye
    return T


def orbit_params(eye, pivot) -> Tuple[float, float, float]:
    """(radius m, azimuth deg, elevation deg) of ``eye`` around ``pivot`` (Y-up world).

    azimuth 0 = +Z side of the pivot, increasing towards +X.
    """
    d = np.asarray(eye, dtype=np.float64) - np.asarray(pivot, dtype=np.float64)
    r = float(np.linalg.norm(d))
    if r < 1e-12:
        return 0.0, 0.0, 0.0
    az = math.degrees(math.atan2(d[0], d[2]))
    el = math.degrees(math.asin(max(-1.0, min(1.0, d[1] / r))))
    return r, az, el


def orbit_eye(pivot, radius: float, azimuth_deg: float, elevation_deg: float) -> np.ndarray:
    a = math.radians(azimuth_deg)
    e = math.radians(elevation_deg)
    p = np.asarray(pivot, dtype=np.float64)
    return p + radius * np.array([math.cos(e) * math.sin(a), math.sin(e), math.cos(e) * math.cos(a)])


def orbit_pose(pivot, radius: float, azimuth_deg: float, elevation_deg: float) -> np.ndarray:
    """world_from_cam of an orbit camera looking at ``pivot``."""
    return look_at(orbit_eye(pivot, radius, azimuth_deg, elevation_deg), pivot)


def orbit_from_reference(
    reference_pose: np.ndarray,
    pivot,
    yaw_deg: float = 0.0,
    pitch_deg: float = 0.0,
    radius_scale: float = 1.0,
) -> np.ndarray:
    """Orbit camera expressed as an offset from a reference camera.

    yaw/pitch = 0 reproduces a camera at the reference camera's position looking
    at the pivot. This is how bullet-time timelines are expressed (see timeline.py).
    """
    r, az, el = orbit_params(np.asarray(reference_pose)[:3, 3], pivot)
    el2 = max(-89.0, min(89.0, el + pitch_deg))
    return orbit_pose(pivot, r * radius_scale, az + yaw_deg, el2)


# ------------------------------------------------------------- point clouds
def take_point_cloud(take, frame: int, stride: int = 1, use_mask: bool = False):
    """Fuse every camera of ``take`` at ``frame`` into world-space points.

    Returns ``(points (N,3) float32 world metres, colors (N,3) uint8, cam_index (N,) int16)``.
    """
    pts_all, col_all, idx_all = [], [], []
    for ci, cam in enumerate(take.cameras):
        depth = take.read_depth_m(cam.id, frame)
        rgb = take.read_rgb(cam.id, frame)
        if use_mask:
            m = take.read_mask(cam.id, frame)
            if m is not None:
                depth = np.where(m, depth, 0.0).astype(np.float32)
        pts, valid = unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride)
        cols = rgb[::stride, ::stride][valid]
        pts_all.append(transform_points(cam.pose, pts).astype(np.float32))
        col_all.append(cols)
        idx_all.append(np.full(len(pts), ci, dtype=np.int16))
    if not pts_all:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8), np.zeros((0,), np.int16)
    return np.concatenate(pts_all), np.concatenate(col_all), np.concatenate(idx_all)


def render_points(
    pts_world: np.ndarray,
    colors: np.ndarray,
    world_from_cam: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
    width: int,
    height: int,
    splat: int = 1,
    near: float = 0.05,
    background=(0, 0, 0),
    depth_tol: float = 0.0,
    priority: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Z-buffered point splatting from a virtual camera.

    ``splat`` = half-size in pixels of the square each point covers (0 = 1 px).
    ``depth_tol`` (relative, e.g. 0.05): among the samples landing on a pixel, every one
    within ``(1 + depth_tol) * nearest depth`` counts as the same surface and the one
    closest to its own pixel centre wins (ties: nearer). 0 = plain nearest-wins z-buffer.
    With ``splat`` > 0 and no tolerance, the nearer neighbour always wins on a slanted
    surface, which shifts it by ``splat`` px towards its near side (and noisy depth picks
    random neighbours), so even the capture pose would not reproduce the capture image.
    ``priority`` (N,) optional, lower wins among same-surface samples after the splat rank,
    e.g. the distance of each point's source camera to the virtual camera (multi-camera
    takes: the camera that best matches the view supplies the colour). Needs ``depth_tol``.
    Returns ``(rgb uint8 HxWx3, depth float32 HxW (0 = empty), holes bool HxW)``.
    """
    pc = transform_points(invert_pose(world_from_cam), pts_world)
    z = pc[:, 2]
    keep = z > near
    pc = pc[keep]
    z = z[keep]
    cols = np.asarray(colors)[keep]
    prio = np.zeros(len(z)) if priority is None else np.asarray(priority, dtype=np.float64)[keep]
    u = np.round(fx * pc[:, 0] / z + cx).astype(np.int64)
    v = np.round(fy * pc[:, 1] / z + cy).astype(np.int64)

    rgb = np.empty((height * width, 3), dtype=np.uint8)
    rgb[:] = np.asarray(background, dtype=np.uint8)
    depth = np.zeros(height * width, dtype=np.float32)
    if len(z) == 0:
        return rgb.reshape(height, width, 3), depth.reshape(height, width), np.ones((height, width), bool)

    offs = range(-int(splat), int(splat) + 1)
    us, vs, zs, ids, ranks = [], [], [], [], []
    base_ids = np.arange(len(z))
    for dv in offs:
        for du in offs:
            us.append(u + du)
            vs.append(v + dv)
            zs.append(z)
            ids.append(base_ids)
            ranks.append(np.full(len(z), du * du + dv * dv, dtype=np.int64))
    U = np.concatenate(us)
    V = np.concatenate(vs)
    Z = np.concatenate(zs)
    I = np.concatenate(ids)
    Rk = np.concatenate(ranks)
    inb = (U >= 0) & (U < width) & (V >= 0) & (V < height)
    U, V, Z, I, Rk = U[inb], V[inb], Z[inb], I[inb], Rk[inb]

    def first_per_pixel(order: np.ndarray) -> np.ndarray:
        pix_s = pix[order]
        first = np.ones(len(order), dtype=bool)
        first[1:] = pix_s[1:] != pix_s[:-1]
        return order[first]

    if len(Z):
        pix = V * width + U
        sel = first_per_pixel(np.lexsort((Z, pix)))  # by pixel, then nearest first
        if depth_tol > 0:
            zmin = np.full(height * width, np.inf)
            zmin[pix[sel]] = Z[sel]
            cand = np.nonzero(Z <= zmin[pix] * (1.0 + float(depth_tol)))[0]
            # same surface: the sample nearest its own pixel centre wins, then priority, then depth
            P = prio[I[cand]]
            sel = first_per_pixel(cand[np.lexsort((Z[cand], P, Rk[cand], pix[cand]))])
        rgb[pix[sel]] = cols[I[sel]]
        depth[pix[sel]] = Z[sel]
    depth = depth.reshape(height, width)
    return rgb.reshape(height, width, 3), depth, depth <= 0


# --------------------------------------------------------------- depth mesh
def filter_depth_edges(depth_m: np.ndarray, max_rel_jump: float = 0.04) -> np.ndarray:
    """Invalidate 'flying pixels' on depth discontinuities (stereo edge artefacts)."""
    d = np.asarray(depth_m, dtype=np.float32).copy()
    d[~(np.isfinite(d) & (d > 0))] = 0.0
    h, w = d.shape
    padded = np.pad(d, 1)
    bad = np.zeros(d.shape, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            nb = padded[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w]
            both = (d > 0) & (nb > 0)
            with np.errstate(divide="ignore", invalid="ignore"):
                jump = np.abs(d - nb) / np.minimum(d, nb)
            # drop the *farther* pixel of a discontinuous pair (keeps the foreground edge)
            bad |= both & (jump > max_rel_jump) & (d > nb)
    d[bad] = 0.0
    return d


def mesh_from_depth(
    depth_m: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
    stride: int = 2,
    max_rel_jump: float = 0.05,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Triangulate a depth map into a camera-frame mesh.

    Returns ``(vertices (N,3) float32, uvs (N,2) float32, faces (M,3) uint32)``.
    UVs follow the glTF convention (origin top-left, v down), so the RGB image can
    be used as the texture unchanged. Triangles are wound counter-clockwise as seen
    from the capturing camera (front faces point at the camera). Triangles that
    touch invalid depth or span a relative depth jump > ``max_rel_jump`` are dropped.
    """
    full_h, full_w = np.asarray(depth_m).shape
    d = np.asarray(depth_m, dtype=np.float64)[::stride, ::stride]
    h, w = d.shape
    valid = np.isfinite(d) & (d > 0)
    d = np.where(valid, d, 0.0)
    vs, us = np.mgrid[0:h, 0:w]
    us = us * stride
    vs = vs * stride
    x = (us - cx) * d / fx
    y = (vs - cy) * d / fy
    verts = np.stack([x, y, d], axis=-1).reshape(-1, 3)
    uvs = np.stack([(us + 0.5) / full_w, (vs + 0.5) / full_h], axis=-1).reshape(-1, 2)

    idx = np.arange(h * w).reshape(h, w)
    a = idx[:-1, :-1].ravel()
    b = idx[:-1, 1:].ravel()
    c = idx[1:, :-1].ravel()
    e = idx[1:, 1:].ravel()
    tris = np.concatenate([np.stack([a, c, b], 1), np.stack([b, c, e], 1)])
    zf = d.ravel()
    tz = zf[tris]
    ok = np.all(tz > 0, axis=1)
    zmin = np.where(ok, tz.min(axis=1), 1.0)
    zmax = tz.max(axis=1)
    ok &= (zmax - zmin) / zmin <= max_rel_jump
    tris = tris[ok]

    used = np.zeros(h * w, dtype=bool)
    used[tris.ravel()] = True
    remap = -np.ones(h * w, dtype=np.int64)
    remap[used] = np.arange(int(used.sum()))
    return (
        verts[used].astype(np.float32),
        uvs[used].astype(np.float32),
        remap[tris].astype(np.uint32),
    )


def subject_pivot(points_world: np.ndarray, fallback: Optional[Sequence[float]] = None) -> np.ndarray:
    """Robust centre (per-axis median) of subject points; fallback if empty."""
    if len(points_world) == 0:
        return np.asarray(fallback if fallback is not None else (0.0, 0.0, -2.0), dtype=np.float64)
    return np.median(np.asarray(points_world, dtype=np.float64), axis=0)
