"""Sparse projective TSDF fusion and surface nets in take world coordinates."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from .bundle import Take
from .geometry import (invert_pose, orbit_from_reference, render_points,
                       transform_points, unproject_depth)
from .gltf import accessor_array, read_glb, write_glb


def points(view):
    c, pose, depth, rgb = view
    xyz, valid = unproject_depth(depth, c.fx, c.fy, c.cx, c.cy)
    return transform_points(pose, xyz), rgb[valid]


def moge_grid(mesh):
    doc, binary = read_glb(mesh)
    attrs = doc["meshes"][0]["primitives"][0]["attributes"]
    uv = accessor_array(doc, binary, attrs["TEXCOORD_0"])
    z = -accessor_array(doc, binary, attrs["POSITION"])[:, 2]
    if not ((uv >= 0) & (uv <= 1)).all() or not np.all(np.isfinite(z) & (z > 0)):
        raise ValueError("expected camera-local MoGe depth and normalized UV")
    size = tuple(np.rint(1 / np.min(uv[uv > 0])).astype(int) + 1 for uv in uv.T)
    if not (1 < size[0] <= 8192 and 1 < size[1] <= 8192):
        raise ValueError("expected regular MoGe UV grid")
    grid = np.zeros(size[::-1], np.float32)
    x, y = np.rint(uv * (np.array(size) - 1)).astype(int).T
    grid[y, x] = z
    return grid


def front_view(root, take, frame, measured):
    from .depth_completion import complete_front
    directory = root / "bullet/3d_moge2"
    meta = json.loads((directory / "index.json").read_text(encoding="utf8"))
    c, pose, ref, rgb = measured
    if (meta["frame"] != frame or meta.get("source") != take.name or
            not np.array_equal(np.asarray(Image.open(directory / "input.png").convert("RGB")), rgb)):
        raise ValueError("front MoGe input must match this take and frame")
    depth, info = complete_front(moge_grid(directory / "mesh.glb"), rgb, ref)
    return (c, pose, depth, rgb), info


def ai_view(root, take, frame, number, mesh, measured):
    """Use the UV layout of a local MoGe-2 GLB, never its guessed camera FOV."""
    directory = root / "bullet/inpaint"
    meta = json.loads((directory / "index.json").read_text(encoding="utf8"))
    if meta["frame"] != frame or not 0 <= number < len(meta["views"]):
        raise ValueError("AI frame/view mismatch")
    v = meta["views"][number]
    c = take.cameras[0].scaled(meta["width"], meta["height"])
    pose = orbit_from_reference(c.pose, take.pivot, v["yaw_deg"], v["pitch_deg"])
    rgb = np.asarray(Image.open(directory / v["file"]).convert("RGB"))
    mask = np.asarray(Image.open(directory / v["mask"]).convert("L")) > 127
    grid = moge_grid(mesh)
    depth = np.asarray(Image.fromarray(grid).resize((c.width, c.height), Image.NEAREST))
    ref = render_points(*points(measured), pose, c.fx, c.fy, c.cx, c.cy,
                        c.width, c.height, splat=1)[1]
    match = (ref > 0) & (depth > 0) & ~mask
    if match.sum() < 500:
        raise ValueError("insufficient overlap for MoGe scale")
    scale = float(np.median(ref[match] / depth[match]))
    depth = depth * scale
    error = float(np.median(abs(depth[match] / ref[match] - 1)))
    if error > .10:
        raise ValueError("MoGe median relative error exceeds 10%")
    depth[~mask | (ref > 0)] = 0
    return (c, pose, depth, rgb), dict(view=number, scale=scale,
        median_relative_error=error, candidate_pixels=int((depth > 0).sum()))


# Signed lattice coordinates packed into positive, sortable int64 keys.
STEP = np.array([1, 1 << 21, 1 << 42], np.int64)
OFFSET = 1 << 20


def unpack(keys):
    return ((keys[:, None] // STEP) % (2 * OFFSET)) - OFFSET


def integrate(views, measured_count, voxel):
    samples = []
    for view in views:
        xyz, _ = points(view)
        grid = np.rint(xyz / voxel).astype(np.int64)
        if np.any(abs(grid) >= OFFSET - 3):
            raise ValueError("scene exceeds lattice bounds")
        samples.append((grid + OFFSET) @ STEP)
    def lattice(group):
        base = np.unique(np.concatenate(group))
        return np.unique((base[:, None] + np.r_[0, STEP, -STEP]).ravel())
    keys = lattice(samples[:measured_count])
    observed_grid = None
    if measured_count < len(samples):
        original = keys
        keys = np.union1d(original, lattice(samples[measured_count:]))
        observed_grid = np.isin(keys, original, assume_unique=True)
    xyz = unpack(keys) * voxel
    sdf = np.zeros(len(keys))
    rgb = np.zeros((len(keys), 3))
    count = np.zeros(len(keys), np.int32)
    blocked = np.zeros(len(keys), bool)
    for i, (c, pose, depth, image) in enumerate(views):
        x, y, z = transform_points(invert_pose(pose), xyz).T
        valid = z > .01
        u = np.rint(c.fx * x / z.clip(.01) + c.cx).astype(int)
        v = np.rint(c.fy * y / z.clip(.01) + c.cy).astype(int)
        ids = np.flatnonzero(valid & (u >= 0) & (v >= 0) & (u < c.width) & (v < c.height))
        obs = depth[v[ids], u[ids]]
        delta = obs - z[ids]
        near = (obs > 0) & (abs(delta) <= 2.5 * voxel)
        if i < measured_count:
            # Reject generated surfaces in measured free space or on observed surfaces.
            blocked[ids[(obs > 0) & (delta >= -2.5 * voxel)]] = True
            if observed_grid is not None:
                near &= observed_grid[ids]
        else:
            near &= ~blocked[ids]
        j = ids[near]
        sdf[j] += delta[near]
        rgb[j] += image[v[j], u[j]]
        count[j] += 1
    denom = count.clip(1)
    return keys, sdf / denom, rgb / denom[:, None], count, blocked


def surface(keys, sdf, rgb, count, blocked, voxel):
    """Each crossing edge contributes one oriented quad and four cell votes."""
    cells, hits, colors, generated = [], [], [], []
    for axis, step in enumerate(STEP):
        j = np.searchsorted(keys, keys + step).clip(max=len(keys)-1)
        valid = (keys[j] == keys + step) & (count > 0) & (count[j] > 0)
        i = np.flatnonzero(valid & ((sdf < 0) != (sdf[j] < 0)))
        j = j[i]
        t = (sdf[i] / (sdf[i] - sdf[j]))[:, None]
        p = unpack(keys[i]).astype(float)
        p[:, axis] += t[:, 0]
        hits.append(p)
        colors.append(rgb[i] + t * (rgb[j] - rgb[i]))
        generated.append(~blocked[i] | ~blocked[j])
        a, b = STEP[(axis+1) % 3], STEP[(axis+2) % 3]
        quad = keys[i, None] - [0, a, a+b, b]
        flip = sdf[i] >= 0
        quad[flip] = quad[flip, ::-1]
        cells.append(quad)
    quads = np.concatenate(cells)
    if not len(quads):
        raise ValueError("no surface crossings; check depth, masks and voxel size")
    unique, inv = np.unique(quads.ravel(), return_inverse=True)
    # A generated crossing can share a vertex but cannot move a measured one.
    synthetic = np.concatenate(generated)
    real = np.repeat(~synthetic, 4)
    vote = real | (np.bincount(inv, real)[inv] == 0)
    weights = np.bincount(inv, vote)
    def average(values):
        return np.column_stack([np.bincount(inv, np.repeat(col, 4) * vote) / weights
                                for col in np.concatenate(values).T])
    pos = average(hits) * voxel
    color = average(colors).clip(0, 255) / 255
    linear = np.where(color <= .04045, color / 12.92, ((color + .055) / 1.055)**2.4)
    faces = inv.reshape(-1, 4)[:, [0,1,2,0,2,3]].reshape(-1, 3)
    a, b, c = pos[faces].transpose(1,0,2)
    faces = faces[np.linalg.norm(np.cross(b-a, c-a), axis=1) > voxel**2 * 1e-7]
    if not len(faces):
        raise ValueError("only degenerate triangles")
    used, ids = np.unique(faces.ravel(), return_inverse=True)
    return dict(positions=pos[used], colors=linear[used], indices=ids.reshape(-1,3)), int(np.concatenate(generated).sum())


def register(subparsers):
    p = subparsers.add_parser("fuse", help="Fuse calibrated RGB-D cameras into a colored GLB")
    p.add_argument("--take", type=Path, required=True)
    p.add_argument("--frame", "--freeze", type=int)
    p.add_argument("--voxel", type=float, default=.015, help="grid spacing in metres")
    p.add_argument("--matte-only", action="store_true")
    p.add_argument("--temporal", type=int, default=0, metavar="RADIUS",
                   help="fixed-camera depth recovery from up to RADIUS frames each side (0 off, max 22)")
    p.add_argument("--front-moge", action="store_true", help="fill missing stereo depth using matching frontal MoGe and original RGB")
    p.add_argument("--moge", nargs=2, action="append", metavar=("VIEW_INDEX","GLB"))
    p.add_argument("--out", type=Path)
    p.set_defaults(func=main)


def main(args):
    take = Take.load(args.take)
    frame = take.frame_count // 2 if args.frame is None else args.frame
    if not 0 <= frame < take.frame_count or not .001 <= args.voxel <= .25:
        raise ValueError("invalid frame or voxel size (0.001 to 0.25 m)")
    views, temporal = [], []
    recovered = None
    for c in take.cameras:
        mask = None
        rgb = take.read_rgb(c.id, frame)
        depth = take.read_depth_m(c.id, frame)
        if args.matte_only:
            mask = take.read_mask(c.id, frame)
            if mask is None:
                raise ValueError("missing matte for " + c.id)
            depth = np.where(mask, depth, 0)
        if args.temporal:
            from .temporal import recover
            recovered, stats = recover(take, c.id, frame, rgb, depth, args.temporal, mask)
            temporal.append(stats)
            if not args.front_moge:
                depth = recovered
        views.append((c, c.pose, depth, rgb))
    n = len(views)
    ai = []
    if (args.front_moge or args.moge) and (n != 1 or args.matte_only):
        raise ValueError("MoGe fill requires a full single-camera take")
    reference = views[0]
    if args.front_moge:
        front, info = front_view(args.take, take, frame, reference)
        if recovered is not None:
            from .temporal import anchor_front
            temporal[0]["front_used"] = anchor_front(front[2], reference[2], recovered)
        ai.append(info)
        c, pose, measured, image = reference
        reference = (c, pose, np.where(measured > 0, measured, front[2]), image)
    for index, path in args.moge or []:
        view, info = ai_view(args.take, take, frame, int(index), path, views[0])
        if args.front_moge:
            # Keep side estimates outside the source frustum or behind the front layer.
            c, pose, depth, image = view
            xyz, valid = unproject_depth(depth, c.fx, c.fy, c.cx, c.cy)
            cam = reference[0]
            x,y,z = transform_points(invert_pose(reference[1]) @ pose, xyz).T
            u = cam.fx*x/z.clip(.01) + cam.cx
            v = cam.fy*y/z.clip(.01) + cam.cy
            keep = (z > .01) & ((u < -.5) | (v < -.5) | (u >= cam.width-.5) | (v >= cam.height-.5))
            source = reference[2][np.rint(v).astype(int).clip(0,cam.height-1),
                                  np.rint(u).astype(int).clip(0,cam.width-1)]
            keep |= (source > 0) & (z > source + max(.04, 3*args.voxel))
            depth[valid] *= keep
            info["candidate_pixels"] = int(keep.sum())
        views.append(view)
        ai.append(info)
    volume = integrate(views, n, args.voxel)
    mesh, generated = surface(*volume, args.voxel)
    count, blocked = volume[-2:]
    if args.front_moge:
        from .depth_completion import add_front_layer
        ai[0]["triangles"] = add_front_layer(mesh, front)
    report = dict(frame=frame, temporal=temporal, voxel_m=args.voxel, cameras=n, ai=ai,
                  shared_measured_nodes=int(((count >= 2) & blocked).sum()),
                  ai_influenced_quads=generated, vertices=len(mesh["positions"]),
                  triangles=len(mesh["indices"]))
    suffix = "_t%d" % args.temporal if args.temporal else ""
    out = args.out or args.take / "fusion" / ("%06d%s.glb" % (frame, suffix))
    if out.suffix.lower() != ".glb":
        raise ValueError("--out must be a .glb")
    out.parent.mkdir(exist_ok=True, parents=True)
    write_glb(out, [mesh])
    out.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(out, report)
    return 0
