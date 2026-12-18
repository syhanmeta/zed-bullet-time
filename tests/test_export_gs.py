"""Tests for bt.export_gs (3DGS / 4DGS anisotropic depth-disk PLY export)."""
import argparse
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest

from bt import export_gs as EGS
from bt import geometry as G
from bt.bundle import CameraInfo, Take
from bt.export_gs import (
    MANIFEST_FORMAT,
    PLY_DTYPE,
    PLY_PROPERTIES,
    SH_C0,
    camera_to_opengl,
    depth_normals_cam,
    export_gs,
    frame_splats,
    logit_to_opacity,
    normals_to_quaternions,
    opacity_to_logit,
    pack_splats,
    quat_to_rot,
    read_gs_ply,
    rgb_to_sh_dc,
    sh_dc_to_rgb,
    write_gs_ply,
)
from bt.export_unreal import export_unreal
from bt.export_web import export_web
from bt.mock_capture import generate


def _cli(argv):
    """Invoke export_gs CLI via a fresh subparser (mirrors bt/__main__.py)."""
    parser = argparse.ArgumentParser(prog="python -m bt")
    sub = parser.add_subparsers(dest="command")
    EGS.register(sub)
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


@pytest.fixture(scope="module")
def take1(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("gs1") / "demo1", frames=5, width=96, height=54, noise=False)


@pytest.fixture(scope="module")
def take4(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("gs4") / "ring4_small", frames=4, cameras=4, width=64, height=36, noise=False)


# --------------------------------------------------------------- PLY codec
def test_ply_header_binary_length_and_roundtrip(tmp_path):
    rng = np.random.default_rng(42)
    n = 123
    pos = rng.normal(size=(n, 3)).astype(np.float32)
    nrm = rng.normal(size=(n, 3))
    nrm = (nrm / np.linalg.norm(nrm, axis=1, keepdims=True)).astype(np.float32)
    f_dc = rng.uniform(-1.5, 1.5, size=(n, 3)).astype(np.float32)
    op = np.full(n, opacity_to_logit(0.9), dtype=np.float32)
    sc = rng.uniform(-7.0, -2.0, size=(n, 3)).astype(np.float32)
    rot = normals_to_quaternions(nrm)

    packed = pack_splats(pos, nrm, f_dc, op, sc, rot)
    assert packed.dtype == PLY_DTYPE
    assert PLY_DTYPE.itemsize == 68  # 17 x float32

    ply_path = tmp_path / "test.ply"
    written = write_gs_ply(ply_path, packed)
    raw = ply_path.read_bytes()
    assert written == len(raw)

    # Verify canonical ASCII LF header and exact binary payload length
    marker = b"end_header\n"
    idx = raw.index(marker)
    header_bytes = raw[:idx + len(marker)]
    assert b"\r" not in header_bytes
    header_lines = header_bytes.decode("ascii").splitlines()
    assert header_lines[0] == "ply"
    assert header_lines[1] == "format binary_little_endian 1.0"
    assert header_lines[2] == "element vertex %d" % n
    assert header_lines[3:-1] == ["property float %s" % p for p in PLY_PROPERTIES]
    assert header_lines[-1] == "end_header"

    payload = raw[idx + len(marker):]
    assert len(payload) == n * 68

    # Exact bit-for-bit round-trip
    loaded = read_gs_ply(ply_path)
    assert loaded.dtype == PLY_DTYPE
    assert np.array_equal(loaded, packed)

    # Dict-input write produces identical bytes
    ply_dict = tmp_path / "dict.ply"
    write_gs_ply(ply_dict, {
        "positions": pos, "normals": nrm, "f_dc": f_dc,
        "opacity": op, "scales": sc, "rotations": rot,
    })
    assert ply_dict.read_bytes() == raw


def test_ply_empty_and_validation_errors(tmp_path):
    empty_path = tmp_path / "empty.ply"
    nbytes = write_gs_ply(empty_path, np.empty(0, dtype=PLY_DTYPE))
    assert nbytes == empty_path.stat().st_size
    loaded = read_gs_ply(empty_path)
    assert len(loaded) == 0 and loaded.dtype == PLY_DTYPE

    # Truncated payload
    bad_trunc = tmp_path / "trunc.ply"
    good = pack_splats(
        np.zeros((2, 3), np.float32), np.tile([0, 0, 1], (2, 1)).astype(np.float32),
        np.zeros((2, 3), np.float32), np.zeros(2, np.float32),
        np.zeros((2, 3), np.float32), np.tile([1, 0, 0, 0], (2, 1)).astype(np.float32),
    )
    write_gs_ply(bad_trunc, good)
    bad_trunc.write_bytes(bad_trunc.read_bytes()[:-4])
    with pytest.raises(ValueError, match="payload length"):
        read_gs_ply(bad_trunc)

    # Non-PLY magic
    bad_magic = tmp_path / "magic.ply"
    bad_magic.write_bytes(b"notply\nend_header\n")
    with pytest.raises(ValueError, match="does not start with 'ply'"):
        read_gs_ply(bad_magic)

    # ASCII format rejected
    bad_ascii = tmp_path / "ascii.ply"
    bad_ascii.write_bytes(b"ply\nformat ascii 1.0\nelement vertex 0\nproperty float x\nend_header\n")
    with pytest.raises(ValueError, match="unsupported PLY format"):
        read_gs_ply(bad_ascii)


# --------------------------------------------------------------- math checks
def test_sh_dc_and_opacity_roundtrip():
    vals = np.arange(256, dtype=np.uint8)
    rgb = np.stack([vals, vals[::-1], np.roll(vals, 73)], axis=1)
    f_dc = rgb_to_sh_dc(rgb)
    assert f_dc.dtype == np.float32
    assert np.allclose(f_dc[0, 0], -0.5 / SH_C0, atol=1e-5)
    assert np.allclose(f_dc[255, 0], 0.5 / SH_C0, atol=1e-5)
    recovered = sh_dc_to_rgb(f_dc)
    assert np.allclose(recovered, rgb / 255.0, atol=1e-6)
    assert np.array_equal(np.round(recovered * 255.0).astype(np.uint8), rgb)

    for p in (0.01, 0.25, 0.5, 0.8, 0.95, 0.999):
        lg = opacity_to_logit(p)
        assert math.isfinite(lg)
        assert logit_to_opacity(lg) == pytest.approx(p, abs=1e-12)
    assert opacity_to_logit(0.95) == pytest.approx(math.log(19.0), rel=1e-12)
    for bad in (0.0, 1.0, -0.1, 1.5, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            opacity_to_logit(bad)


def test_quaternions_unit_norm_and_alignment_including_antiparallel():
    # Canonical axes + exact antiparallel + near-antiparallel edge cases
    special = np.array([
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0],
        [1e-7, 0.0, -1.0],
        [0.0, -1e-6, -1.0],
        [1e-4, -2e-4, -1.0],
        [1e-12, 1e-12, -1.0],
    ], dtype=np.float64)
    rng = np.random.default_rng(7)
    rand = rng.normal(size=(500, 3))
    normals = np.vstack([special, rand])
    normals = normals / np.linalg.norm(normals, axis=1, keepdims=True)

    quats = normals_to_quaternions(normals)
    assert quats.shape == (len(normals), 4) and quats.dtype == np.float32
    assert np.all(np.isfinite(quats))
    assert np.allclose(np.linalg.norm(quats.astype(np.float64), axis=1), 1.0, atol=1e-6)

    # Exact antiparallel (0, 0, -1) -> (0, 1, 0, 0)
    assert np.allclose(quats[1], [0.0, 1.0, 0.0, 0.0], atol=1e-7)

    # Verify R(q) is proper rotation and maps [0, 0, 1] -> normal
    rots = quat_to_rot(quats)
    z_axis = np.array([0.0, 0.0, 1.0])
    mapped = np.einsum("nij,j->ni", rots, z_axis)
    assert np.allclose(mapped, normals, atol=1e-5)
    eye3 = np.broadcast_to(np.eye(3), rots.shape)
    assert np.allclose(np.einsum("nij,nkj->nik", rots, rots), eye3, atol=1e-5)
    assert np.allclose(np.linalg.det(rots), 1.0, atol=1e-5)

    # Empty input
    assert normals_to_quaternions(np.zeros((0, 3))).shape == (0, 4)


def test_depth_normals_cam_planes_floor_boundaries_and_isolated():
    fx, fy, cx, cy = 100.0, 100.0, 7.5, 7.5
    h, w = 16, 16

    # 1) Fronto-parallel plane z = 2.0 -> normal = (0, 0, -1) everywhere
    d_flat = np.full((h, w), 2.0, dtype=np.float32)
    n_flat = depth_normals_cam(d_flat, fx, fy, cx, cy)
    assert n_flat.shape == (h, w, 3) and n_flat.dtype == np.float32
    assert np.allclose(n_flat, [0.0, 0.0, -1.0], atol=1e-6)

    # 2) Tilted plane: a*x + b*y + c*z = 2.0 with (a, b, c) = (-0.5, 0.25, 1.0)
    #    Outward normal facing camera (0, 0, 0) is normalize((0.5, -0.25, -1.0))
    vs, us = np.mgrid[0:h, 0:w]
    rx = (us - cx) / fx
    ry = (vs - cy) / fy
    d_tilt = (2.0 / (-0.5 * rx + 0.25 * ry + 1.0)).astype(np.float32)
    n_tilt = depth_normals_cam(d_tilt, fx, fy, cx, cy)
    want = np.array([0.5, -0.25, -1.0], dtype=np.float64)
    want /= np.linalg.norm(want)
    assert np.allclose(n_tilt, want, atol=1e-4)

    # 3) Horizontal floor y_cam = +1.0 (below camera optical axis) -> normal (0, -1, 0)
    d_floor = np.zeros((h, w), dtype=np.float32)
    below = vs > cy + 2.0
    d_floor[below] = (1.0 * fy / (vs[below] - cy)).astype(np.float32)
    n_floor = depth_normals_cam(d_floor, fx, fy, cx, cy, max_rel_jump=0.5)
    assert np.allclose(n_floor[below], [0.0, -1.0, 0.0], atol=1e-4)

    # 4) Step discontinuity: two fronto-parallel planes at z=1.5 and z=4.0 do not bleed across jump
    d_step = np.full((h, w), 1.5, dtype=np.float32)
    d_step[:, w // 2:] = 4.0
    n_step = depth_normals_cam(d_step, fx, fy, cx, cy, max_rel_jump=0.05)
    assert np.allclose(n_step, [0.0, 0.0, -1.0], atol=1e-6)

    # 5) Isolated single pixel and 1x1 depth map -> fallback (0, 0, -1), zero NaNs
    d_iso = np.zeros((7, 7), dtype=np.float32)
    d_iso[3, 3] = 2.5
    n_iso = depth_normals_cam(d_iso, fx, fy, 3.0, 3.0)
    assert np.all(np.isfinite(n_iso))
    assert np.allclose(n_iso[3, 3], [0.0, 0.0, -1.0], atol=1e-6)

    n_1x1 = depth_normals_cam(np.array([[2.0]], dtype=np.float32), fx, fy, 0.0, 0.0)
    assert n_1x1.shape == (1, 1, 3) and np.allclose(n_1x1[0, 0], [0.0, 0.0, -1.0])


# ------------------------------------------------------------ export tests
def test_single_camera_export_3dgs_and_4dgs(take1, tmp_path):
    out4 = tmp_path / "gs4d"
    m = export_gs(take1, out=out4, stride=1, gs_format="4dgs", scale_mult=0.75, normal_scale=0.15, opacity=0.95)
    assert json.loads((out4 / "manifest.json").read_text(encoding="utf-8")) == m
    assert m["format"] == MANIFEST_FORMAT
    assert m["take"] == "demo1" and m["take_name"] == "mock"
    assert m["fps"] == 30.0 and m["units"] == "m" and m["coordinate_system"] == "RH_Y_UP"
    assert m["gs_format"] == "4dgs" and m["transforms_file"] == "transforms.json"
    assert m["ply_schema"] == list(PLY_PROPERTIES)
    assert [f["capture_frame"] for f in m["frames"]] == [0, 1, 2, 3, 4]
    assert m["frames"][0]["time_norm"] == 0.0 and m["frames"][-1]["time_norm"] == 1.0
    assert m["plan_meta"]["mode"] == "sweep" and m["plan_meta"]["freeze_frame"] == 2
    assert m["total_ply_bytes"] == sum(f["bytes"] for f in m["frames"])
    assert (out4 / "transforms.json").is_file()

    # Inspect freeze frame PLY thoroughly
    f2 = m["frames"][2]
    ply_path = out4 / f2["file"]
    assert ply_path.stat().st_size == f2["bytes"]
    arr = read_gs_ply(ply_path)
    assert len(arr) == f2["splat_count"] and len(arr) > 500
    for field in PLY_PROPERTIES:
        assert np.all(np.isfinite(arr[field])), field

    # Positions, normals, quaternions, scales, opacity consistency
    pos = np.column_stack([arr["x"], arr["y"], arr["z"]]).astype(np.float64)
    nrm = np.column_stack([arr["nx"], arr["ny"], arr["nz"]]).astype(np.float64)
    quats = np.column_stack([arr["rot_0"], arr["rot_1"], arr["rot_2"], arr["rot_3"]]).astype(np.float64)

    # Unit normals facing camera 0
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-5)
    cam0 = take1.cameras[0]
    to_cam = cam0.position[None, :] - pos
    assert np.all(np.sum(nrm * to_cam, axis=1) >= -1e-5)

    # Unit quaternions aligned with normals
    assert np.allclose(np.linalg.norm(quats, axis=1), 1.0, atol=1e-5)
    rots = quat_to_rot(quats)
    mapped_z = np.einsum("nij,j->ni", rots, np.array([0.0, 0.0, 1.0]))
    assert np.allclose(mapped_z, nrm, atol=1e-4)

    # Disk scales match world pixel footprint formula
    pts_cam = G.transform_points(G.invert_pose(cam0.pose), pos)
    z = pts_cam[:, 2]
    expected_r = np.maximum(1e-5, 0.75 * 1.0 * z / math.sqrt(cam0.fx * cam0.fy))
    assert np.allclose(np.exp(arr["scale_0"].astype(np.float64)), expected_r, rtol=1e-5)
    assert np.allclose(arr["scale_0"], arr["scale_1"], atol=1e-6)
    assert np.allclose(np.exp(arr["scale_2"].astype(np.float64)) / np.exp(arr["scale_0"].astype(np.float64)),
                       0.15, rtol=1e-5)

    # Opacity logit matches 0.95
    assert np.allclose(arr["opacity"], opacity_to_logit(0.95), atol=1e-5)

    # Re-exporting as 3dgs into same folder removes stale transforms.json
    m3 = export_gs(take1, out=out4, stride=2, gs_format="3dgs")
    assert m3["gs_format"] == "3dgs" and m3["transforms_file"] is None
    assert not (out4 / "transforms.json").exists()


def test_ring4_fusion_and_transforms_opengl_convention(take4, tmp_path):
    out = tmp_path / "ring4_gs"
    m = export_gs(take4, out=out, stride=1, gs_format="4dgs")
    assert m["plan_meta"]["mode"] == "orbit" and m["plan_meta"]["orbit_deg"] == 360.0
    assert len(m["cameras"]) == 4

    # Single-camera vs 4-camera fusion splat count
    freeze = m["plan_meta"]["freeze_frame"]
    arr4 = read_gs_ply(out / ("frames/frame_%06d.ply" % freeze))
    single_take = Take(
        root=take4.root, name=take4.name, source=take4.source, fps=take4.fps,
        cameras=[take4.cameras[0]], frame_count=take4.frame_count, pivot=take4.pivot,
    )
    arr1 = frame_splats(single_take, freeze, stride=1)
    assert len(arr4) > 3.0 * len(arr1)

    # Normals in world space span all four horizontal directions around the pivot
    nx, nz = arr4["nx"], arr4["nz"]
    assert np.any(nx > 0.7) and np.any(nx < -0.7) and np.any(nz > 0.7) and np.any(nz < -0.7)

    # Verify transforms.json schema and OpenGL camera convention
    tf = json.loads((out / "transforms.json").read_text(encoding="utf-8"))
    cam0 = take4.cameras[0]
    assert tf["camera_model"] == "OPENCV"
    assert tf["w"] == cam0.width and tf["h"] == cam0.height
    assert tf["fl_x"] == pytest.approx(cam0.fx) and tf["fl_y"] == pytest.approx(cam0.fy)
    assert tf["cx"] == pytest.approx(cam0.cx) and tf["cy"] == pytest.approx(cam0.cy)
    assert tf["ply_file_path"] == "frames/frame_%06d.ply" % freeze
    assert (out / tf["ply_file_path"]).is_file()
    assert len(tf["frames"]) == len(m["frames"]) * 4

    times = [e["time"] for e in tf["frames"]]
    assert min(times) == 0.0 and max(times) == 1.0

    # Verify camera_to_opengl and exact projection parity for every ring camera
    rng = np.random.default_rng(11)
    for entry in tf["frames"][:4]:
        # Relative paths resolve cleanly to actual capture files
        assert (out / entry["file_path"]).is_file()
        assert (out / entry["depth_file_path"]).is_file()
        assert (out / entry["mask_path"]).is_file()
        assert "\\" not in entry["file_path"]

        cam = take4.camera(entry["camera_id"])
        T_gl = np.asarray(entry["transform_matrix"], dtype=np.float64)
        assert np.allclose(T_gl, cam.pose @ G.CV_TO_GL, atol=1e-12)
        assert np.allclose(T_gl, camera_to_opengl(cam.pose), atol=1e-12)
        R_gl = T_gl[:3, :3]
        assert np.allclose(R_gl @ R_gl.T, np.eye(3), atol=1e-12)
        assert np.linalg.det(R_gl) == pytest.approx(1.0, abs=1e-12)
        assert np.allclose(T_gl[:3, 3], cam.position, atol=1e-12)

        # cam0 (on +Z looking toward -Z at pivot) -> transform_matrix == eye(4) rotation
        if cam.id == "cam0":
            assert np.allclose(R_gl, np.eye(3), atol=1e-12)

        # Project random points in OpenGL camera space (-Z forward, +Y up) -> exact pixel match with OpenCV
        pts_cv = np.column_stack([rng.uniform(-1, 1, 25), rng.uniform(-1, 1, 25), rng.uniform(1.5, 4.5, 25)])
        pts_world = G.transform_points(cam.pose, pts_cv)
        u_cv, v_cv, _ = G.project_points(pts_cv, cam.fx, cam.fy, cam.cx, cam.cy)

        pts_gl = G.transform_points(G.invert_pose(T_gl), pts_world)
        assert np.all(pts_gl[:, 2] < 0.0)  # OpenGL camera looks along -Z
        u_gl = entry["fl_x"] * (pts_gl[:, 0] / (-pts_gl[:, 2])) + entry["cx"]
        v_gl = entry["cy"] - entry["fl_y"] * (pts_gl[:, 1] / (-pts_gl[:, 2]))
        assert np.allclose(u_gl, u_cv, atol=1e-6)
        assert np.allclose(v_gl, v_cv, atol=1e-6)


def test_matte_only_and_missing_masks_fallback(take1, tmp_path):
    full = frame_splats(take1, 2, stride=1, matte_only=False)
    fg = frame_splats(take1, 2, stride=1, matte_only=True)
    assert 0 < len(fg) < len(full)

    # Every foreground splat projects onto a True mask pixel
    cam0 = take1.cameras[0]
    mask = take1.read_mask("cam0", 2)
    pos = np.column_stack([fg["x"], fg["y"], fg["z"]]).astype(np.float64)
    pts_cam = G.transform_points(G.invert_pose(cam0.pose), pos)
    u, v, _ = G.project_points(pts_cam, cam0.fx, cam0.fy, cam0.cx, cam0.cy)
    ui = np.round(u).astype(int)
    vi = np.round(v).astype(int)
    assert np.all(mask[vi, ui])

    # Take without mask files: --matte-only gracefully falls back to keeping all valid pixels
    no_mask_take = generate(tmp_path / "nomask", frames=2, width=48, height=27, noise=False)
    for f in range(2):
        no_mask_take.frame_path("cam0", f, "mask").unlink()
    s_all = frame_splats(no_mask_take, 0, matte_only=False)
    s_mat = frame_splats(no_mask_take, 0, matte_only=True)
    assert np.array_equal(s_all, s_mat)


def test_stride_every_and_stale_ply_cleanup(take1, tmp_path):
    out = tmp_path / "clean"
    m1 = export_gs(take1, out=out, stride=1, every=1, freeze=2)
    assert [f["capture_frame"] for f in m1["frames"]] == [0, 1, 2, 3, 4]
    assert len(list((out / "frames").glob("frame_*.ply"))) == 5
    cnt_s1 = m1["frames"][2]["splat_count"]

    # Re-export into same dir with stride=2, every=2 -> stale PLYs (1, 3) removed, splats ~1/4
    m2 = export_gs(take1, out=out, stride=2, every=2, freeze=2)
    assert [f["capture_frame"] for f in m2["frames"]] == [0, 2, 4]
    on_disk = sorted(p.name for p in (out / "frames").glob("frame_*.ply"))
    assert on_disk == ["frame_000000.ply", "frame_000002.ply", "frame_000004.ply"]
    cnt_s2 = m2["frames"][1]["splat_count"]
    assert 0.15 * cnt_s1 < cnt_s2 < 0.35 * cnt_s1

    # Stride=2 scales are ~2x larger in linear radius than stride=1
    a1 = frame_splats(take1, 2, stride=1)
    a2 = frame_splats(take1, 2, stride=2)
    assert np.median(np.exp(a2["scale_0"])) == pytest.approx(2.0 * np.median(np.exp(a1["scale_0"])), rel=0.15)


def test_plan_parity_with_web_and_unreal(take1, tmp_path):
    kw = dict(mode="sweep", orbit_deg=25.0, freeze=2, orbit_seconds=1.0)
    m_gs = export_gs(take1, out=tmp_path / "gs", stride=2, pitch=8.0, **kw)
    m_ue = export_unreal(take1, out=tmp_path / "ue", stride=2, pitch=8.0, **kw)
    m_web = export_web(take1, out=tmp_path / "web", max_width=48, pitch_deg=8.0, **kw)

    from bt.timeline import bullet_time_plan

    raw_plan = bullet_time_plan(take1.frame_count, 2, mode="sweep", orbit_deg=25.0, fps=take1.fps,
                                orbit_seconds=1.0, pitch_deg=8.0)
    assert len(m_gs["plan"]) == len(m_ue["plan"]) == len(m_web["plan"]) == len(raw_plan)
    keys = ("t", "capture_frame", "yaw_deg", "pitch_deg", "phase")
    for sg, su, sw, sr in zip(m_gs["plan"], m_ue["plan"], m_web["plan"], raw_plan):
        for k in keys:
            assert sg[k] == su[k] == sw[k], (k, sg, su, sw)
        assert sg["source_frame"] == su["source_frame"]
        want_pose = G.orbit_from_reference(take1.cameras[0].pose, take1.pivot, sr.yaw_deg, sr.pitch_deg)
        assert np.allclose(sg["world_from_cam"], want_pose, atol=1e-12)


def test_single_frame_and_empty_depth_edge_cases(tmp_path):
    # Single-frame take with all-zero depth
    cam = CameraInfo("cam0", 32, 18, 20.0, 20.0, 15.5, 8.5, world_from_cam=G.CV_TO_GL.tolist())
    take = Take.create(tmp_path / "zero", name="zero", source="mock", fps=30.0, cameras=[cam])
    take.write_frame("cam0", 0, np.zeros((18, 32, 3), np.uint8), np.zeros((18, 32), np.float32), timestamp_ms=0.0)
    take.save_meta()

    out = tmp_path / "zero_out"
    m = export_gs(take, out=out, gs_format="4dgs")
    assert len(m["frames"]) == 1
    assert m["frames"][0]["time_norm"] == 0.0
    assert m["frames"][0]["splat_count"] == 0
    loaded = read_gs_ply(out / m["frames"][0]["file"])
    assert len(loaded) == 0
    tf = json.loads((out / "transforms.json").read_text(encoding="utf-8"))
    assert len(tf["frames"]) == 1 and tf["frames"][0]["time"] == 0.0


def test_cli_flags_progress_and_error_handling(take1, tmp_path, capsys):
    out = tmp_path / "cli_out"
    rc = _cli([
        "export-gs", "--take", str(take1.root), "--out", str(out),
        "--format", "4dgs", "--stride", "2", "--every", "2",
        "--scale-mult", "0.8", "--normal-scale", "0.2", "--opacity", "0.9",
        "--matte-only", "--mode", "sweep", "--orbit-deg", "20",
        "--freeze", "2", "--orbit-seconds", "1.0", "--pitch", "5", "--progress",
    ])
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "frame 1/3" in stdout and "PLY frames" in stdout and "transforms.json" in stdout
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["plan_meta"]["matte_only"] is True
    assert m["plan_meta"]["scale_mult"] == 0.8
    assert m["plan_meta"]["normal_scale"] == 0.2
    assert m["plan_meta"]["opacity"] == 0.9

    # Missing take -> rc 2, friendly message mentioning take.json, no traceback
    rc = _cli(["export-gs", "--take", str(tmp_path / "does_not_exist")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "cannot load take" in err and "take.json" in err and "Traceback" not in err

    # Invalid GS parameters -> rc 1, friendly stderr message, no traceback
    for bad_args in (
        ["--opacity", "1.0"],
        ["--opacity", "0.0"],
        ["--scale-mult", "0"],
        ["--normal-scale", "-0.1"],
        ["--stride", "0"],
        ["--every", "0"],
        ["--max-rel-jump", "-0.1"],
    ):
        rc = _cli(["export-gs", "--take", str(take1.root), "--out", str(tmp_path / "bad")] + bad_args)
        assert rc == 1, bad_args
        err = capsys.readouterr().err
        assert "error: export-gs failed" in err and "Traceback" not in err


def test_4cam_view_angle_overlap_dedup(tmp_path):
    t4 = generate(tmp_path / "ring4", frames=2, cameras=4, width=96, height=54)
    out_raw = tmp_path / "gs_raw"
    out_dedup = tmp_path / "gs_dedup"
    m_raw = export_gs(t4, out=out_raw, stride=2, every=2, dedup_overlap=False)
    m_dedup = export_gs(t4, out=out_dedup, stride=2, every=2, dedup_overlap=True, overlap_tol=0.06)
    n_raw = m_raw["frames"][0]["splat_count"]
    n_dedup = m_dedup["frames"][0]["splat_count"]
    # Overlapping surfaces in 4-camera ring are culled significantly without wiping out the scene
    assert m_dedup["plan_meta"]["dedup_overlap"] is True
    assert 0.25 * n_raw < n_dedup < 0.85 * n_raw
    arr = read_gs_ply(out_dedup / m_dedup["frames"][0]["file"])
    for field in arr.dtype.names:
        assert np.isfinite(arr[field]).all(), field
    # CLI --dedup-overlap flag works cleanly
    out_cli = tmp_path / "gs_cli"
    assert _cli(["export-gs", "--take", str(t4.root), "--out", str(out_cli),
                 "--stride", "2", "--every", "2", "--dedup-overlap"]) == 0
    mc = json.loads((out_cli / "manifest.json").read_text(encoding="utf-8"))
    assert mc["plan_meta"]["dedup_overlap"] is True and mc["frames"][0]["splat_count"] == n_dedup


def test_view_angle_overlap_mask_total_order_no_condorcet_holes():
    from bt.bundle import CameraInfo
    from bt.export_gs import view_angle_overlap_mask

    # Construct 3 cameras seeing the SAME surface point at origin with normal [0, 0, 1]
    # at the exact Condorcet counterexample cosines & distances:
    # cam0: cos=0.50, d=2.0; cam1: cos=0.54, d=3.0; cam2: cos=0.58, d=4.0
    specs = [(0.50, 2.0), (0.54, 3.0), (0.58, 4.0)]
    cams = []
    depths = []
    for idx, (cos_v, dist) in enumerate(specs):
        sin_v = math.sqrt(max(0.0, 1.0 - cos_v * cos_v))
        pos = np.array([dist * sin_v, 0.0, dist * cos_v], dtype=np.float64)
        pose = G.look_at(pos, np.zeros(3, dtype=np.float64))
        cams.append(CameraInfo(id="cam%d" % idx, width=64, height=64,
                               fx=60.0, fy=60.0, cx=32.0, cy=32.0,
                               world_from_cam=pose.tolist()))
        dmap = np.full((64, 64), dist, dtype=np.float32)
        depths.append(dmap)

    pts = np.array([[0.0, 0.0, 0.0]], dtype=np.float64)
    nrm = np.array([[0.0, 0.0, 1.0]], dtype=np.float64)
    kept = [bool(view_angle_overlap_mask(i, pts, nrm, cams, depths, overlap_tol=0.06)[0]) for i in range(3)]
    # Strict total order guarantees EXACTLY ONE camera keeps the shared point (zero Condorcet holes!)
    assert sum(kept) == 1
    assert kept == [True, False, False]  # cam0 has highest score cos/d = 0.50/2.0 = 0.25

    # Invalid overlap_tol (NaN or negative) must raise ValueError (M4)
    for bad in (-0.01, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            view_angle_overlap_mask(0, pts, nrm, cams, depths, overlap_tol=bad)
