"""3DGS / 4DGS export: anisotropic depth-disk Gaussian Splatting PLY sequence + manifest.

    python -m bt export-gs --take captures/demo [--out <take>/gs] [--format 4dgs|3dgs]
           [--stride 1] [--every 1] [--max-rel-jump 0.05]
           [--scale-mult 0.75] [--normal-scale 0.15] [--opacity 0.95] [--matte-only]
           [--mode sweep|orbit] [--orbit-deg D] [--freeze F] [--orbit-seconds 3]
           [--pitch 0] [--progress]

Writes ``<out>/frames/frame_%06d.ply`` (standard binary little-endian 3DGS PLY in
world space: right-handed, +Y up, metres — see DESIGN.md) and ``<out>/manifest.json``
(bullet-time plan, world camera poses, per-frame timestamps and splat stats).

When ``--format 4dgs`` (the default), also writes a Nerfstudio / 4DGS / gsplat
compatible ``<out>/transforms.json`` using the OpenGL camera convention
(``transform_matrix = world_from_cam @ CV_TO_GL``: +X right, +Y up, -Z forward),
normalised timestamps ``time`` in ``[0, 1]``, RGB/depth/mask references, and
``ply_file_path`` pointing at the freeze-frame PLY for direct initialisation.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from bisect import bisect_left
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

import numpy as np

from . import geometry as G
from .bundle import Take
from .timeline import MODES, bullet_time_plan, default_mode, default_orbit_deg, freeze_shots

MANIFEST_FORMAT = "zed-bullet-time-gs/1"
GS_FORMATS = ("3dgs", "4dgs")

# Zeroth-order spherical harmonics constant: 1 / (2 * sqrt(pi))
SH_C0 = 0.28209479177387814

# Standard 3DGS vertex layout (17 x float32 = 68 bytes per Gaussian splat)
PLY_PROPERTIES = (
    "x", "y", "z",
    "nx", "ny", "nz",
    "f_dc_0", "f_dc_1", "f_dc_2",
    "opacity",
    "scale_0", "scale_1", "scale_2",
    "rot_0", "rot_1", "rot_2", "rot_3",
)
PLY_DTYPE = np.dtype([(name, "<f4") for name in PLY_PROPERTIES])

_PLY_TYPE_MAP = {
    "char": "<i1", "int8": "<i1",
    "uchar": "<u1", "uint8": "<u1",
    "short": "<i2", "int16": "<i2",
    "ushort": "<u2", "uint16": "<u2",
    "int": "<i4", "int32": "<i4",
    "uint": "<u4", "uint32": "<u4",
    "float": "<f4", "float32": "<f4",
    "double": "<f8", "float64": "<f8",
}


# --------------------------------------------------------------- math helpers
def rgb_to_sh_dc(rgb: np.ndarray) -> np.ndarray:
    """Convert 8-bit sRGB ``(..., 3)`` uint8 values to 0th-order SH DC coefficients (float32)."""
    return ((np.asarray(rgb, dtype=np.float64) / 255.0 - 0.5) / SH_C0).astype(np.float32)


def sh_dc_to_rgb(f_dc: np.ndarray) -> np.ndarray:
    """Convert 0th-order SH DC coefficients back to ``[0, 1]`` float32 RGB."""
    return np.clip(np.asarray(f_dc, dtype=np.float64) * SH_C0 + 0.5, 0.0, 1.0).astype(np.float32)


def opacity_to_logit(opacity: float) -> float:
    """Map an opacity probability ``p`` in ``(0, 1)`` to log-odds ``log(p / (1 - p))``."""
    p = float(opacity)
    if not math.isfinite(p) or not (0.0 < p < 1.0):
        raise ValueError("opacity must be strictly inside (0, 1), got %r" % (opacity,))
    return math.log(p / (1.0 - p))


def logit_to_opacity(logit) -> np.ndarray:
    """Sigmoid inverse of ``opacity_to_logit``."""
    x = np.asarray(logit, dtype=np.float64)
    return 1.0 / (1.0 + np.exp(-np.clip(x, -80.0, 80.0)))


def depth_normals_cam(
    depth_m: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
    stride: int = 1,
    max_rel_jump: float = 0.05,
) -> np.ndarray:
    """Per-pixel unit surface normals in the OpenCV camera frame from depth finite differences.

    Computes ``dP/dv x dP/du`` (= ``-(dP/du x dP/dv)``) on ``depth_m[::stride, ::stride]``
    using central differences where both continuous neighbours are valid and falling back
    to one-sided differences at boundaries/edges. Normals are oriented to face the camera
    (``n_cam . P_cam < 0``, matching ``n_cam.z < 0`` on front-facing surfaces); boundaries
    or isolated pixels with no usable finite difference fall back to ``(0, 0, -1)``.

    Returns an ``(h', w', 3)`` float32 array aligned with ``depth_m[::stride, ::stride]``.
    """
    stride = max(1, int(stride))
    d = np.asarray(depth_m, dtype=np.float64)[::stride, ::stride]
    h, w = d.shape
    valid = np.isfinite(d) & (d > 0.0)
    z = np.where(valid, d, 0.0)

    vs, us = np.mgrid[0:h, 0:w]
    us = us.astype(np.float64) * stride
    vs = vs.astype(np.float64) * stride
    pts = np.stack([(us - cx) * z / fx, (vs - cy) * z / fy, z], axis=-1)

    jump_tol = float(max_rel_jump) * stride if (max_rel_jump is not None and max_rel_jump > 0.0) else np.inf

    # Horizontal finite differences dP/du
    dp_du = np.zeros((h, w, 3), dtype=np.float64)
    has_l = np.zeros((h, w), dtype=bool)
    has_r = np.zeros((h, w), dtype=bool)
    if w >= 2:
        both_x = valid[:, :-1] & valid[:, 1:]
        if np.isfinite(jump_tol):
            zmin_x = np.minimum(z[:, :-1], z[:, 1:])
            with np.errstate(divide="ignore", invalid="ignore"):
                rel_x = np.abs(z[:, 1:] - z[:, :-1]) / np.where(both_x, zmin_x, 1.0)
            cont_x = both_x & (rel_x <= jump_tol)
        else:
            cont_x = both_x
        has_r[:, :-1] = cont_x
        has_l[:, 1:] = cont_x
        diff_x = pts[:, 1:] - pts[:, :-1]
        # Adding forward (P[c+1]-P[c]) and backward (P[c]-P[c-1]) yields central (P[c+1]-P[c-1])
        dp_du[:, :-1] += np.where(cont_x[..., None], diff_x, 0.0)
        dp_du[:, 1:] += np.where(cont_x[..., None], diff_x, 0.0)
    has_du = has_l | has_r

    # Vertical finite differences dP/dv
    dp_dv = np.zeros((h, w, 3), dtype=np.float64)
    has_u = np.zeros((h, w), dtype=bool)
    has_d = np.zeros((h, w), dtype=bool)
    if h >= 2:
        both_y = valid[:-1, :] & valid[1:, :]
        if np.isfinite(jump_tol):
            zmin_y = np.minimum(z[:-1, :], z[1:, :])
            with np.errstate(divide="ignore", invalid="ignore"):
                rel_y = np.abs(z[1:, :] - z[:-1, :]) / np.where(both_y, zmin_y, 1.0)
            cont_y = both_y & (rel_y <= jump_tol)
        else:
            cont_y = both_y
        has_d[:-1, :] = cont_y
        has_u[1:, :] = cont_y
        diff_y = pts[1:, :] - pts[:-1, :]
        dp_dv[:-1, :] += np.where(cont_y[..., None], diff_y, 0.0)
        dp_dv[1:, :] += np.where(cont_y[..., None], diff_y, 0.0)
    has_dv = has_u | has_d

    # dP/dv x dP/du = -(dP/du x dP/dv), which naturally faces the camera in OpenCV frame
    n = np.cross(dp_dv, dp_du)
    length = np.linalg.norm(n, axis=-1)
    ok = valid & has_du & has_dv & np.isfinite(length) & (length > 1e-12)

    normals = np.zeros((h, w, 3), dtype=np.float64)
    normals[..., 2] = -1.0
    normals[ok] = n[ok] / length[ok, None]

    # Guarantee every valid normal faces the camera origin (dot(n, -P) >= 0)
    dot_p = np.einsum("ijk,ijk->ij", normals, pts)
    flip = ok & ((dot_p > 0.0) | ((dot_p == 0.0) & (normals[..., 2] > 0.0)))
    normals[flip] = -normals[flip]
    return normals.astype(np.float32)


def normals_to_quaternions(normals: np.ndarray) -> np.ndarray:
    """Unit quaternions ``(w, x, y, z)`` aligning local ``+Z (0, 0, 1)`` to each normal.

    Handles the antiparallel ``(0, 0, -1)`` case with a 180-deg X rotation ``(0, 1, 0, 0)``
    and uses a cancellation-free identity for ``n_z < 0`` so near-antiparallel vectors
    keep full precision with zero NaNs.
    """
    n = np.asarray(normals, dtype=np.float64).reshape(-1, 3)
    count = len(n)
    if count == 0:
        return np.zeros((0, 4), dtype=np.float32)

    norms = np.linalg.norm(n, axis=1)
    good = np.isfinite(norms) & (norms > 1e-12)
    u = np.zeros_like(n)
    u[:, 2] = 1.0
    u[good] = n[good] / norms[good, None]

    nx, ny, nz = u[:, 0], u[:, 1], u[:, 2]
    # For nz < 0, 1 + nz = (nx^2 + ny^2) / (1 - nz) avoids catastrophic cancellation
    xy2 = nx * nx + ny * ny
    one_plus_nz = np.where(nz >= 0.0, 1.0 + nz, xy2 / np.maximum(1.0 - nz, 1.0))

    q = np.zeros((count, 4), dtype=np.float64)
    anti = one_plus_nz <= 1e-30
    reg = ~anti

    if np.any(reg):
        s = np.sqrt(2.0 * one_plus_nz[reg])
        q[reg, 0] = 0.5 * s         # w
        q[reg, 1] = -ny[reg] / s    # x
        q[reg, 2] = nx[reg] / s     # y
        q[reg, 3] = 0.0             # z
        qn = np.linalg.norm(q[reg], axis=1, keepdims=True)
        q[reg] /= qn

    if np.any(anti):
        # 180-deg rotation around +X maps (0, 0, 1) -> (0, 0, -1)
        q[anti, 0] = 0.0
        q[anti, 1] = 1.0
        q[anti, 2] = 0.0
        q[anti, 3] = 0.0

    return q.astype(np.float32)


def quat_to_rot(quats: np.ndarray) -> np.ndarray:
    """Convert ``(w, x, y, z)`` unit quaternion(s) to 3x3 rotation matrix/matrices (3DGS convention)."""
    q = np.asarray(quats, dtype=np.float64)
    single = q.ndim == 1
    q = q.reshape(-1, 4)
    norms = np.linalg.norm(q, axis=1, keepdims=True)
    q = q / np.where(norms > 1e-12, norms, 1.0)
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]

    R = np.empty((len(q), 3, 3), dtype=np.float64)
    R[:, 0, 0] = 1.0 - 2.0 * (y * y + z * z)
    R[:, 0, 1] = 2.0 * (x * y - w * z)
    R[:, 0, 2] = 2.0 * (x * z + w * y)
    R[:, 1, 0] = 2.0 * (x * y + w * z)
    R[:, 1, 1] = 1.0 - 2.0 * (x * x + z * z)
    R[:, 1, 2] = 2.0 * (y * z - w * x)
    R[:, 2, 0] = 2.0 * (x * z - w * y)
    R[:, 2, 1] = 2.0 * (y * z + w * x)
    R[:, 2, 2] = 1.0 - 2.0 * (x * x + y * y)
    return R[0] if single else R


def camera_to_opengl(world_from_cam) -> np.ndarray:
    """Convert an OpenCV ``world_from_cam`` pose to Nerfstudio/OpenGL convention (+X right, +Y up, -Z forward)."""
    return np.asarray(world_from_cam, dtype=np.float64).reshape(4, 4) @ G.CV_TO_GL


# ----------------------------------------------------------- PLY binary codec
def pack_splats(
    positions: np.ndarray,
    normals: np.ndarray,
    f_dc: np.ndarray,
    opacity: np.ndarray,
    scales: np.ndarray,
    rotations: np.ndarray,
) -> np.ndarray:
    """Pack Gaussian splat attributes into a contiguous ``PLY_DTYPE`` structured array."""
    pos = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
    n = len(pos)
    nrm = np.asarray(normals, dtype=np.float32).reshape(-1, 3)
    dc = np.asarray(f_dc, dtype=np.float32).reshape(-1, 3)
    op = np.asarray(opacity, dtype=np.float32).reshape(-1)
    sc = np.asarray(scales, dtype=np.float32).reshape(-1, 3)
    rot = np.asarray(rotations, dtype=np.float32).reshape(-1, 4)
    if not (len(nrm) == len(dc) == len(op) == len(sc) == len(rot) == n):
        raise ValueError("splat attribute array lengths do not match (%d)" % n)
    arr = np.empty(n, dtype=PLY_DTYPE)
    if n:
        arr["x"], arr["y"], arr["z"] = pos[:, 0], pos[:, 1], pos[:, 2]
        arr["nx"], arr["ny"], arr["nz"] = nrm[:, 0], nrm[:, 1], nrm[:, 2]
        arr["f_dc_0"], arr["f_dc_1"], arr["f_dc_2"] = dc[:, 0], dc[:, 1], dc[:, 2]
        arr["opacity"] = op
        arr["scale_0"], arr["scale_1"], arr["scale_2"] = sc[:, 0], sc[:, 1], sc[:, 2]
        arr["rot_0"], arr["rot_1"], arr["rot_2"], arr["rot_3"] = rot[:, 0], rot[:, 1], rot[:, 2], rot[:, 3]
    return arr


def _as_ply_array(splats: Union[np.ndarray, Mapping[str, np.ndarray]]) -> np.ndarray:
    """Coerce a structured array or dict of splat arrays to a contiguous ``PLY_DTYPE`` array."""
    if isinstance(splats, np.ndarray):
        if splats.dtype == PLY_DTYPE:
            return np.ascontiguousarray(splats)
        if splats.dtype.names is not None and all(k in splats.dtype.names for k in PLY_PROPERTIES):
            out = np.empty(len(splats), dtype=PLY_DTYPE)
            for k in PLY_PROPERTIES:
                out[k] = splats[k]
            return out
        raise ValueError("structured array must contain all 3DGS PLY properties %r" % (PLY_PROPERTIES,))
    if isinstance(splats, Mapping):
        if all(k in splats for k in PLY_PROPERTIES):
            n = len(splats["x"])
            out = np.empty(n, dtype=PLY_DTYPE)
            for k in PLY_PROPERTIES:
                col = np.asarray(splats[k], dtype="<f4").reshape(-1)
                if len(col) != n:
                    raise ValueError("property %r length %d != %d" % (k, len(col), n))
                out[k] = col
            return out
        pos_key = "positions" if "positions" in splats else "xyz"
        return pack_splats(
            splats[pos_key],
            splats["normals"],
            splats["f_dc"],
            splats["opacity"],
            splats["scales"],
            splats["rotations"],
        )
    raise TypeError("splats must be a structured numpy array or mapping, got %s" % type(splats).__name__)


def _ply_header(vertex_count: int) -> bytes:
    lines = [
        "ply",
        "format binary_little_endian 1.0",
        "element vertex %d" % int(vertex_count),
    ]
    for prop in PLY_PROPERTIES:
        lines.append("property float %s" % prop)
    lines.append("end_header")
    return ("\n".join(lines) + "\n").encode("ascii")


def write_gs_ply(path, splats: Union[np.ndarray, Mapping[str, np.ndarray]]) -> int:
    """Write a standard binary little-endian 3DGS PLY file atomically. Returns bytes written."""
    arr = _as_ply_array(splats)
    header = _ply_header(len(arr))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as fp:
        fp.write(header)
        if len(arr):
            arr.tofile(fp)
    tmp.replace(path)
    return len(header) + len(arr) * PLY_DTYPE.itemsize


def read_gs_ply(path) -> np.ndarray:
    """Read and validate a binary little-endian 3DGS PLY file into a structured numpy array."""
    raw = Path(path).read_bytes()
    marker = b"end_header\n"
    idx = raw.find(marker)
    if idx < 0:
        marker = b"end_header\r\n"
        idx = raw.find(marker)
    if idx < 0:
        raise ValueError("PLY file %s missing end_header" % path)

    header_text = raw[:idx].decode("ascii")
    payload = raw[idx + len(marker):]
    lines = [line.strip() for line in header_text.splitlines() if line.strip()]
    if not lines or lines[0] != "ply":
        raise ValueError("PLY file %s does not start with 'ply'" % path)

    fmt_ok = False
    vertex_count: Optional[int] = None
    in_vertex = False
    fields: List[Tuple[str, str]] = []

    for line in lines[1:]:
        parts = line.split()
        kw = parts[0]
        if kw == "comment":
            continue
        if kw == "format":
            if len(parts) < 3 or parts[1] != "binary_little_endian":
                raise ValueError("unsupported PLY format in %s: %r" % (path, line))
            fmt_ok = True
        elif kw == "element":
            if len(parts) != 3:
                raise ValueError("malformed element line in %s: %r" % (path, line))
            if parts[1] == "vertex":
                vertex_count = int(parts[2])
                if vertex_count < 0:
                    raise ValueError("negative vertex count in %s" % path)
                in_vertex = True
            else:
                in_vertex = False
        elif kw == "property":
            if not in_vertex:
                continue
            if len(parts) != 3 or parts[1] == "list":
                raise ValueError("unsupported vertex property in %s: %r" % (path, line))
            ptype, pname = parts[1], parts[2]
            if ptype not in _PLY_TYPE_MAP:
                raise ValueError("unsupported PLY property type %r in %s" % (ptype, path))
            fields.append((pname, _PLY_TYPE_MAP[ptype]))

    if not fmt_ok or vertex_count is None or not fields:
        raise ValueError("incomplete PLY header in %s" % path)

    dtype = np.dtype(fields)
    expected_bytes = vertex_count * dtype.itemsize
    if len(payload) != expected_bytes:
        raise ValueError(
            "PLY payload length mismatch in %s: got %d bytes, expected %d (%d vertices x %d B)"
            % (path, len(payload), expected_bytes, vertex_count, dtype.itemsize)
        )
    return np.frombuffer(payload, dtype=dtype, count=vertex_count).copy()


def view_angle_overlap_mask(
    cam_idx: int,
    pts_world: np.ndarray,
    normals_world: np.ndarray,
    cameras: list,
    depths: list,
    overlap_tol: float = 0.06,
    angle_margin: float = 0.05,
) -> np.ndarray:
    """Boolean mask of points from ``cameras[cam_idx]`` kept after multi-camera overlap culling.

    Each world point is projected into every other camera ``j != cam_idx``. If another camera
    ``j`` sees the same surface point within ``overlap_tol`` relative depth error AND has a
    strictly better view-quality score (``cos / distance`` for front-facing points, tie-broken
    deterministically by lower camera index ``j < cam_idx``), the redundant point from
    ``cam_idx`` is dropped. Using a single scalar score per camera induces a strict total
    order across all cameras, preventing 3+ camera Condorcet holes. Points visible to only
    one camera are always kept.
    """
    tol = float(overlap_tol)
    if not math.isfinite(tol) or tol < 0.0:
        raise ValueError("overlap_tol must be finite and >= 0, got %r" % (overlap_tol,))
    n = len(pts_world)
    keep = np.ones(n, dtype=bool)
    if n == 0 or len(cameras) <= 1 or tol == 0.0:
        return keep

    pts = np.asarray(pts_world, dtype=np.float64)
    nrm = np.asarray(normals_world, dtype=np.float64)
    pos_i = np.asarray(cameras[cam_idx].position, dtype=np.float64)
    vi = pos_i - pts
    di = np.linalg.norm(vi, axis=1)
    cos_i = np.einsum("ij,ij->i", nrm, vi / np.maximum(di, 1e-9)[:, None])
    score_i = np.where(cos_i > 0.0, cos_i / np.maximum(di, 1e-3), cos_i)

    for j, cam_j in enumerate(cameras):
        if j == cam_idx:
            continue
        dj_map = depths[j]
        if dj_map is None:
            continue
        active = np.nonzero(keep)[0]
        if len(active) == 0:
            break
        pa = pts[active]
        pc_j = G.transform_points(G.invert_pose(cam_j.pose), pa)
        zj = pc_j[:, 2]
        in_front = zj > 0.05
        if not np.any(in_front):
            continue
        u = np.round(cam_j.fx * pc_j[:, 0] / np.where(in_front, zj, 1.0) + cam_j.cx).astype(np.int64)
        v = np.round(cam_j.fy * pc_j[:, 1] / np.where(in_front, zj, 1.0) + cam_j.cy).astype(np.int64)
        h_j, w_j = dj_map.shape
        inb = in_front & (u >= 0) & (u < w_j) & (v >= 0) & (v < h_j)
        if not np.any(inb):
            continue
        sub_idx = np.nonzero(inb)[0]
        sampled_d = dj_map[v[sub_idx], u[sub_idx]].astype(np.float64)
        z_sub = zj[sub_idx]
        z_min = np.minimum(z_sub, sampled_d)
        same_surf = (sampled_d > 0.0) & (np.abs(z_sub - sampled_d) <= tol * z_min)
        if not np.any(same_surf):
            continue
        hit_sub = sub_idx[same_surf]
        hit_glob = active[hit_sub]
        pos_j = np.asarray(cam_j.position, dtype=np.float64)
        vj = pos_j - pts[hit_glob]
        dj_dist = np.linalg.norm(vj, axis=1)
        cos_j = np.einsum("ij,ij->i", nrm[hit_glob], vj / np.maximum(dj_dist, 1e-9)[:, None])
        score_j = np.where(cos_j > 0.0, cos_j / np.maximum(dj_dist, 1e-3), cos_j)
        si_val = score_i[hit_glob]
        j_wins = (score_j > si_val) | ((score_j == si_val) & (j < cam_idx))
        if np.any(j_wins):
            keep[hit_glob[j_wins]] = False
    return keep


# ----------------------------------------------------------- splat generation
def frame_splats(
    take: Take,
    frame: int,
    stride: int = 1,
    max_rel_jump: float = 0.05,
    scale_mult: float = 0.75,
    normal_scale: float = 0.15,
    opacity: float = 0.95,
    matte_only: bool = False,
    dedup_overlap: bool = False,
    overlap_tol: float = 0.06,
) -> np.ndarray:
    """Build fused world-space anisotropic depth-disk 3DGS splats for all cameras at ``frame``."""
    stride = int(stride)
    if stride < 1:
        raise ValueError("stride must be >= 1, got %r" % (stride,))
    if not math.isfinite(max_rel_jump) or max_rel_jump < 0.0:
        raise ValueError("max_rel_jump must be >= 0, got %r" % (max_rel_jump,))
    if not math.isfinite(scale_mult) or scale_mult <= 0.0:
        raise ValueError("scale_mult must be > 0, got %r" % (scale_mult,))
    if not math.isfinite(normal_scale) or normal_scale <= 0.0:
        raise ValueError("normal_scale must be > 0, got %r" % (normal_scale,))
    if not math.isfinite(overlap_tol) or overlap_tol < 0.0:
        raise ValueError("overlap_tol must be finite and >= 0, got %r" % (overlap_tol,))
    op_logit = opacity_to_logit(opacity)
    log_normal_scale = math.log(float(normal_scale))

    filtered_depths: List[np.ndarray] = []
    for cam in take.cameras:
        depth = take.read_depth_m(cam.id, frame)
        if max_rel_jump > 0.0:
            depth = G.filter_depth_edges(depth, max_rel_jump)
        else:
            depth = np.where(np.isfinite(depth) & (depth > 0.0), depth, 0.0).astype(np.float32)
        if matte_only:
            mask = take.read_mask(cam.id, frame)
            if mask is not None:
                depth = np.where(mask, depth, 0.0).astype(np.float32)
        filtered_depths.append(depth)

    chunks: List[np.ndarray] = []
    for ci, (cam, depth) in enumerate(zip(take.cameras, filtered_depths)):
        pts_cam, valid = G.unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride)
        n_pts = len(pts_cam)
        if n_pts == 0:
            continue

        rgb = take.read_rgb(cam.id, frame)[::stride, ::stride][valid]
        n_cam = depth_normals_cam(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride, max_rel_jump)[valid]

        pose = cam.pose
        pts_world = G.transform_points(pose, pts_cam).astype(np.float32)

        # Rotate camera normals to world space and re-normalise defensively
        n_world = n_cam.astype(np.float64) @ pose[:3, :3].T
        n_len = np.linalg.norm(n_world, axis=1)
        ok_n = np.isfinite(n_len) & (n_len > 1e-12)
        n_world_unit = np.zeros_like(n_world)
        n_world_unit[:, 1] = 1.0
        n_world_unit[ok_n] = n_world[ok_n] / n_len[ok_n, None]

        if dedup_overlap and len(take.cameras) > 1:
            keep = view_angle_overlap_mask(
                ci, pts_world, n_world_unit, take.cameras, filtered_depths, overlap_tol=overlap_tol
            )
            if not np.any(keep):
                continue
            pts_cam = pts_cam[keep]
            pts_world = pts_world[keep]
            n_world_unit = n_world_unit[keep]
            rgb = rgb[keep]
            n_pts = len(pts_cam)

        n_world_f32 = n_world_unit.astype(np.float32)
        quats = normals_to_quaternions(n_world_unit)

        z = pts_cam[:, 2].astype(np.float64)
        f_eff = math.sqrt(float(cam.fx) * float(cam.fy))
        radius = np.maximum(1e-5, float(scale_mult) * float(stride) * z / f_eff)
        log_r = np.log(radius)
        log_t = log_r + log_normal_scale
        scales = np.stack([log_r, log_r, log_t], axis=1).astype(np.float32)

        f_dc = rgb_to_sh_dc(rgb)
        op_arr = np.full(n_pts, op_logit, dtype=np.float32)
        chunks.append(pack_splats(pts_world, n_world_f32, f_dc, op_arr, scales, quats))

    if not chunks:
        return np.empty(0, dtype=PLY_DTYPE)
    if len(chunks) == 1:
        return chunks[0]
    return np.concatenate(chunks)


# --------------------------------------------------------------- export helpers
def take_id(take: Take) -> str:
    """Asset-safe take identifier (folder name, matching export_unreal)."""
    raw = Path(take.root).resolve().name or take.name
    return re.sub(r"[^A-Za-z0-9_]", "_", raw) or "take"


def select_frames(plan, every: int = 1) -> Tuple[List[int], Dict[int, int]]:
    """Capture frames to export and plan-frame -> exported-frame mapping (nearest, ties lower)."""
    freeze = freeze_shots(plan)[0].capture_frame
    referenced = sorted({s.capture_frame for s in plan})
    every = max(1, int(every))
    exported = sorted({f for f in referenced if (f - freeze) % every == 0} | {freeze})
    mapping = {}
    for f in referenced:
        i = bisect_left(exported, f)
        cands = exported[max(0, i - 1):i + 1]
        mapping[f] = min(cands, key=lambda e: (abs(e - f), e))
    return exported, mapping


def _rel_or_abs(target: Path, start: Path) -> str:
    """Relative POSIX path from ``start`` to ``target`` (absolute POSIX fallback across drives)."""
    t = Path(os.path.abspath(str(target)))
    s = Path(os.path.abspath(str(start)))
    try:
        return Path(os.path.relpath(str(t), str(s))).as_posix()
    except ValueError:
        return t.as_posix()


def build_transforms(
    take: Take,
    exported: List[int],
    frame_times: Dict[int, Tuple[float, float]],
    out_dir: Path,
    freeze_frame: int,
) -> Dict[str, Any]:
    """Build Nerfstudio / 4DGS ``transforms.json`` using OpenGL camera poses."""
    cam0 = take.cameras[0]
    frames: List[Dict[str, Any]] = []
    for f in exported:
        time_s, time_norm = frame_times[f]
        ply_rel = "frames/frame_%06d.ply" % f
        for cam in take.cameras:
            rgb_path = take.frame_path(cam.id, f, "rgb")
            depth_path = take.frame_path(cam.id, f, "depth")
            mask_path = take.frame_path(cam.id, f, "mask")
            entry: Dict[str, Any] = {
                "file_path": _rel_or_abs(rgb_path, out_dir),
                "transform_matrix": [[float(v) for v in row] for row in camera_to_opengl(cam.pose)],
                "time": round(float(time_norm), 6),
                "time_s": round(float(time_s), 6),
                "capture_frame": int(f),
                "camera_id": cam.id,
                "ply_file": ply_rel,
                "fl_x": float(cam.fx),
                "fl_y": float(cam.fy),
                "cx": float(cam.cx),
                "cy": float(cam.cy),
                "w": int(cam.width),
                "h": int(cam.height),
            }
            if depth_path.is_file():
                entry["depth_file_path"] = _rel_or_abs(depth_path, out_dir)
            if mask_path.is_file():
                entry["mask_path"] = _rel_or_abs(mask_path, out_dir)
            frames.append(entry)

    return {
        "camera_model": "OPENCV",
        "fl_x": float(cam0.fx),
        "fl_y": float(cam0.fy),
        "cx": float(cam0.cx),
        "cy": float(cam0.cy),
        "w": int(cam0.width),
        "h": int(cam0.height),
        "k1": 0.0,
        "k2": 0.0,
        "p1": 0.0,
        "p2": 0.0,
        "depth_unit_scale_factor": float(take.depth_scale_mm) / 1000.0,
        "ply_file_path": "frames/frame_%06d.ply" % int(freeze_frame),
        "frames": frames,
    }


def _atomic_json(path: Path, data: Dict[str, Any], indent: int = 1) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------- export
def export_gs(
    take,
    out=None,
    stride: int = 1,
    every: int = 1,
    max_rel_jump: float = 0.05,
    mode: Optional[str] = None,
    orbit_deg: Optional[float] = None,
    freeze: Optional[int] = None,
    orbit_seconds: float = 3.0,
    pitch: float = 0.0,
    gs_format: str = "4dgs",
    scale_mult: float = 0.75,
    normal_scale: float = 0.15,
    opacity: float = 0.95,
    matte_only: bool = False,
    dedup_overlap: bool = False,
    overlap_tol: float = 0.06,
    progress: bool = False,
) -> Dict[str, Any]:
    """Export 3DGS / 4DGS PLY sequence + manifest (+ transforms.json for 4dgs).

    ``take`` may be a ``Take`` instance or a take directory path. Returns the manifest dict.
    """
    if not isinstance(take, Take):
        take = Take.load(take)
    if take.frame_count <= 0 or not take.cameras:
        raise ValueError("take %s has no frames/cameras" % take.root)
    if gs_format not in GS_FORMATS:
        raise ValueError("format must be one of %s, got %r" % (GS_FORMATS, gs_format))
    stride = int(stride)
    if stride < 1:
        raise ValueError("stride must be >= 1, got %r" % (stride,))
    every = int(every)
    if every < 1:
        raise ValueError("every must be >= 1, got %r" % (every,))
    if not math.isfinite(max_rel_jump) or max_rel_jump < 0.0:
        raise ValueError("max_rel_jump must be >= 0, got %r" % (max_rel_jump,))
    if not math.isfinite(scale_mult) or scale_mult <= 0.0:
        raise ValueError("scale_mult must be > 0, got %r" % (scale_mult,))
    if not math.isfinite(normal_scale) or normal_scale <= 0.0:
        raise ValueError("normal_scale must be > 0, got %r" % (normal_scale,))
    if not math.isfinite(overlap_tol) or overlap_tol < 0.0:
        raise ValueError("overlap_tol must be finite and >= 0, got %r" % (overlap_tol,))
    opacity_to_logit(opacity)  # validate early before touching disk

    if mode is None:
        mode = default_mode(len(take.cameras))
    if orbit_deg is None:
        orbit_deg = default_orbit_deg(mode)

    plan = bullet_time_plan(
        take.frame_count,
        freeze,
        mode=mode,
        orbit_deg=orbit_deg,
        fps=take.fps,
        orbit_seconds=orbit_seconds,
        pitch_deg=pitch,
    )
    exported, mapping = select_frames(plan, every)
    freeze_frame = freeze_shots(plan)[0].capture_frame

    out_dir = Path(out) if out is not None else Path(take.root) / "gs"
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    # Remove stale PLY frames from any previous export in the same folder
    keep = {"frame_%06d.ply" % f for f in exported}
    for old in frames_dir.glob("frame_*.ply"):
        if old.name not in keep:
            old.unlink()

    # Compute per-frame timestamps (seconds and normalised [0, 1])
    raw_times = [float(take.frame_time_s(f)) for f in exported]
    t0 = raw_times[0]
    t_span = raw_times[-1] - t0
    frame_times: Dict[int, Tuple[float, float]] = {}
    for i, (f, ts) in enumerate(zip(exported, raw_times)):
        if t_span > 1e-12:
            tnorm = (ts - t0) / t_span
        elif len(exported) > 1:
            tnorm = i / float(len(exported) - 1)
        else:
            tnorm = 0.0
        frame_times[f] = (ts, min(1.0, max(0.0, tnorm)))

    frames_meta: List[Dict[str, Any]] = []
    total_bytes = 0
    for k, f in enumerate(exported):
        name = "frame_%06d" % f
        splats = frame_splats(
            take,
            f,
            stride=stride,
            max_rel_jump=max_rel_jump,
            scale_mult=scale_mult,
            normal_scale=normal_scale,
            opacity=opacity,
            matte_only=matte_only,
            dedup_overlap=dedup_overlap,
            overlap_tol=overlap_tol,
        )
        nbytes = write_gs_ply(frames_dir / (name + ".ply"), splats)
        total_bytes += nbytes
        ts, tnorm = frame_times[f]
        frames_meta.append({
            "capture_frame": int(f),
            "time_s": round(float(ts), 6),
            "time_norm": round(float(tnorm), 6),
            "file": "frames/%s.ply" % name,
            "splat_count": int(len(splats)),
            "bytes": int(nbytes),
        })
        if progress:
            print(
                "  frame %d/%d (capture %d, %d splats, %.2f MB)"
                % (k + 1, len(exported), f, len(splats), nbytes / 1e6),
                flush=True,
            )

    ref = take.cameras[0].pose
    plan_entries: List[Dict[str, Any]] = []
    for s in plan:
        pose = G.orbit_from_reference(ref, take.pivot, s.yaw_deg, s.pitch_deg)
        plan_entries.append({
            "t": s.t,
            "capture_frame": mapping[s.capture_frame],
            "source_frame": s.capture_frame,
            "phase": s.phase,
            "yaw_deg": round(s.yaw_deg, 4),
            "pitch_deg": round(s.pitch_deg, 4),
            "world_from_cam": [[float(v) for v in row] for row in pose],
        })

    transforms_path = out_dir / "transforms.json"
    if gs_format == "4dgs":
        transforms = build_transforms(take, exported, frame_times, out_dir, freeze_frame)
        _atomic_json(transforms_path, transforms, indent=1)
        transforms_file: Optional[str] = "transforms.json"
    else:
        if transforms_path.exists():
            transforms_path.unlink()
        transforms_file = None

    manifest: Dict[str, Any] = {
        "format": MANIFEST_FORMAT,
        "take": take_id(take),
        "take_name": take.name,
        "fps": float(take.fps),
        "units": "m",
        "coordinate_system": "RH_Y_UP",
        "gs_format": gs_format,
        "transforms_file": transforms_file,
        "ply_schema": list(PLY_PROPERTIES),
        "frames": frames_meta,
        "plan": plan_entries,
        "plan_meta": {
            "mode": mode,
            "orbit_deg": float(orbit_deg),
            "freeze_frame": int(freeze_frame),
            "orbit_frames": len(freeze_shots(plan)),
            "pitch_deg": float(pitch),
            "orbit_seconds": float(orbit_seconds),
            "every": int(every),
            "stride": int(stride),
            "max_rel_jump": float(max_rel_jump),
            "scale_mult": float(scale_mult),
            "normal_scale": float(normal_scale),
            "opacity": float(opacity),
            "matte_only": bool(matte_only),
            "dedup_overlap": bool(dedup_overlap),
            "overlap_tol": float(overlap_tol),
            "reference_camera": take.cameras[0].id,
            "cameras": [c.id for c in take.cameras],
        },
        "cameras": [c.to_json() for c in take.cameras],
        "pivot": [float(v) for v in take.pivot],
        "world_up": [float(v) for v in take.world_up],
        "total_ply_bytes": int(total_bytes),
    }
    _atomic_json(out_dir / "manifest.json", manifest, indent=1)
    return manifest


# --------------------------------------------------------------------- CLI
def register(subparsers) -> None:
    p = subparsers.add_parser(
        "export-gs",
        help="take -> 3DGS / 4DGS Gaussian Splatting PLY sequence + manifest",
    )
    p.add_argument("--take", required=True, help="take directory (contains take.json)")
    p.add_argument("--out", default=None, help="output directory (default <take>/gs)")
    p.add_argument("--stride", type=int, default=1, help="depth pixel stride (default 1)")
    p.add_argument("--every", type=int, default=1, help="export every N-th pre/post playback frame")
    p.add_argument("--max-rel-jump", type=float, default=0.05, help="relative depth jump filter threshold")
    p.add_argument("--mode", choices=MODES, default=None, help="default: sweep (1 camera) / orbit (multi)")
    p.add_argument("--orbit-deg", type=float, default=None, help="sweep amplitude / orbit angle (deg)")
    p.add_argument("--freeze", type=int, default=None, help="capture frame to freeze on (default middle)")
    p.add_argument("--orbit-seconds", type=float, default=3.0)
    p.add_argument("--pitch", type=float, default=0.0, help="extra elevation during the freeze (deg)")
    p.add_argument("--format", choices=GS_FORMATS, default="4dgs",
                   help="3dgs (PLYs + manifest) or 4dgs (also writes Nerfstudio/4DGS transforms.json)")
    p.add_argument("--scale-mult", type=float, default=0.75,
                   help="multiplier on pixel footprint stride*depth/sqrt(fx*fy) for disk radius")
    p.add_argument("--normal-scale", type=float, default=0.15,
                   help="disk thickness ratio along the surface normal")
    p.add_argument("--opacity", type=float, default=0.95,
                   help="initial splat opacity in (0, 1), stored as logit")
    p.add_argument("--matte-only", action="store_true",
                   help="keep only foreground pixels where take masks are True (if masks exist)")
    p.add_argument("--dedup-overlap", action="store_true",
                   help="multi-camera: keep only the most frontal camera's splats on overlapping surfaces")
    p.add_argument("--overlap-tol", type=float, default=0.06,
                   help="relative depth tolerance for multi-camera overlap culling (default 0.06)")
    p.add_argument("--progress", action="store_true", help="print progress per exported frame")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    try:
        take = Take.load(args.take)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.stderr.write(
            "error: cannot load take %r (expected a folder with take.json): %s\n"
            % (args.take, exc)
        )
        return 2
    try:
        m = export_gs(
            take,
            out=args.out,
            stride=args.stride,
            every=args.every,
            max_rel_jump=args.max_rel_jump,
            mode=args.mode,
            orbit_deg=args.orbit_deg,
            freeze=args.freeze,
            orbit_seconds=args.orbit_seconds,
            pitch=args.pitch,
            gs_format=args.format,
            scale_mult=args.scale_mult,
            normal_scale=args.normal_scale,
            opacity=args.opacity,
            matte_only=args.matte_only,
            dedup_overlap=getattr(args, "dedup_overlap", False),
            overlap_tol=getattr(args, "overlap_tol", 0.06),
            progress=args.progress,
        )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write("error: export-gs failed: %s\n" % exc)
        return 1

    out_dir = Path(args.out) if args.out else Path(take.root) / "gs"
    extra = " + transforms.json" if m["gs_format"] == "4dgs" else ""
    print(
        "wrote %d PLY frames (%.1f MB, %s) + manifest%s (%d plan frames, %s) to %s"
        % (
            len(m["frames"]),
            m["total_ply_bytes"] / 1e6,
            m["gs_format"],
            extra,
            len(m["plan"]),
            m["plan_meta"]["mode"],
            out_dir,
        )
    )
    return 0
