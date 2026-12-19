"""Conservative missing-depth recovery from a fixed, synchronized RGB-D camera."""
import numpy as np

from .matte import dilate


def _median(samples, valid):
    # Ignore invalid samples without nanmedian warnings on empty columns.
    ordered = np.sort(np.where(valid, samples, np.inf), axis=0)
    n = valid.sum(axis=0)
    col = np.arange(n.size)
    return np.where(n, (ordered[(n-1)//2, col] + ordered[n//2, col]) * .5, 0)


def recover(take, camera, frame, rgb, depth, radius, mask=None):
    """Only write missing pixels supported before AND after the target frame."""
    if not 1 <= radius <= 22:
        raise ValueError("temporal radius must be 1..22")
    holes = depth == 0
    if mask is not None:
        holes &= mask
    y, x = np.nonzero(holes)
    result = depth.copy()
    stats = dict(camera=camera, radius=radius, holes=len(y), filled=0,
                 neighbors=[], candidates=0)
    if not len(y) or frame in (0, take.frame_count-1):
        return result, stats
    samples, earlier = [], []
    stable = np.ones(len(y), bool)
    target = rgb.astype(np.int16)
    times = take.timestamps_ms
    for i in range(max(0,frame-radius), min(take.frame_count,frame+radius+1)):
        if i == frame:
            continue
        if max(i,frame) < len(times):
            delta = (times[i] - times[frame]) * take.fps / 1000
            if np.isfinite(delta) and abs(delta - (i-frame)) > 1.5:
                continue
        source = take.read_rgb(camera,i)
        if source.shape != rgb.shape:
            raise ValueError("temporal RGB size mismatch")
        changed = np.max(np.abs(source-target), axis=2) > 18
        quiet = ~dilate(changed)[y,x]
        if abs(i-frame) == 1:
            stable &= quiet
        z = take.read_depth_m(camera,i)[y,x]
        if mask is not None:
            other = take.read_mask(camera,i)
            if other is None:
                continue
            quiet &= other[y,x]
        samples.append(np.where(quiet & np.isfinite(z) & (z>0), z, 0))
        earlier.append(i < frame)
        stats["neighbors"].append(i)
    if not any(earlier) or all(earlier):
        return result, stats
    a = np.stack(samples)
    left = np.asarray(earlier)[:,None]
    # Bound the size of the sort and distance scratch arrays on HD takes.
    for start in range(0, len(y), 65536):
        sl = slice(start,start+65536)
        z = a[:,sl]
        valid = z>0
        median = _median(z, valid)
        inlier = valid & (abs(z-median) <= np.maximum(.012, .025*median))
        support = inlier.sum(0)
        ok = (inlier & left).any(0) & (inlier & ~left).any(0)
        ok &= (support >= min(3,len(samples))) & (support*4 >= valid.sum(0)*3)
        ok &= stable[sl]
        stats["candidates"] += int(ok.sum())
        result[y[sl][ok],x[sl][ok]] = _median(z,inlier)[ok]
    # Suppress isolated returns, particularly near silhouettes and glossy surfaces.
    padded = np.pad(result,1)
    count = np.zeros(len(y),np.uint8)
    z = result[y,x]
    for dy,dx in np.ndindex(3,3):
        if (dy,dx) != (1,1):
            neighbor = padded[y+dy,x+dx]
            count += (neighbor>0) & (abs(neighbor-z) <= np.maximum(.02,.04*z))
    result[y[count<2],x[count<2]] = 0
    stats["filled"] = int((result[y,x]>0).sum())
    return result, stats

def anchor_front(front, measured, recovered):
    """Place temporal estimates in the same dense grid as the front layer.

    Reject large disagreements to avoid punching out triangles at an occlusion.
    Never alter measured depth or turn temporal evidence into a second TSDF sheet.
    """
    available = (measured == 0) & (recovered > 0)
    # Fade temporal weight to zero at 2% disagreement. Limit movement of
    # existing triangles to 0.5% of the temporal depth (peak of t*(1-t)).
    z = recovered[available]
    f = front[available]
    weight = np.maximum(0, 1 - abs(f-z)/(.02*z))
    weight[f == 0] = 1
    front[available] = f + weight*(z-f)
    return int((weight > 0).sum())
