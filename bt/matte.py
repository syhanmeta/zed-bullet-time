"""Subject matte from depth (no AI needed): keep pixels inside a depth band.

ZED 2i depth makes a decent first-pass matte for a performer standing apart
from the background. ComfyUI can refine it later; this keeps the prototype
dependency-free (numpy only, no scipy/OpenCV).
"""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np


def _shift_or(mask: np.ndarray) -> np.ndarray:
    p = np.pad(mask, 1, constant_values=False)
    h, w = mask.shape
    out = np.zeros_like(mask)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            out |= p[dy : dy + h, dx : dx + w]
    return out


def dilate(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    m = np.asarray(mask, dtype=bool)
    for _ in range(max(0, int(iterations))):
        m = _shift_or(m)
    return m


def erode(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    m = np.asarray(mask, dtype=bool)
    for _ in range(max(0, int(iterations))):
        m = ~_shift_or(~m)
    return m


def auto_band(
    depth_m: np.ndarray,
    center_frac: float = 0.3,
    margin_m: float = 0.6,
    window_m: float = 0.5,
    min_frac: float = 0.08,
) -> Tuple[float, float]:
    """Guess the subject's depth band: the nearest substantial surface in the image centre.

    The valid depths of the central window are sorted; the first ``window_m`` slice that holds
    at least ``min_frac`` of them is the subject, band = its median +- ``margin_m``. (A plain
    median lands on the background when the performer covers only ~1/4 of the window, as with
    the ZED 2i's ~100 deg lens at 3 m.) Fewer than 10 valid centre pixels: their median.
    """
    d = np.asarray(depth_m, dtype=np.float32)
    h, w = d.shape
    ch, cw = max(1, int(h * center_frac)), max(1, int(w * center_frac))
    win = d[(h - ch) // 2 : (h + ch) // 2, (w - cw) // 2 : (w + cw) // 2]
    v = win[np.isfinite(win) & (win > 0)]
    if v.size == 0:
        v = d[np.isfinite(d) & (d > 0)]
    if v.size == 0:
        return 0.3, 3.0
    if v.size < 10:
        z = float(np.median(v))
    else:
        v = np.sort(v)
        need = max(1, int(min_frac * v.size))
        counts = np.searchsorted(v, v + np.float32(window_m), side="right") - np.arange(v.size)
        hits = np.nonzero(counts >= need)[0]
        i = int(hits[0]) if hits.size else int(np.argmax(counts))
        z = float(np.median(v[i : i + int(counts[i])]))
    return max(0.05, z - margin_m), z + margin_m


def depth_band_matte(
    depth_m: np.ndarray,
    near_m: Optional[float] = None,
    far_m: Optional[float] = None,
    open_iter: int = 1,
    close_iter: int = 2,
) -> np.ndarray:
    """Boolean subject mask = near <= depth <= far, cleaned by open/close."""
    d = np.asarray(depth_m, dtype=np.float32)
    if near_m is None or far_m is None:
        n, f = auto_band(d)
        near_m = n if near_m is None else near_m
        far_m = f if far_m is None else far_m
    m = np.isfinite(d) & (d >= near_m) & (d <= far_m)
    if open_iter:
        m = dilate(erode(m, open_iter), open_iter)
    if close_iter:
        m = erode(dilate(m, close_iter), close_iter)
    return m


def bbox(mask: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    """(x0, y0, x1, y1) inclusive-exclusive bounding box of True pixels, or None."""
    ys, xs = np.nonzero(np.asarray(mask))
    if xs.size == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
