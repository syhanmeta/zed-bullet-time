"""ComfyUI stage (approach 3: generative fill).

    python -m bt comfy inpaint --take captures/demo [--views 9 | --yaws=-30,0,30] [--dry-run]
    python -m bt comfy sv3d    --take captures/demo [--cam cam0] [--elevation 0] [--dry-run]
    python -m bt comfy dump-workflows [--out comfy/workflows]

inpaint: freeze a frame, render novel views of the fused RGB-D point cloud along the
bullet-time plan, fill tiny speckle holes locally, and let an SD/LaMa/FLUX Fill backend
paint the real disocclusions. Output: <take>/bullet/inpaint/ (render/mask/view_###.png).
  Mask policy (only real disocclusions go to the AI):
  * far shell: source pixels WITHOUT depth (sky, beyond range, windows) are drawn as points on
    a far plane (default 1.5 x the camera's 95th-percentile depth, --shell-depth, --no-shell)
    with their real colours, under all real geometry, instead of becoming AI holes;
  * coverage: a hole that no source camera saw (outside every field of view after the orbit)
    is not a disocclusion: --outside fill (default, cheap local diffusion, no AI objects),
    ai (old behaviour: AI paints it too) or keep (leave black).
sv3d:    crop the subject onto white and let Stable Video 3D hallucinate a 21-view
360 degree orbit. Output: <take>/bullet/sv3d/ (input.png, view_###.png).
Both write index.json for the viewers. --dry-run needs no server.
"""
from __future__ import annotations

import argparse
import io
from contextlib import contextmanager
import tempfile
import itertools
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .bundle import Take
from .comfy_client import DEFAULT_URL, ComfyClient, ComfyError
from .comfy_workflows import (DEFAULT_BIREFNET_MODEL, DEFAULT_FLUX_CLIP1, DEFAULT_FLUX_CLIP2, DEFAULT_FLUX_UNET,
                              DEFAULT_FLUX_VAE, DEFAULT_HUNYUAN3D_MV_CKPT, DEFAULT_INPAINT_NEGATIVE,
                              DEFAULT_INPAINT_PROMPT, DEFAULT_LAMA_MODEL, DEFAULT_MOGE_MODEL, DEFAULT_SD15_CKPT,
                              DEFAULT_TRIPOSPLAT_CLIP_VISION, DEFAULT_TRIPOSPLAT_FLUX_VAE, DEFAULT_TRIPOSPLAT_UNET,
                              DEFAULT_TRIPOSPLAT_VAE, INPAINT_BACKENDS, RECONSTRUCT_MODELS, dump_workflows,
                              flux_fill_workflow, hunyuan3d_mv_workflow, inpaint_workflow, lama_inpaint_workflow,
                              moge_3d_workflow, sv3d_workflow, triposplat_3dgs_workflow)
from .geometry import (filter_depth_edges, orbit_from_reference, orbit_params, render_points,
                       take_point_cloud, transform_points, unproject_depth)
from .matte import bbox, depth_band_matte, dilate, erode
from .timeline import MODES, bullet_time_plan, default_mode, default_orbit_deg, freeze_shots

ROOT = Path(__file__).resolve().parents[1]
LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
SV3D_SIZE = 576
SV3D_FRAMES = 21
# render_points z-test tolerance: samples within 10% of the nearest depth on a pixel are one
# surface and the point whose own pixel it is wins, so the capture pose reproduces the capture
# image (stereo depth noise at 5-9 m is ~1-2%); a foreground splat still covers the background.
RENDER_DEPTH_TOL = 0.1
# Direction of SV3D's generated orbit in OUR yaw convention (+1 = camera moves from the +Z side
# towards +X, i.e. to the input camera's right / the object appears to turn to its left).
# UNVERIFIED: neither the SV3D paper (arXiv 2403.12008), the generative-models README/sampler nor
# ComfyUI state whether SV3D's azimuth turns clockwise or counter-clockwise. +1 assumes the
# usual right-handed spherical convention (azimuth CCW seen from above, as in Zero123/Objaverse
# renders). If generated orbits play backwards against the depth sweep, flip this to -1.
SV3D_YAW_SIGN = 1.0
# Far shell for source pixels without depth (see build_shell): a plane at Z = SHELL_SCALE x the
# SHELL_PERCENTILE-th percentile of the camera's valid depth (behind almost all real geometry).
SHELL_SCALE = 1.5
SHELL_PERCENTILE = 95.0
SHELL_FALLBACK_M = 20.0  # a camera without any valid depth: ZED 2i maximum range
# invalid-depth blobs that vanish after this many erosions are sensor drop-outs on real surfaces,
# not sky; they stay holes (speckle fill) instead of flying out to the shell
SHELL_MIN_EROSIONS = 2
SPECKLE_EROSIONS = 2  # clean_holes: holes that vanish after 2 erosions are point-sparsity speckles
MASK_GROW = 2  # AI mask = disocclusion holes dilated by 2 px
OUTSIDE_POLICIES = ("fill", "ai", "keep")

INPAINT_FILES = ("render_*.png", "mask_*.png", "view_*.png", "upload_*.png", "workflow_*.json", "index.json")
SV3D_FILES = ("input.png", "view_*.png", "workflow.json", "index.json")
RECONSTRUCT_FILES = ("input*.png", "view_*.png", "depth.png", "normal.png", "mesh.*", "mesh_*.*", "splat.*", "splat_*.*",
                     "workflow.json", "index.json")


class UsageError(Exception):
    """Bad input the user can fix (missing take, empty mask, bad option)."""


# ------------------------------------------------------------------ images
def png_bytes(arr: np.ndarray) -> bytes:
    a = np.asarray(arr, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(a, "RGBA" if a.ndim == 3 and a.shape[2] == 4 else ("RGB" if a.ndim == 3 else "L")).save(buf, "PNG")
    return buf.getvalue()


def decode_rgb(data: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
    except (OSError, ValueError) as e:  # PIL.UnidentifiedImageError is an OSError
        raise ComfyError("ComfyUI returned something that is not an image (%d bytes): %s" % (len(data), e))


def _save(path: Path, arr: np.ndarray) -> None:
    path.write_bytes(png_bytes(arr))


# ------------------------------------------------------------ hole filling
def _neighbour_sums(img: np.ndarray, known: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    h, w = known.shape
    kp = np.pad(known.astype(np.float32), 1)
    ip = np.pad(img * known[..., None], ((1, 1), (1, 1), (0, 0)))
    s = np.zeros_like(img)
    c = np.zeros((h, w), np.float32)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            if dy == 1 and dx == 1:
                continue
            s += ip[dy:dy + h, dx:dx + w]
            c += kp[dy:dy + h, dx:dx + w]
    return s, c


def neighbour_fill(rgb: np.ndarray, known: np.ndarray, region: np.ndarray,
                   max_iter: int = 6) -> Tuple[np.ndarray, np.ndarray]:
    """Fill ``region`` pixels from the average of their known 8-neighbours, front by front.

    Returns (rgb uint8, known-after-fill bool). Pixels not reached in ``max_iter`` stay unknown.
    """
    img = np.asarray(rgb, dtype=np.float32).copy()
    known = np.asarray(known, bool).copy()
    todo = np.asarray(region, bool) & ~known
    for _ in range(int(max_iter)):
        if not todo.any():
            break
        s, c = _neighbour_sums(img, known)
        front = todo & (c > 0)
        if not front.any():
            break
        img[front] = s[front] / c[front][:, None]
        known |= front
        todo &= ~front
    return np.clip(np.round(img), 0, 255).astype(np.uint8), known


def _box3(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    p = np.pad(img, ((1, 1), (1, 1), (0, 0)), mode="edge")
    return sum(p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)) / 9.0


def pushpull_float(img: np.ndarray, known: np.ndarray) -> np.ndarray:
    """push-pull fill of an HxWxC float image (unknown pixels smoothly interpolated, known kept)."""
    img = np.asarray(img, dtype=np.float32)
    wgt = np.asarray(known, dtype=np.float32)
    pyr = [(img, wgt)]
    while not (wgt > 0).all() and max(wgt.shape) > 1:
        ph, pw = wgt.shape[0] % 2, wgt.shape[1] % 2
        ip = np.pad(img * wgt[..., None], ((0, ph), (0, pw), (0, 0)))
        wp = np.pad(wgt, ((0, ph), (0, pw)))
        s = ip[0::2, 0::2] + ip[1::2, 0::2] + ip[0::2, 1::2] + ip[1::2, 1::2]
        c = wp[0::2, 0::2] + wp[1::2, 0::2] + wp[0::2, 1::2] + wp[1::2, 1::2]
        img = np.where(c[..., None] > 0, s / np.maximum(c, 1e-6)[..., None], 0.0).astype(np.float32)
        wgt = np.minimum(c, 1.0)
        pyr.append((img, wgt))
    img = pyr[-1][0]
    for fine, fw in reversed(pyr[:-1]):
        up = _box3(np.repeat(np.repeat(img, 2, 0), 2, 1)[:fine.shape[0], :fine.shape[1]])
        img = fw[..., None] * fine + (1.0 - fw[..., None]) * up
    return img


def pushpull_fill(rgb: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Cheap smooth fill of every unknown pixel (image pyramid push-pull). Known pixels unchanged."""
    out = np.clip(np.round(pushpull_float(rgb, known)), 0, 255).astype(np.uint8)
    k = np.asarray(known, bool)
    out[k] = np.asarray(rgb)[k]
    return out


def clean_holes(rgb: np.ndarray, holes: np.ndarray, small_erosions: int = 2,
                mask_grow: int = 2, island_erosions: int = 2) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Split render holes into point-sparsity speckles (filled locally) and real disocclusions.

    A hole is "small" if it vanishes after ``small_erosions`` erosions of the hole mask.
    When ``island_erosions`` > 0, tiny isolated known pixel specks/streaks (e.g. stereo
    flying pixels left inside a disocclusion hole) are absorbed into ``remaining`` so the
    inpainter paints cleanly over them instead of leaving floating dots.
    Returns (rgb with speckles filled, remaining big holes, inpaint mask = dilate(remaining)).
    """
    holes = np.asarray(holes, bool)
    big = holes & dilate(erode(holes, small_erosions), small_erosions + 1)
    small = holes & ~big
    filled, known = neighbour_fill(rgb, ~holes, small, max_iter=2 * small_erosions + 2)
    remaining = holes & ~known
    if int(island_erosions) > 0 and remaining.any():
        kept = dilate(erode(known, int(island_erosions)), int(island_erosions))
        islands = known & ~kept
        if islands.any():
            remaining = remaining | islands
    return filled, remaining, dilate(remaining, mask_grow)


def feather_weights(mask: np.ndarray, feather: int = 2) -> np.ndarray:
    """AI weight: 0 outside the mask, ramping to 1 over ``feather`` px inside it."""
    m = np.asarray(mask, bool)
    w = m.astype(np.float32)
    for _ in range(int(feather)):
        m = erode(m, 1)
        w += m
    return w / float(feather + 1)


def composite(render: np.ndarray, ai: np.ndarray, mask: np.ndarray, feather: int = 2) -> np.ndarray:
    w = feather_weights(mask, feather)[..., None]
    blend = np.round(render.astype(np.float32) * (1.0 - w) + ai.astype(np.float32) * w)
    out = np.clip(blend, 0, 255).astype(np.uint8)
    keep = ~np.asarray(mask, bool)
    out[keep] = render[keep]  # outside the mask the render is kept bit-exact
    return out


def pad_to_multiple(arr: np.ndarray, m: int = 8) -> np.ndarray:
    """Edge-pad bottom/right so H and W are multiples of ``m`` (SD latents are /8)."""
    h, w = arr.shape[:2]
    ph, pw = (-h) % m, (-w) % m
    pad = ((0, ph), (0, pw)) + ((0, 0),) * (arr.ndim - 2)
    return np.pad(arr, pad, mode="edge") if (ph or pw) else arr


def upload_rgba(base: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """RGBA for ComfyUI LoadImage: alpha 0 inside the mask (LoadImage MASK = 1 - alpha).

    Padded to /8 because VAEEncodeForInpaint centre-crops pixels to multiples of the VAE
    downscale ratio (8 for SD). verified: ComfyUI nodes.py LoadImage (``mask = 1. - alpha``) and
    VAEEncodeForInpaint.encode (``x_offset = (pixels.shape[1] % downscale_ratio) // 2`` crop).
    """
    alpha = np.where(mask, 0, 255).astype(np.uint8)
    return pad_to_multiple(np.dstack([base, alpha]))


def fit_result(ai: np.ndarray, padded_hw: Tuple[int, int], hw: Tuple[int, int]) -> np.ndarray:
    """Bring a ComfyUI result back to render size (resize to the uploaded size if needed, then crop)."""
    ph, pw = padded_hw
    if ai.shape[:2] != (ph, pw):
        ai = np.asarray(Image.fromarray(ai).resize((pw, ph), LANCZOS), dtype=np.uint8)
    return np.ascontiguousarray(ai[:hw[0], :hw[1]])


# ------------------------------------------- mask policy: far shell + coverage
def default_shell_depth(depth_m: np.ndarray, scale: float = SHELL_SCALE,
                        percentile: float = SHELL_PERCENTILE) -> float:
    """Shell depth (m) of one camera: ``scale`` x the ``percentile``-th percentile of its valid depth."""
    d = np.asarray(depth_m, dtype=np.float32)
    v = d[np.isfinite(d) & (d > 0)]
    if v.size == 0:
        return SHELL_FALLBACK_M
    return float(scale * np.percentile(v, percentile))


def shell_region(depth_m: np.ndarray, min_erosions: int = SHELL_MIN_EROSIONS) -> np.ndarray:
    """Source pixels drawn from the far shell: invalid depth in blobs that survive ``min_erosions``.

    Big invalid regions are sky / beyond range / windows; isolated or thin ones are drop-outs on
    real surfaces (they would fly out to the shell and land as wrong-coloured specks inside the
    disocclusions behind them), so they stay ordinary holes. The image border counts as invalid,
    so a sky band touching the top edge is kept whole.
    """
    d = np.asarray(depth_m, dtype=np.float32)
    invalid = ~(np.isfinite(d) & (d > 0))
    if min_erosions <= 0 or not invalid.any():
        return invalid
    return invalid & dilate(erode(invalid, min_erosions), min_erosions + 1)


def build_shell(take: Take, frame: int, depth_m: Optional[float] = None, draw: bool = True):
    """Far shell of every camera at ``frame``.

    Returns ``(points world (N,3) float32, colours (N,3) uint8, cam_index (N,) int16, depths)``:
    the shell_region() pixels of each camera unprojected onto the plane Z = its shell depth
    (``depth_m`` for all cameras, else default_shell_depth) with their captured colours, and
    the shell depth (m) used per camera (also when ``draw`` is False: coverage needs it).
    """
    pts_all, col_all, idx_all, depths = [], [], [], []
    for ci, c in enumerate(take.cameras):
        depth = take.read_depth_m(c.id, frame)
        dist = float(depth_m) if depth_m else default_shell_depth(depth)
        depths.append(dist)
        region = shell_region(depth) if draw else None
        if region is None or not region.any():
            continue
        pts, valid = unproject_depth(np.where(region, dist, 0.0).astype(np.float32), c.fx, c.fy, c.cx, c.cy)
        pts_all.append(transform_points(c.pose, pts).astype(np.float32))
        col_all.append(take.read_rgb(c.id, frame)[valid])
        idx_all.append(np.full(len(pts), ci, dtype=np.int16))
    if not pts_all:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8), np.zeros((0,), np.int16), depths
    return np.concatenate(pts_all), np.concatenate(col_all), np.concatenate(idx_all), depths


def coverage_mask(cameras: Sequence, depths: Sequence[float], world_from_cam: np.ndarray,
                  fx: float, fy: float, cx: float, cy: float, width: int, height: int,
                  depth_hint: Optional[np.ndarray] = None, near: float = 0.05) -> np.ndarray:
    """Novel-view pixels that at least one source camera saw (bool HxW).

    Each novel pixel's ray is cast to every source camera's shell plane (Z_src = its depth in
    ``depths``) and counts as covered if it lands inside that camera's image: the same set as
    forward-splatting every source pixel at the shell depth, but exact (no speckles to close).
    With ``depth_hint`` (HxW novel-view Z, > 0 where known) a pixel must also be seen at that
    depth: the scene in front of the shell has parallax, so at the left/right edge of a
    translated view the true field-of-view border lies up to tens of px from the shell's border;
    requiring both keeps out-of-view strips from being called disocclusions.
    """
    vs, us = np.mgrid[0:height, 0:width]
    dirs = np.stack([(us - cx) / fx, (vs - cy) / fy, np.ones((height, width))], -1).reshape(-1, 3)
    T = np.asarray(world_from_cam, dtype=np.float64)
    dirs_w = dirs @ T[:3, :3].T  # unit novel-camera Z: the ray parameter t is the novel depth
    hint = None if depth_hint is None else np.asarray(depth_hint, np.float64).reshape(-1)
    covered = np.zeros(height * width, dtype=bool)

    def inside(c, q: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            u = c.fx * q[:, 0] / q[:, 2] + c.cx
            v = c.fy * q[:, 1] / q[:, 2] + c.cy
        return (q[:, 2] > near) & (u >= -0.5) & (u < c.width - 0.5) & (v >= -0.5) & (v < c.height - 0.5)

    for c, dist in zip(cameras, depths):
        Rs = np.asarray(c.pose, dtype=np.float64)[:3, :3]
        a = Rs.T @ (T[:3, 3] - np.asarray(c.pose, dtype=np.float64)[:3, 3])  # novel centre, source frame
        b = dirs_w @ Rs  # ray directions in the source frame
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (float(dist) - a[2]) / b[:, 2]
        ok = np.isfinite(t) & (t > near)
        seen = ok & inside(c, a + np.where(ok, t, 0.0)[:, None] * b)
        if hint is not None:
            known = hint > near
            seen &= ~known | inside(c, a + np.where(known, hint, 0.0)[:, None] * b)
        covered |= seen
    return covered.reshape(height, width)


def hole_depth_hint(depth: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """Rendered depth with holes smoothly filled from their surroundings (push-pull), for coverage."""
    known = ~np.asarray(holes, bool) & (np.asarray(depth) > 0)
    if not known.any():
        return np.zeros(np.shape(depth), np.float32)
    return pushpull_float(np.asarray(depth, np.float32)[..., None], known)[..., 0]


def classify_holes(rgb: np.ndarray, holes: np.ndarray, coverage: Optional[np.ndarray],
                   outside: str = "fill", small_erosions: int = SPECKLE_EROSIONS,
                   mask_grow: int = MASK_GROW,
                   island_erosions: int = 2) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Speckle fill, then split the remaining holes by field-of-view coverage.

    Holes inside ``coverage`` are disocclusions (AI); holes outside it were never seen by any
    source camera. Thin inside slivers along the coverage border (they vanish after
    ``small_erosions`` erosions) count as outside. ``outside``: fill = push-pull diffusion into
    the returned image, ai = they join the AI mask (old behaviour), keep = left black.
    Returns ``(image, ai mask = dilate(ai holes, mask_grow), ai holes, outside holes)``;
    outside holes are reported for every policy (for ``ai`` they are also in the AI holes).
    """
    if outside not in OUTSIDE_POLICIES:
        raise UsageError("--outside must be one of %s" % ", ".join(OUTSIDE_POLICIES))
    base, remaining, _ = clean_holes(rgb, holes, small_erosions, mask_grow, island_erosions=island_erosions)
    if coverage is None:
        inside = remaining
    else:
        inside = remaining & np.asarray(coverage, bool)
        inside &= dilate(erode(inside, small_erosions), small_erosions + 1)
    out = remaining & ~inside
    ai_holes = remaining if outside == "ai" else inside
    if outside == "fill" and out.any():
        base = np.where(out[..., None], pushpull_fill(base, ~remaining), base).astype(np.uint8)
    return base, dilate(ai_holes, mask_grow), ai_holes, out


class InpaintScene:
    """What every novel view of one frozen frame is rendered from: fused cloud + far shell."""

    def __init__(self, take: Take, frame: int, shell_depth: Optional[float] = None,
                 draw_shell: bool = True, edge_jump: float = 0.10, island_erosions: int = 2):
        self.cameras = list(take.cameras)
        self.island_erosions = int(island_erosions)
        self.pts, self.cols, self.cam_idx = _inpaint_point_cloud(
            take, frame, edge_jump=edge_jump, island_erosions=island_erosions)
        self.shell_pts, self.shell_cols, self.shell_idx, self.shell_depths = build_shell(
            take, frame, shell_depth, draw=draw_shell)
        self.cam_pos = np.array([c.position for c in self.cameras])

    def render(self, pose: np.ndarray, cam, width: int, height: int):
        """-> (rgb uint8, depth float32, holes bool, shell_px bool): real points, then the shell in holes."""
        # multi-camera: on a shared surface the camera closest to this view supplies the colour
        cam_dist = np.linalg.norm(self.cam_pos - np.asarray(pose)[:3, 3], axis=1)
        rgb, depth, holes = render_points(self.pts, self.cols, pose, cam.fx, cam.fy, cam.cx, cam.cy, width,
                                          height, splat=1, depth_tol=RENDER_DEPTH_TOL,
                                          priority=cam_dist[self.cam_idx])
        shell_px = np.zeros_like(holes)
        if len(self.shell_pts):
            # separate pass so real geometry always wins even with a short --shell-depth.
            # Real points use 3x3 splat=1, which spills a 1 px halo outward onto adjacent no-depth
            # sky/shell pixels; erode(~holes, 1) is the morphological closing of exact splat=0 hits,
            # keeping every direct real hit and 1 px interior crack while letting the shell reclaim
            # the 1 px exterior halo cleanly.
            srgb, sdepth, sholes = render_points(self.shell_pts, self.shell_cols, pose, cam.fx, cam.fy, cam.cx,
                                                 cam.cy, width, height, splat=1, depth_tol=RENDER_DEPTH_TOL,
                                                 priority=cam_dist[self.shell_idx])
            real_core = erode(~holes, 1)
            shell_px = ~real_core & ~sholes
            rgb[shell_px] = srgb[shell_px]
            depth[shell_px] = sdepth[shell_px]
            holes = holes & ~shell_px
        return rgb, depth, holes, shell_px

    def coverage(self, pose: np.ndarray, cam, width: int, height: int,
                 depth: Optional[np.ndarray] = None, holes: Optional[np.ndarray] = None) -> np.ndarray:
        hint = None if depth is None or holes is None else hole_depth_hint(depth, holes)
        return coverage_mask(self.cameras, self.shell_depths, pose, cam.fx, cam.fy, cam.cx, cam.cy,
                             width, height, depth_hint=hint)

    def view(self, pose: np.ndarray, cam, width: int, height: int, outside: str = "fill"):
        """One novel view -> (image, AI mask, AI holes, outside holes, shell pixels); see classify_holes."""
        rgb, depth, holes, shell_px = self.render(pose, cam, width, height)
        cov = self.coverage(pose, cam, width, height, depth, holes)
        base, mask, ai_holes, out_holes = classify_holes(
            rgb, holes, cov, outside, island_erosions=self.island_erosions)
        return base, mask, ai_holes, out_holes, shell_px


# -------------------------------------------------------------- view plans
def plan_yaws(mode: str, orbit_deg: float, n: int) -> List[float]:
    """``n`` yaws evenly covering the plan's freeze range: orbit 0..D, sweep -D..+D.

    A full-turn orbit ends where it starts, so its duplicate 360 deg view is dropped.
    """
    if n <= 1:
        return [0.0]
    d = float(orbit_deg)
    if mode == "orbit":
        if abs(d) >= 360.0 - 1e-6:
            return [round(d * i / n, 4) for i in range(n)]
        return [round(float(v), 4) for v in np.linspace(0.0, d, n)]
    return [round(float(v), 4) for v in np.linspace(-abs(d), abs(d), n)]


def parse_yaws(text: str) -> List[float]:
    try:
        vals = [float(t) for t in re.split(r"[,\s]+", text.strip()) if t]
    except ValueError:
        raise UsageError("--yaws must be a comma separated list of degrees, e.g. --yaws=-30,-15,0,15,30")
    if not vals:
        raise UsageError("--yaws is empty")
    return vals


def sv3d_variant(ckpt_name: str, override: str = "auto") -> str:
    """"u" (sv3d_u: image only) or "p" (sv3d_p: camera-conditioned), from --variant or the file name."""
    if override in ("u", "p"):
        return override
    base = str(ckpt_name).replace("\\", "/").rsplit("/", 1)[-1].lower()
    return "p" if "sv3d_p" in base else "u"


def sv3d_azimuths(n: int, variant: str = "u") -> List[float]:
    """SV3D's own azimuth (deg, relative to the input view) of output frame i.

    * sv3d_p in ComfyUI: SV3D_Conditioning sends azimuth ``i * 360 / (max(n, 2) - 1)`` per frame
      (verified: comfy_extras/nodes_stable3d.py), and SV3D_p embeds it (comfy/model_base.py
      SV3D_p.encode_adm). Azimuth 0 is the input view (Stability's sampler makes the azimuths
      relative to the conditioning view), so frame 0 = input view and frame n-1 = 360 = input again.
    * sv3d_u: ComfyUI's SV3D_u.encode_adm reads neither azimuth nor elevation, so the model follows
      its trained orbit. Stability's reference sampler (generative-models
      scripts/sampling/simple_video_sample.py) uses ``np.linspace(0, 360, n + 1)[1:] % 360`` and
      overwrites the LAST frame with the conditioning image (``samples[-1:] = cond_frames_without_noise``):
      frame i sits at 360*(i+1)/n and frame n-1 is the input view.
    """
    n = int(n)
    if variant == "p":
        step = 360.0 / (max(n, 2) - 1)
        return [step * i for i in range(n)]
    return [360.0 * (i + 1) / n for i in range(n)]


def sv3d_input_view(n: int, variant: str = "u") -> int:
    """Index of the output frame that shows the input camera's view (see sv3d_azimuths)."""
    return 0 if variant == "p" else max(0, int(n) - 1)


def sv3d_yaws(n: int, variant: str = "u") -> List[float]:
    """Our orbit yaw (deg in [0, 360)) of SV3D output frame i; the input view maps to yaw 0."""
    out = []
    for a in sv3d_azimuths(n, variant):
        y = round((SV3D_YAW_SIGN * a) % 360.0, 4)
        out.append(0.0 if y >= 360.0 else y)
    return out


def sv3d_input(rgb: np.ndarray, mask: np.ndarray, size: int = SV3D_SIZE,
               margin: float = 0.15) -> Tuple[np.ndarray, Dict[str, int]]:
    """Subject on white, square crop around the mask bbox (+margin per side), resized to size^2."""
    box = bbox(mask)
    if box is None:
        raise UsageError("the subject mask is empty - nothing to send to SV3D")
    x0, y0, x1, y1 = box
    side = max(2, int(round(max(x1 - x0, y1 - y0) * (1.0 + 2.0 * margin))))
    sx0 = int(round((x0 + x1) / 2.0 - side / 2.0))
    sy0 = int(round((y0 + y1) / 2.0 - side / 2.0))
    h, w = mask.shape
    white = np.where(np.asarray(mask, bool)[..., None], rgb, 255).astype(np.uint8)
    canvas = np.full((side, side, 3), 255, np.uint8)
    ix0, iy0, ix1, iy1 = max(sx0, 0), max(sy0, 0), min(sx0 + side, w), min(sy0 + side, h)
    if ix1 > ix0 and iy1 > iy0:
        canvas[iy0 - sy0:iy1 - sy0, ix0 - sx0:ix1 - sx0] = white[iy0:iy1, ix0:ix1]
    out = np.asarray(Image.fromarray(canvas).resize((size, size), LANCZOS), dtype=np.uint8)
    return out, {"x0": sx0, "y0": sy0, "side": side}


# ----------------------------------------------------------------- helpers
def _load_take(path) -> Take:
    p = Path(path)
    if not ((p / "take.json").is_file() or p.is_file()):
        raise UsageError("no take at %s (expected %s) - capture one, or try: python -m bt mock --out %s"
                         % (p, p / "take.json", p))
    try:
        take = Take.load(p)
    except ValueError as e:  # includes json.JSONDecodeError
        raise UsageError(str(e))
    except (KeyError, TypeError) as e:
        raise UsageError("take %s has an incomplete take.json (missing/invalid %s)" % (p, e))
    if take.frame_count <= 0 or not take.cameras:
        raise UsageError("take %s has no frames" % p)
    return take


def _tag(take: Take) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(take.root).resolve().name or take.name) or "take"


@contextmanager
def staged_outputs(destination, patterns):
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "new"
        backup = Path(tmp) / "previous"
        stage.mkdir()
        backup.mkdir()
        yield stage
        moved, published = [], []
        try:
            for pattern in patterns:
                for path in destination.glob(pattern):
                    path.replace(backup / path.name)
                    moved.append(path)
            # Publish the index only after all referenced files exist.
            for path in sorted(stage.iterdir(), key=lambda f: f.name == "index.json"):
                target = destination / path.name
                path.replace(target)
                published.append(target)
        except BaseException:
            for target in published:
                target.unlink()
            for target in moved:
                (backup / target.name).replace(target)
            raise


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _connect(args) -> ComfyClient:
    client = ComfyClient(args.server, poll_s=args.poll)
    client.system_stats()  # reachability probe -> clean "not reachable" message
    return client


def _inpaint_point_cloud(take: Take, frame: int, edge_jump: float = 0.10, island_erosions: int = 2):
    """Fuse take cameras at ``frame`` into world points, dropping stereo edge/island specks.

    ``island_erosions`` first applies a morphological opening to each camera's raw valid-depth
    mask so tiny isolated depth speckles floating inside invalid regions (common on stereo
    cameras) are removed before unprojection. ``edge_jump`` then drops flying pixels across
    depth discontinuities (> 10% by default, matching RENDER_DEPTH_TOL so slanted floors stay
    intact while foreground/background edge artefacts are removed).
    """
    if (not edge_jump or edge_jump <= 0) and (not island_erosions or island_erosions <= 0):
        return take_point_cloud(take, frame, stride=1)
    pts_all, col_all, idx_all = [], [], []
    for ci, cam in enumerate(take.cameras):
        depth = take.read_depth_m(cam.id, frame)
        if island_erosions and island_erosions > 0:
            valid_d = np.isfinite(depth) & (depth > 0)
            kept_d = dilate(erode(valid_d, int(island_erosions)), int(island_erosions))
            depth = np.where(kept_d, depth, 0.0).astype(np.float32)
        if edge_jump and edge_jump > 0:
            depth = filter_depth_edges(depth, max_rel_jump=float(edge_jump))
        rgb = take.read_rgb(cam.id, frame)
        pts, valid = unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride=1)
        if len(pts) == 0:
            continue
        pts_all.append(transform_points(cam.pose, pts).astype(np.float32))
        col_all.append(rgb[valid])
        idx_all.append(np.full(len(pts), ci, dtype=np.int16))
    if not pts_all:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8), np.zeros((0,), np.int16)
    return np.concatenate(pts_all), np.concatenate(col_all), np.concatenate(idx_all)


def _gpu_vram_gb(stats: dict) -> float:
    """Best-effort total GPU VRAM (GB) from ComfyUI /system_stats."""
    devs = stats.get("devices") if isinstance(stats, dict) else None
    if not isinstance(devs, list):
        return 0.0
    best = 0.0
    for d in devs:
        if isinstance(d, dict):
            v = float(d.get("vram_total") or 0)
            if v > best:
                best = v
    return best / float(1024 ** 3)


def _backend_ready(client: ComfyClient, backend: str, ckpt: Optional[str],
                   clip1: str, clip2: str, vae: str) -> bool:
    """Return True if all nodes and models required by ``backend`` exist on ``client``."""
    try:
        if backend == "lama":
            client.check_nodes(lama_inpaint_workflow("probe.png"))
            client.check_model("INPAINT_LoadInpaintModel", "model_name", ckpt or DEFAULT_LAMA_MODEL)
            return True
        if backend == "flux-fill":
            client.check_nodes(flux_fill_workflow("probe.png"))
            client.check_model("UNETLoader", "unet_name", ckpt or DEFAULT_FLUX_UNET)
            client.check_model("DualCLIPLoader", "clip_name1", clip1)
            client.check_model("DualCLIPLoader", "clip_name2", clip2)
            client.check_model("VAELoader", "vae_name", vae)
            return True
        if backend == "sd15":
            client.check_nodes(inpaint_workflow("probe.png"))
            client.check_model("CheckpointLoaderSimple", "ckpt_name", ckpt or DEFAULT_SD15_CKPT)
            return True
    except ComfyError:
        return False
    return False


def choose_auto_backend(client: Optional[ComfyClient], stats: Optional[dict] = None,
                        ckpt: Optional[str] = None, clip1: str = DEFAULT_FLUX_CLIP1,
                        clip2: str = DEFAULT_FLUX_CLIP2, vae: str = DEFAULT_FLUX_VAE) -> str:
    """Pick the best ready inpaint backend for the server's GPU and installed models.

    Prefers ``flux-fill`` on >= 20 GB GPUs (e.g. ThinkStation P8 48 GB) if installed,
    otherwise ``lama`` (fast, zero hallucinations, runs well on 8 GB GPUs), then ``sd15``.
    """
    if client is None:
        return "lama"
    vram_gb = _gpu_vram_gb(stats or {})
    order = ("flux-fill", "lama", "sd15") if vram_gb >= 20.0 else ("lama", "sd15", "flux-fill")
    for cand in order:
        if _backend_ready(client, cand, ckpt, clip1, clip2, vae):
            return cand
    raise ComfyError(
        "no inpaint backend is ready on %s (checked: %s). "
        "Install big-lama.pt + comfyui-inpaint-nodes (recommended for 8 GB), "
        "sd-v1-5-inpainting.ckpt, or FLUX.1 Fill [dev] (for >=24 GB)."
        % (client.base_url, ", ".join(order))
    )


# ----------------------------------------------------------------- inpaint
def run_inpaint(args) -> int:
    take = _load_take(args.take)
    cam0 = take.cameras[0]
    mode = args.mode or default_mode(len(take.cameras))
    orbit_deg = args.orbit_deg if args.orbit_deg is not None else default_orbit_deg(mode)
    plan = bullet_time_plan(take.frame_count, args.frame, mode=mode, orbit_deg=orbit_deg,
                            fps=take.fps or 30.0, orbit_seconds=getattr(args, "orbit_seconds", 3.0),
                            pitch_deg=args.pitch)
    freeze = freeze_shots(plan)
    frame = freeze[0].capture_frame
    if args.yaws:
        yaws = parse_yaws(args.yaws)
    else:
        if args.views < 1:
            raise UsageError("--views must be >= 1")
        yaws = plan_yaws(mode, orbit_deg, args.views)
    # the plan's pitch rises and returns during playback; stills use it as a constant offset
    views = [(float(y), float(args.pitch)) for y in yaws]

    width = int(args.width or cam0.width)
    if width < 8:
        raise UsageError("--width must be >= 8")
    outside = getattr(args, "outside", "fill")
    shell_depth = getattr(args, "shell_depth", None)
    draw_shell = not getattr(args, "no_shell", False)
    if outside not in OUTSIDE_POLICIES:
        raise UsageError("--outside must be one of %s" % ", ".join(OUTSIDE_POLICIES))
    if shell_depth is not None and not shell_depth > 0:
        raise UsageError("--shell-depth must be > 0 (metres)")
    height = max(8, int(round(width * cam0.height / float(cam0.width))))
    cam = cam0 if (width, height) == (cam0.width, cam0.height) else cam0.scaled(width, height)

    req_backend = getattr(args, "backend", "sd15")
    if req_backend != "auto" and req_backend not in INPAINT_BACKENDS:
        raise UsageError("--backend must be auto or one of %s" % ", ".join(INPAINT_BACKENDS))
    flux_clip1 = getattr(args, "clip1", DEFAULT_FLUX_CLIP1)
    flux_clip2 = getattr(args, "clip2", DEFAULT_FLUX_CLIP2)
    flux_vae = getattr(args, "vae", DEFAULT_FLUX_VAE)
    flux_guidance = float(getattr(args, "flux_guidance", 30.0))
    weight_dtype = getattr(args, "weight_dtype", "default")
    edge_jump = float(getattr(args, "edge_jump", 0.10))
    island_erosions = int(getattr(args, "island_erosions", 2))
    if edge_jump < 0:
        raise UsageError("--edge-jump must be >= 0")
    if island_erosions < 0:
        raise UsageError("--island-erosions must be >= 0")

    client: Optional[ComfyClient] = None
    stats: Optional[dict] = None
    if not args.dry_run:
        client = ComfyClient(args.server, poll_s=args.poll)
        stats = client.system_stats()

    backend = (
        choose_auto_backend(client, stats, ckpt=args.ckpt, clip1=flux_clip1, clip2=flux_clip2, vae=flux_vae)
        if req_backend == "auto" else req_backend
    )
    ckpt = args.ckpt
    if ckpt is None:
        ckpt = {"sd15": DEFAULT_SD15_CKPT, "lama": DEFAULT_LAMA_MODEL, "flux-fill": DEFAULT_FLUX_UNET}[backend]
    steps = args.steps if args.steps is not None else (20 if backend == "flux-fill" else 25)
    cfg = args.cfg if args.cfg is not None else (1.0 if backend == "flux-fill" else 7.0)
    grow_mask = args.grow_mask if args.grow_mask is not None else (4 if backend == "lama" else 8)

    def _build_wf(img_name: str):
        if backend == "lama":
            return lama_inpaint_workflow(img_name, model_name=ckpt, seed=args.seed, grow_mask_by=grow_mask)
        if backend == "flux-fill":
            return flux_fill_workflow(
                img_name, unet_name=ckpt, clip_name1=flux_clip1, clip_name2=flux_clip2, vae_name=flux_vae,
                prompt=args.prompt, seed=args.seed, steps=steps, cfg=cfg, guidance=flux_guidance,
                weight_dtype=weight_dtype,
            )
        return inpaint_workflow(img_name, ckpt_name=ckpt, prompt=args.prompt, negative=args.negative,
                                seed=args.seed, steps=steps, cfg=cfg, grow_mask_by=grow_mask)

    if client is not None:
        client.check_nodes(_build_wf("probe.png"))
        if backend == "lama":
            ckpt = client.check_model("INPAINT_LoadInpaintModel", "model_name", ckpt)
        elif backend == "flux-fill":
            ckpt = client.check_model("UNETLoader", "unet_name", ckpt)
            flux_clip1 = client.check_model("DualCLIPLoader", "clip_name1", flux_clip1)
            flux_clip2 = client.check_model("DualCLIPLoader", "clip_name2", flux_clip2)
            flux_vae = client.check_model("VAELoader", "vae_name", flux_vae)
        else:
            ckpt = client.check_model("CheckpointLoaderSimple", "ckpt_name", ckpt)

    out_dir = Path(take.root) / "bullet" / "inpaint"
    destination = out_dir
    with staged_outputs(destination, INPAINT_FILES) as out_dir:
        scene = InpaintScene(take, frame, shell_depth, draw_shell, edge_jump=edge_jump, island_erosions=island_erosions)
        if len(scene.pts) == 0:
            raise UsageError("frame %d of %s has no valid depth" % (frame, take.root))
        shell_depths = scene.shell_depths
        tag = _tag(take)
        print("[comfy] inpaint[%s] %s frame %d: %d views (%s), %dx%d, %s"
              % (backend, tag, frame, len(views), mode, width, height, "dry run" if args.dry_run else client.base_url))
        print("  mask policy: shell %s, outside view -> %s"
              % ("%s m" % "/".join("%.1f" % d for d in shell_depths) if draw_shell else "off", outside))

        entries = []
        for i, (yaw, pitch) in enumerate(views):
            pose = orbit_from_reference(cam0.pose, take.pivot, yaw, pitch)
            base, mask, ai_holes, out_holes, shell_px = scene.view(pose, cam, width, height, outside)
            rgba = upload_rgba(base, mask)
            upload_name = "bt_%s_f%06d_v%03d.png" % (tag, frame, i)
            used_ai = False
            if args.dry_run:
                _save(out_dir / ("upload_%03d.png" % i), rgba)
                _write_json(out_dir / ("workflow_%03d.json" % i), _build_wf(upload_name))
                unfilled = ai_holes | out_holes if outside == "keep" else ai_holes
                final = np.where(ai_holes[..., None], pushpull_fill(base, ~unfilled), base)
            elif mask.any():
                stored = client.upload_image(png_bytes(rgba), upload_name)
                images = client.run(_build_wf(stored), timeout_s=args.timeout)
                ai = fit_result(decode_rgb(images[0]), rgba.shape[:2], (height, width))
                final = composite(base, ai, mask)
                used_ai = True
            else:
                final = base  # nothing to paint
            _save(out_dir / ("render_%03d.png" % i), base)
            _save(out_dir / ("mask_%03d.png" % i), mask.astype(np.uint8) * 255)
            _save(out_dir / ("view_%03d.png" % i), final)
            frac, out_frac, shell_frac = float(mask.mean()), float(out_holes.mean()), float(shell_px.mean())
            print("  view %d/%d yaw %+7.2f pitch %+6.2f  mask %5.1f%%  outside %5.1f%% (%s)  shell %5.1f%%%s"
                  % (i + 1, len(views), yaw, pitch, 100 * frac, 100 * out_frac, outside, 100 * shell_frac,
                     "  -> AI" if used_ai else ""))
            entries.append({"file": "view_%03d.png" % i, "yaw_deg": round(yaw, 4), "pitch_deg": round(pitch, 4),
                            "render": "render_%03d.png" % i, "mask": "mask_%03d.png" % i,
                            "mask_fraction": round(frac, 5),  # = mask_frac (kept for older readers)
                            "mask_frac": round(frac, 5), "outside_frac": round(out_frac, 5),
                            "shell_frac": round(shell_frac, 5), "ai": used_ai})

        index = {
            "kind": "inpaint", "label": "ComfyUI inpaint (%s)" % backend if backend != "sd15" else "ComfyUI inpaint",
            "backend": backend, "frame": frame, "width": width, "height": height,
            "views": entries, "source": take.name, "take_dir": tag,
            "server": client.base_url if client else None, "dry_run": bool(args.dry_run),
            "ckpt": ckpt, "seed": args.seed,
            "mask_policy": {
                "outside": outside, "shell": draw_shell,
                "shell_depth_m": [round(d, 4) for d in shell_depths],
                "shell_depth_rule": ("--shell-depth" if shell_depth else
                                     "%g x p%g of valid depth per camera" % (SHELL_SCALE, SHELL_PERCENTILE)),
                "shell_min_erosions": SHELL_MIN_EROSIONS, "speckle_erosions": SPECKLE_EROSIONS,
                "island_erosions": island_erosions, "edge_jump": edge_jump, "mask_grow_px": MASK_GROW,
                "coverage": "seen by a source camera at its shell depth and at the local scene depth",
                "note": ("mask_frac = AI mask (disocclusions inside coverage, dilated); outside_frac = holes "
                         "no source camera saw (handled by 'outside'); shell_frac = no-depth pixels drawn "
                         "from the far shell"),
            },
            "plan_meta": {"mode": mode, "orbit_deg": orbit_deg, "freeze_frame": frame,
                          "frame_count": take.frame_count, "fps": take.fps,
                          "orbit_frames": len(freeze), "pitch_deg": args.pitch,
                          "views_from": "yaws" if args.yaws else "plan", "reference_camera": cam0.id,
                          "pivot": [float(v) for v in take.pivot]},
        }
        _write_json(out_dir / "index.json", index)
        print("[comfy] wrote %d views to %s" % (len(entries), destination))
    return 0


# -------------------------------------------------------------------- sv3d
def run_sv3d(args) -> int:
    take = _load_take(args.take)
    try:
        cam = take.camera(args.cam)
    except KeyError:
        raise UsageError("take has no camera %r (cameras: %s)" % (args.cam, ", ".join(c.id for c in take.cameras)))
    frame = freeze_shots(bullet_time_plan(take.frame_count, args.frame))[0].capture_frame
    rgb = take.read_rgb(cam.id, frame)
    mask = take.read_mask(cam.id, frame)
    matte = "take"
    if mask is None or not mask.any():
        mask, matte = depth_band_matte(take.read_depth_m(cam.id, frame)), "depth_band"
    image, crop = sv3d_input(rgb, mask, SV3D_SIZE, args.margin)

    client: Optional[ComfyClient] = None
    ckpt = args.ckpt
    tag = _tag(take)
    upload_name = "bt_%s_f%06d_%s_sv3d.png" % (tag, frame, cam.id)
    wf_kw = dict(video_frames=SV3D_FRAMES, elevation=args.elevation, width=SV3D_SIZE, height=SV3D_SIZE,
                 seed=args.seed, steps=args.steps, cfg=args.cfg, guidance=args.guidance)
    if not args.dry_run:
        client = _connect(args)
        client.check_nodes(sv3d_workflow("probe.png", guidance=args.guidance))
        ckpt = client.check_model("ImageOnlyCheckpointLoader", "ckpt_name", args.ckpt)
    variant = sv3d_variant(ckpt, args.variant)

    out_dir = Path(take.root) / "bullet" / "sv3d"
    destination = out_dir
    with staged_outputs(destination, SV3D_FILES) as out_dir:
        _save(out_dir / "input.png", image)
        print("[comfy] sv3d %s frame %d %s (matte: %s, model: sv3d_%s), %s"
              % (tag, frame, cam.id, matte, variant, "dry run" if args.dry_run else client.base_url))
        if variant == "u" and args.elevation:
            print("  note: sv3d_u is not camera-conditioned and ignores --elevation (only sv3d_p uses it)")
        views = []
        if args.dry_run:
            _write_json(out_dir / "workflow.json", sv3d_workflow(upload_name, ckpt_name=ckpt, **wf_kw))
        else:
            stored = client.upload_image(png_bytes(image), upload_name)
            images = client.run(sv3d_workflow(stored, ckpt_name=ckpt, **wf_kw), timeout_s=args.timeout)
            n = len(images)
            azimuths = sv3d_azimuths(n, variant)
            for i, (data, yaw) in enumerate(zip(images, sv3d_yaws(n, variant))):
                _save(out_dir / ("view_%03d.png" % i), decode_rgb(data))
                # SV3D orbits stay at the input view's elevation (sv3d_u: paper, static orbits;
                # sv3d_p: the same elevation is sent for every frame), so the offset from cam0 is 0.
                views.append({"file": "view_%03d.png" % i, "yaw_deg": yaw, "pitch_deg": 0.0,
                              "sv3d_azimuth_deg": round(azimuths[i], 4)})
            if n != SV3D_FRAMES:
                print("  warning: expected %d frames, got %d" % (SV3D_FRAMES, n))
            print("  received %d views" % n)
        n_views = len(views) or SV3D_FRAMES
        _write_json(out_dir / "index.json", {
            "kind": "sv3d", "label": "ComfyUI SV3D (generative 360)", "frame": frame,
            "width": SV3D_SIZE, "height": SV3D_SIZE, "views": views, "source": take.name, "take_dir": tag,
            "server": client.base_url if client else None, "dry_run": bool(args.dry_run),
            "camera": cam.id, "matte": matte, "crop": crop, "input": "input.png", "ckpt": ckpt,
            "seed": args.seed, "elevation_deg": float(args.elevation), "sv3d_variant": variant,
            "guidance": args.guidance, "input_view_index": sv3d_input_view(n_views, variant),
            "yaw_sign": SV3D_YAW_SIGN, "yaw_direction_verified": False,
            "yaw_note": ("yaw_deg = SV3D frame azimuth relative to the input view (input view = yaw 0); "
                         "sv3d_u: frame i at 360*(i+1)/N, last frame = input view; sv3d_p: frame i at "
                         "360*i/(N-1), first frame = input view. Turning direction (yaw_sign) unverified."),
        })
        print("[comfy] wrote %s" % destination)
    return 0


# ----------------------------------------------------------- 3d reconstruct
_MV_SLOT_TARGETS = (("left", 90.0), ("back", 180.0), ("right", 270.0))


def _angular_diff_deg(a: float, b: float) -> float:
    return abs(((float(a) - float(b) + 180.0) % 360.0) - 180.0)


def assign_multiview_slots(cameras: Sequence, pivot, front_cam_id: Optional[str] = None) -> Dict[str, object]:
    """Assign 1..4+ ring cameras to Hunyuan3D MV slots ('front', 'left', 'back', 'right') by azimuth.

    Uses ``front_cam_id`` (or ``cameras[0]``) as 'front' (0 deg) and assigns remaining cameras to
    the globally optimal 1-to-1 slots (left=90, back=180, right=270 deg CCW around +Y from above)
    regardless of USB/serial enumeration order.
    """
    cams = list(cameras)
    if not cams:
        return {}
    front = next((c for c in cams if c.id == front_cam_id), None) if front_cam_id else cams[0]
    if front is None:
        raise UsageError("take has no camera %r (cameras: %s)" % (front_cam_id, ", ".join(c.id for c in cams)))
    out: Dict[str, object] = {"front": front}
    rest = [c for c in cams if c.id != front.id]
    if not rest:
        return out

    _, az0, _ = orbit_params(front.position, pivot)
    rel_az = {c.id: (orbit_params(c.position, pivot)[1] - az0) % 360.0 for c in rest}
    k = min(len(rest), len(_MV_SLOT_TARGETS))
    # Cap candidate pool to closest per slot if >8 cameras to keep permutation search tiny
    if len(rest) > 8:
        chosen = {}
        for _, target in _MV_SLOT_TARGETS:
            for c in sorted(rest, key=lambda x: _angular_diff_deg(rel_az[x.id], target))[:3]:
                chosen[c.id] = c
        cand_cams = list(chosen.values())
    else:
        cand_cams = rest

    best_cost = float("inf")
    best_assign: Tuple[Tuple[str, object], ...] = ()
    for slot_combo in itertools.combinations(_MV_SLOT_TARGETS, k):
        for cam_perm in itertools.permutations(cand_cams, k):
            cost = sum(_angular_diff_deg(rel_az[c.id], target) for (_, target), c in zip(slot_combo, cam_perm))
            if cost < best_cost:
                best_cost = cost
                best_assign = tuple((slot, c) for (slot, _), c in zip(slot_combo, cam_perm))
    for slot, cam in best_assign:
        out[slot] = cam
    return out


def run_reconstruct(args) -> int:
    """Reconstruct a 3D mesh (.glb) or 3D Gaussian Splat (.ply/.spz) via ComfyUI 0.46 native 3D models."""
    take = _load_take(args.take)
    model = args.model
    if model not in RECONSTRUCT_MODELS:
        raise UsageError("--model must be one of %s" % ", ".join(RECONSTRUCT_MODELS))
    frame = freeze_shots(bullet_time_plan(take.frame_count, args.frame))[0].capture_frame
    tag = _tag(take)
    out_dir = Path(take.root) / "bullet" / ("3d_%s" % model.replace("-", "_"))
    destination = out_dir
    with staged_outputs(destination, RECONSTRUCT_FILES) as out_dir:

        client: Optional[ComfyClient] = None
        if not args.dry_run:
            client = _connect(args)

        views_meta: List[Dict[str, object]] = []
        assets_meta: List[Dict[str, object]] = []
        camera_slots: Optional[Dict[str, str]] = None

        cam_id = args.cam if args.cam is not None else take.cameras[0].id

        if model == "moge2":
            try:
                cam = take.camera(cam_id)
            except KeyError:
                raise UsageError("take has no camera %r (cameras: %s)" % (cam_id, ", ".join(c.id for c in take.cameras)))
            rgb = take.read_rgb(cam.id, frame)
            _save(out_dir / "input.png", rgb)
            upload_name = "bt_%s_f%06d_%s_moge.png" % (tag, frame, cam.id)
            moge_name = args.ckpt or DEFAULT_MOGE_MODEL
            wf = moge_3d_workflow(
                upload_name, model_name=moge_name, resolution_level=args.resolution_level,
                decimation=args.decimation, filename_prefix="bt_%s_moge" % tag,
            )
            if client is not None:
                client.check_nodes(wf)
                moge_name = client.check_model("LoadMoGeModel", "model_name", moge_name)
                stored = client.upload_image(png_bytes(rgb), upload_name)
                wf = moge_3d_workflow(
                    stored, model_name=moge_name, resolution_level=args.resolution_level,
                    decimation=args.decimation, filename_prefix="bt_%s_moge" % tag,
                )
                print("[comfy] 3d[moge2] %s frame %d %s -> %s" % (tag, frame, cam.id, client.base_url))
                res = client.run_outputs(wf, timeout_s=args.timeout)
                for idx_3d, item in enumerate(res["3d"]):
                    ext = Path(item["filename"]).suffix or ".glb"
                    dest = out_dir / ("mesh%s" % ext if idx_3d == 0 else "mesh_%d%s" % (idx_3d, ext))
                    dest.write_bytes(item["bytes"])
                    assets_meta.append({"file": dest.name, "bytes": len(item["bytes"])})
                img_names = ("depth.png", "normal.png")
                for i, item in enumerate(res["images"]):
                    fname = img_names[i] if i < len(img_names) else ("view_%03d.png" % i)
                    (out_dir / fname).write_bytes(item["bytes"])
            else:
                _write_json(out_dir / "workflow.json", wf)
                print("[comfy] 3d[moge2] %s frame %d %s (dry run)" % (tag, frame, cam.id))

        elif model == "triposplat":
            try:
                cam = take.camera(cam_id)
            except KeyError:
                raise UsageError("take has no camera %r (cameras: %s)" % (cam_id, ", ".join(c.id for c in take.cameras)))
            rgb = take.read_rgb(cam.id, frame)
            bg_mode = getattr(args, "bg_removal", "auto")
            use_bg = bg_mode in ("auto", "birefnet")

            def _matte_upload() -> Optional[np.ndarray]:
                m = take.read_mask(cam.id, frame)
                if m is None or not m.any():
                    m = depth_band_matte(take.read_depth_m(cam.id, frame))
                if m is None or not m.any():
                    return None
                alpha = np.where(np.asarray(m, bool), 255, 0).astype(np.uint8)
                return np.dstack([rgb, alpha])

            if use_bg:
                upload_arr = rgb
            else:
                matte_arr = _matte_upload()
                if matte_arr is None:
                    raise UsageError("the subject mask is empty - nothing to send to TripoSplat "
                                     "(try --bg-removal birefnet)")
                upload_arr = matte_arr
            _save(out_dir / "input.png", upload_arr)
            upload_name = "bt_%s_f%06d_%s_triposplat.png" % (tag, frame, cam.id)
            unet_name = args.ckpt or DEFAULT_TRIPOSPLAT_UNET
            cv_name = args.clip_vision
            fvae_name = args.flux_vae
            svae_name = args.splat_vae
            bg_name = args.bg_model
            wf_kw = dict(
                unet_name=unet_name, clip_vision_name=cv_name, flux_vae_name=fvae_name,
                splat_vae_name=svae_name, bg_model_name=bg_name, use_bg_removal=use_bg,
                num_gaussians=args.gaussians, seed=args.seed, steps=args.steps or 20,
                cfg=args.cfg if args.cfg is not None else 3.0,
                render_size=args.render_size, orbit_frames=args.views,
                splat_format=args.splat_format, filename_prefix="bt_%s_triposplat" % tag,
            )
            wf = triposplat_3dgs_workflow(upload_name, **wf_kw)
            if client is not None:
                client.check_nodes(wf)
                wf_kw["unet_name"] = client.check_model("UNETLoader", "unet_name", unet_name)
                wf_kw["clip_vision_name"] = client.check_model("CLIPVisionLoader", "clip_name", cv_name)
                wf_kw["flux_vae_name"] = client.check_model("VAELoader", "vae_name", fvae_name)
                wf_kw["splat_vae_name"] = client.check_model("VAELoader", "vae_name", svae_name)
                if use_bg:
                    wf_kw["bg_model_name"] = client.check_model("LoadBackgroundRemovalModel", "bg_removal_name", bg_name)
                stored = client.upload_image(png_bytes(upload_arr), upload_name)
                wf = triposplat_3dgs_workflow(stored, **wf_kw)
                print("[comfy] 3d[triposplat] %s frame %d %s (%d gaussians, %d orbit views) -> %s"
                      % (tag, frame, cam.id, args.gaussians, args.views, client.base_url))
                try:
                    res = client.run_outputs(wf, timeout_s=args.timeout)
                except ComfyError as e:
                    if use_bg and "mask is empty" in str(e).lower():
                        matte_arr = _matte_upload() if bg_mode == "auto" else None
                        if matte_arr is not None:
                            print("[comfy] note: BiRefNet returned an empty foreground mask; "
                                  "retrying with take depth matte (--bg-removal matte)")
                            _save(out_dir / "input.png", matte_arr)
                            wf_kw["use_bg_removal"] = False
                            fb_name = "bt_%s_f%06d_%s_triposplat_matte.png" % (tag, frame, cam.id)
                            client.check_nodes(triposplat_3dgs_workflow(fb_name, **wf_kw))
                            stored_fb = client.upload_image(png_bytes(matte_arr), fb_name)
                            res = client.run_outputs(triposplat_3dgs_workflow(stored_fb, **wf_kw), timeout_s=args.timeout)
                        else:
                            raise ComfyError("%s\n  hint: BiRefNet found no foreground subject; "
                                             "retry with --bg-removal matte" % e)
                    else:
                        raise
                for idx_3d, item in enumerate(res["3d"]):
                    ext = Path(item["filename"]).suffix or ("." + args.splat_format)
                    dest = out_dir / ("splat%s" % ext if idx_3d == 0 else "splat_%d%s" % (idx_3d, ext))
                    dest.write_bytes(item["bytes"])
                    assets_meta.append({"file": dest.name, "bytes": len(item["bytes"])})
                n_img = len(res["images"])
                for i, item in enumerate(res["images"]):
                    fname = "view_%03d.png" % i
                    _save(out_dir / fname, decode_rgb(item["bytes"]))
                    views_meta.append({"file": fname, "yaw_deg": round(360.0 * i / max(1, n_img), 4), "pitch_deg": 0.0})
            else:
                _write_json(out_dir / "workflow.json", wf)
                print("[comfy] 3d[triposplat] %s frame %d %s (dry run)" % (tag, frame, cam.id))

        elif model == "hunyuan3d-mv":
            # Assign up to 4 cameras to (front, left, back, right) by actual world azimuth around pivot
            slot_cams = assign_multiview_slots(take.cameras, take.pivot, front_cam_id=cam_id)
            camera_slots = {slot: cam.id for slot, cam in slot_cams.items()}
            slot_imgs: Dict[str, Tuple[str, np.ndarray]] = {}
            for slot, cam in slot_cams.items():
                rgb = take.read_rgb(cam.id, frame)
                mask = take.read_mask(cam.id, frame)
                if mask is None or not mask.any():
                    mask = depth_band_matte(take.read_depth_m(cam.id, frame))
                cropped, _ = sv3d_input(rgb, mask, size=518, margin=0.12)
                _save(out_dir / ("input_%s.png" % slot), cropped)
                slot_imgs[slot] = ("bt_%s_f%06d_%s_hy3d.png" % (tag, frame, slot), cropped)
            ckpt_name = args.ckpt or DEFAULT_HUNYUAN3D_MV_CKPT
            wf_kw = dict(
                ckpt_name=ckpt_name, seed=args.seed, steps=args.steps or 20,
                cfg=args.cfg if args.cfg is not None else 4.0,
                octree_resolution=args.octree_resolution,
                filename_prefix="bt_%s_hy3d_mv" % tag,
            )
            names_kw = {slot + "_image": slot_imgs[slot][0] for slot in slot_imgs}
            wf = hunyuan3d_mv_workflow(**names_kw, **wf_kw)
            mapping_txt = ", ".join("%s=%s" % (s, cid) for s, cid in camera_slots.items())
            if client is not None:
                client.check_nodes(wf)
                wf_kw["ckpt_name"] = client.check_model("ImageOnlyCheckpointLoader", "ckpt_name", ckpt_name)
                uploaded_kw = {}
                for slot, (uname, arr) in slot_imgs.items():
                    uploaded_kw[slot + "_image"] = client.upload_image(png_bytes(arr), uname)
                wf = hunyuan3d_mv_workflow(**uploaded_kw, **wf_kw)
                print("[comfy] 3d[hunyuan3d-mv] %s frame %d (%s) -> %s"
                      % (tag, frame, mapping_txt, client.base_url))
                res = client.run_outputs(wf, timeout_s=args.timeout)
                for idx_3d, item in enumerate(res["3d"]):
                    ext = Path(item["filename"]).suffix or ".glb"
                    dest = out_dir / ("mesh%s" % ext if idx_3d == 0 else "mesh_%d%s" % (idx_3d, ext))
                    dest.write_bytes(item["bytes"])
                    assets_meta.append({"file": dest.name, "bytes": len(item["bytes"])})
            else:
                _write_json(out_dir / "workflow.json", wf)
                print("[comfy] 3d[hunyuan3d-mv] %s frame %d (%s, dry run)" % (tag, frame, mapping_txt))

        if not args.dry_run and not assets_meta:
            raise ComfyError("reconstruction returned no 3D assets")
        index_3d: Dict[str, object] = {
            "kind": "3d_" + model.replace("-", "_"),
            "label": "ComfyUI 3D (%s)" % model,
            "model": model,
            "frame": frame,
            "source": take.name,
            "take_dir": tag,
            "server": client.base_url if client else None,
            "dry_run": bool(args.dry_run),
            "seed": args.seed,
            "assets": assets_meta,
            "views": views_meta,
        }
        if camera_slots is not None:
            index_3d["camera_slots"] = camera_slots
        _write_json(out_dir / "index.json", index_3d)
        print("[comfy] wrote %s (%d 3D asset(s), %d view(s))" % (destination, len(assets_meta), len(views_meta)))
    return 0


# --------------------------------------------------------------------- CLI
def _server_opts(q: argparse.ArgumentParser) -> None:
    q.add_argument("--server", default=os.environ.get("COMFYUI_URL", DEFAULT_URL),
                   help="ComfyUI URL (default %(default)s; env COMFYUI_URL)")
    q.add_argument("--timeout", type=float, default=1200.0, help="max seconds per ComfyUI job")
    q.add_argument("--poll", type=float, default=0.5, help=argparse.SUPPRESS)
    q.add_argument("--seed", type=int, default=1234, help="sampler seed (same for every view)")
    q.add_argument("--dry-run", action="store_true",
                   help="no server: write inputs + exact workflow JSON (+ a cheap local fill)")


def register(subparsers) -> None:
    p = subparsers.add_parser("comfy", help="ComfyUI generative fill: novel-view inpaint / SV3D 360 orbit",
                              description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="comfy_cmd", metavar="<action>")

    q = sp.add_parser("inpaint", help="render bullet-time views, AI-fill disocclusion holes")
    q.add_argument("--take", required=True)
    q.add_argument("--frame", "--freeze", dest="frame", type=int, default=None,
                   help="capture frame to freeze on (default: middle, as export-web/export-unreal --freeze)")
    q.add_argument("--mode", choices=MODES, default=None, help="default: sweep (1 camera) / orbit (multi)")
    q.add_argument("--orbit-deg", type=float, default=None, help="sweep amplitude / orbit angle")
    q.add_argument("--views", type=int, default=9, help="views sampled evenly over the plan")
    q.add_argument("--yaws", default=None, help="explicit yaws, e.g. --yaws=-30,-15,0,15,30 (note the '=')")
    q.add_argument("--pitch", type=float, default=0.0, help="elevation offset (deg)")
    q.add_argument("--orbit-seconds", type=float, default=3.0,
                   help="plan orbit duration (only recorded in index.json plan_meta, as export-web)")
    q.add_argument("--width", type=int, default=None, help="render width (default: cam0 width)")
    q.add_argument("--backend", choices=("auto",) + INPAINT_BACKENDS, default="sd15",
                   help="inpainting workflow: auto (best ready for GPU/server), sd15 (default), "
                        "lama (fast non-hallucinating big-lama.pt), or flux-fill (FLUX.1 Fill [dev] for 48GB)")
    q.add_argument("--edge-jump", type=float, default=0.10,
                   help="drop stereo flying pixels across depth jumps > ratio before rendering (0 disables)")
    q.add_argument("--island-erosions", type=int, default=2,
                   help="morphological opening radius to absorb isolated flying-pixel specks into holes (0 disables)")
    q.add_argument("--ckpt", default=None,
                   help="model filename (default per backend: sd-v1-5-inpainting.ckpt / big-lama.pt / flux1-fill-dev.safetensors)")
    q.add_argument("--clip1", default=DEFAULT_FLUX_CLIP1, help="FLUX.1 Fill clip_l encoder filename")
    q.add_argument("--clip2", default=DEFAULT_FLUX_CLIP2, help="FLUX.1 Fill t5xxl encoder filename")
    q.add_argument("--vae", default=DEFAULT_FLUX_VAE, help="FLUX.1 Fill VAE filename")
    q.add_argument("--flux-guidance", type=float, default=30.0, help="FLUX.1 Fill FluxGuidance value (default 30.0)")
    q.add_argument("--weight-dtype", choices=("default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"),
                   default="default", help="FLUX.1 Fill UNETLoader weight_dtype")
    q.add_argument("--prompt", default=DEFAULT_INPAINT_PROMPT)
    q.add_argument("--negative", default=DEFAULT_INPAINT_NEGATIVE)
    q.add_argument("--steps", type=int, default=None, help="sampling steps (default: 25 sd15 / 20 flux-fill)")
    q.add_argument("--cfg", type=float, default=None, help="CFG scale (default: 7.0 sd15 / 1.0 flux-fill)")
    q.add_argument("--grow-mask", type=int, default=None, help="mask expansion px (default: 8 sd15 / 4 lama)")
    q.add_argument("--outside", choices=OUTSIDE_POLICIES, default="fill",
                   help="holes no source camera saw (outside the field of view after the orbit): fill = "
                        "cheap local diffusion (default, no AI objects), ai = AI paints them too (old "
                        "behaviour), keep = leave black. Disocclusions always go to the AI")
    q.add_argument("--shell-depth", type=float, default=None, metavar="M",
                   help="depth (m) of the far shell that draws pixels without depth (sky, beyond range) "
                        "with their real colour (default: %g x the p%g of each camera's valid depth)"
                        % (SHELL_SCALE, SHELL_PERCENTILE))
    q.add_argument("--no-shell", action="store_true",
                   help="do not draw no-depth pixels from the far shell (they become holes)")
    _server_opts(q)

    q = sp.add_parser("sv3d", help="Stable Video 3D: hallucinated 21-view 360 orbit of the subject")
    q.add_argument("--take", required=True)
    q.add_argument("--frame", "--freeze", dest="frame", type=int, default=None,
                   help="capture frame to freeze on (default: middle, as export-web/export-unreal --freeze)")
    q.add_argument("--cam", default="cam0")
    q.add_argument("--elevation", type=float, default=0.0,
                   help="elevation (deg) of the input view above the subject's horizon; conditions "
                        "sv3d_p only (sv3d_u ignores it)")
    q.add_argument("--ckpt", default="sv3d_u.safetensors")
    q.add_argument("--variant", choices=("auto", "u", "p"), default="auto",
                   help="SV3D model variant (default: from the checkpoint name); sets the frame->yaw mapping")
    q.add_argument("--margin", type=float, default=0.15, help="crop margin per side, fraction of subject size")
    q.add_argument("--steps", type=int, default=20)
    q.add_argument("--cfg", type=float, default=2.5, help="peak CFG (Stability reference: 2.5)")
    q.add_argument("--guidance", choices=("triangle", "linear"), default="triangle",
                   help="per-frame CFG shape: triangle (min at the input view, as Stability's sampler) "
                        "or linear")
    _server_opts(q)

    q = sp.add_parser("3d", help="3D reconstruction via ComfyUI 0.46 native models (moge2, triposplat, hunyuan3d-mv)")
    q.add_argument("--take", required=True)
    q.add_argument("--model", choices=RECONSTRUCT_MODELS, default="moge2",
                   help="moge2 (8GB metric 3D GLB), triposplat (8GB single-image 3DGS .ply + 360 views), "
                        "or hunyuan3d-mv (1-4 cam ring -> 3D GLB, P8 recommended)")
    q.add_argument("--frame", "--freeze", dest="frame", type=int, default=None,
                   help="capture frame to reconstruct (default: middle)")
    q.add_argument("--cam", default=None,
                   help="camera ID (source for moge2/triposplat, or front reference for hunyuan3d-mv; default: first camera)")
    q.add_argument("--ckpt", default=None, help="override primary model filename")
    q.add_argument("--resolution-level", type=int, default=9, help="MoGe-2 detail level (0..9)")
    q.add_argument("--decimation", type=int, default=2, help="MoGe-2 mesh vertex stride (1..8)")
    q.add_argument("--bg-removal", choices=("auto", "birefnet", "matte"), default="auto",
                   help="TripoSplat foreground mask: auto (BiRefNet, falling back to depth matte if empty), "
                        "birefnet (RGB AI), or matte (take depth mask)")
    q.add_argument("--bg-model", default=DEFAULT_BIREFNET_MODEL)
    q.add_argument("--clip-vision", default=DEFAULT_TRIPOSPLAT_CLIP_VISION)
    q.add_argument("--flux-vae", default=DEFAULT_TRIPOSPLAT_FLUX_VAE)
    q.add_argument("--splat-vae", default=DEFAULT_TRIPOSPLAT_VAE)
    q.add_argument("--gaussians", type=int, default=262144, help="TripoSplat splat count (32768..1048576)")
    q.add_argument("--splat-format", choices=("ply", "spz", "ksplat"), default="ply")
    q.add_argument("--render-size", type=int, default=512, help="TripoSplat 360 orbit render resolution")
    q.add_argument("--views", type=int, default=12, help="TripoSplat 360 orbit preview frame count")
    q.add_argument("--octree-resolution", type=int, default=256, help="Hunyuan3D VAE octree resolution (16..512)")
    q.add_argument("--steps", type=int, default=None, help="sampling steps (default 20)")
    q.add_argument("--cfg", type=float, default=None, help="CFG scale (default 3.0 triposplat / 4.0 hunyuan3d-mv)")
    _server_opts(q)

    q = sp.add_parser("dump-workflows", help="write the API-format workflow JSON files")
    q.add_argument("--out", default=str(ROOT / "comfy" / "workflows"))

    p.set_defaults(func=main, _comfy_parser=p)


def main(args: argparse.Namespace) -> int:
    cmd = getattr(args, "comfy_cmd", None)
    try:
        if cmd == "inpaint":
            return run_inpaint(args)
        if cmd == "sv3d":
            return run_sv3d(args)
        if cmd == "3d":
            return run_reconstruct(args)
        if cmd == "dump-workflows":
            for path in dump_workflows(args.out):
                print("wrote", path)
            return 0
    except (ComfyError, UsageError, FileNotFoundError, PermissionError) as e:
        sys.stderr.write("[comfy] error: %s\n" % e)
        return 2
    parser = getattr(args, "_comfy_parser", None)
    if parser is not None:
        parser.print_help()
    return 1
