"""Metric completion for pixels with source colour but no stereo depth."""
import numpy as np
from PIL import Image


def guided_resize(grid, rgb):
    """Joint bilateral 2x2 interpolation, ignoring absent samples and depth jumps."""
    h, w = rgb.shape[:2]
    gh, gw = grid.shape
    x = np.linspace(0, gw-1, w)[None, :]
    y = np.linspace(0, gh-1, h)[:, None]
    ix, iy = x.astype(int), y.astype(int)
    low = rgb[np.rint(np.linspace(0,h-1,gh)).astype(int)[:,None],
              np.rint(np.linspace(0,w-1,gw)).astype(int)].astype(np.float32)
    values, weights = [], []
    for dx, dy in ((0,0), (0,1), (1,0), (1,1)):
        u = (ix + dx).clip(max=gw-1)
        v = (iy + dy).clip(max=gh-1)
        diff = (low[v,u] - rgb) / 28.
        z = grid[v,u]
        weight = (1-abs(x-ix-dx)) * (1-abs(y-iy-dy))
        weights.append(weight * np.exp(-.5 * (diff*diff).sum(2)) * (z > 0))
        values.append(z)
    values, weights = np.stack(values), np.stack(weights)
    anchor = np.take_along_axis(values, weights.argmax(0)[None], axis=0)
    weights *= abs(values-anchor) <= .06 * anchor
    return ((values * weights).sum(0) / weights.sum(0).clip(1e-20)).astype(np.float32)


def calibrate(pred, ref, tile=32):
    """Fit local scale drift using robust per-tile ratios and a global fallback."""
    match = (ref > 0) & (pred > 0) & np.isfinite(pred) & np.isfinite(ref)
    if match.sum() < 500:
        raise ValueError("insufficient overlap for frontal depth")
    ratio = np.zeros_like(pred, dtype=np.float32)
    ratio[match] = ref[match] / pred[match]
    scale = float(np.median(ratio[match]))
    base = float(np.median(abs(scale / ratio[match] - 1)))
    if base > .10:
        raise ValueError("inconsistent frontal depth")
    h, w = ref.shape
    ny, nx = (h+tile-1)//tile, (w+tile-1)//tile
    residual = np.zeros((ny,nx), np.float32)
    support = np.zeros_like(residual)
    for i, j in np.ndindex(ny, nx):
        r = ratio[i*tile:(i+1)*tile, j*tile:(j+1)*tile]
        good = r[abs(r-scale) < .15*scale]
        if good.size >= 32:
            residual[i,j] = np.median(good)-scale
            support[i,j] = 1
    # Normalized convolution extends corrections only near supported tiles.
    def smooth(a):
        padded = np.pad(a, 1)
        total = sum(padded[i:i+ny,j:j+nx] * (2 if i==1 else 1) * (2 if j==1 else 1)
                    for i,j in np.ndindex(3,3))
        return np.asarray(Image.fromarray(total).resize((nx*tile,ny*tile), Image.BILINEAR))[:h,:w]
    local = scale + smooth(residual) / smooth(support).clip(4)
    result = pred * local
    error = float(np.median(abs(result[match]/ref[match]-1)))
    if error > base:
        result, error = pred * scale, base
    return result, dict(scale=scale, global_error=base, median_relative_error=error)


def complete_front(grid, rgb, ref):
    pred = guided_resize(grid, rgb)
    depth, info = calibrate(pred, ref)
    depth[(ref > 0) | ~np.isfinite(depth) | (depth < .1)] = 0
    info.update(view="front", candidate_pixels=int((depth>0).sum()))
    return depth, info


def add_front_layer(mesh, front):
    """Keep full source resolution on near surfaces where voxels undersample colour."""
    from .geometry import mesh_from_depth, transform_points
    c, pose, depth, image = front
    xyz, uv, faces = mesh_from_depth(depth, c.fx, c.fy, c.cx, c.cy,
                                     stride=1, max_rel_jump=.06)
    if not len(faces):
        return 0
    x, y = (uv * [c.width, c.height]).astype(int).T
    color = image[y,x].astype(np.float32) / 255
    linear = np.where(color <= .04045, color / 12.92, ((color + .055) / 1.055)**2.4)
    mesh["indices"] = np.vstack((mesh["indices"], faces + len(mesh["positions"])))
    mesh["positions"] = np.vstack((mesh["positions"], transform_points(pose, xyz)))
    mesh["colors"] = np.vstack((mesh["colors"], linear))
    return len(faces)
