"""Tests for the shared core: bundle format, geometry, timeline, matte, mock."""
import math

import numpy as np
import pytest

from bt import geometry as G
from bt.bundle import CameraInfo, Take, decode_depth, encode_depth
from bt.matte import bbox, depth_band_matte
from bt.mock_capture import SKELETON_NAMES, generate
from bt.timeline import bullet_time_plan, freeze_shots, plan_to_json


def _cam(w=64, h=48, pose=None):
    return CameraInfo("cam0", w, h, 50.0, 52.0, (w - 1) / 2, (h - 1) / 2,
                      (pose if pose is not None else G.CV_TO_GL).tolist())


# ------------------------------------------------------------------ bundle
def test_bundle_roundtrip(tmp_path):
    cam = _cam()
    take = Take.create(tmp_path / "t", "t", "mock", 30, [cam], pivot=[0, 0, -2])
    rng = np.random.default_rng(1)
    rgb = rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)
    depth = rng.uniform(0.3, 19.0, (48, 64)).astype(np.float32)
    depth[0, 0] = np.nan
    depth[0, 1] = -1
    depth[0, 2] = np.inf
    mask = depth > 5
    take.write_frame("cam0", 0, rgb, depth, mask, timestamp_ms=1000.0)
    take.write_frame("cam0", 1, rgb, depth, None, timestamp_ms=1033.3)
    take.set_body_info("BODY_38", [[0, 1]], ["a", "b"])
    take.write_bodies(0, [{"id": 3, "keypoints": [[1, 2, 3], [np.nan, 0, 0]], "confidence": [50, np.nan]}])
    take.save_meta()

    t2 = Take.load(tmp_path / "t")
    assert t2.frame_count == 2 and t2.fps == 30
    assert np.array_equal(t2.read_rgb("cam0", 0), rgb)
    d2 = t2.read_depth_m("cam0", 0)
    assert d2.dtype == np.float32
    assert d2[0, 0] == 0 and d2[0, 1] == 0 and d2[0, 2] == 0
    ok = np.isfinite(depth) & (depth > 0)
    assert np.max(np.abs(d2[ok] - depth[ok])) <= 0.0005 + 1e-6  # 1 mm quantisation
    assert np.array_equal(t2.read_mask("cam0", 0), mask)
    assert t2.read_mask("cam0", 1) is None
    assert abs(t2.frame_time_s(1) - 0.0333) < 1e-3
    b = t2.read_bodies(0)
    assert b[0]["id"] == 3 and b[0]["keypoints"][1] is None and b[0]["confidence"][1] is None
    assert t2.body_info["format"] == "BODY_38"
    assert t2.read_bodies(1) == []


def test_depth_codec_clips():
    d = np.array([[0.0, 70.0, 1.2345]])
    q = encode_depth(d)
    assert q.tolist() == [[0, 65535, 1234 if round(1234.5) == 1234 else 1235]]
    assert abs(decode_depth(q)[0, 2] - 1.2345) < 0.001


def test_camera_scaled_pixel_centres():
    cam = _cam(640, 360)
    s = cam.scaled(320, 180)
    p = np.array([[0.3, -0.2, 2.0]])
    u, v, _ = G.project_points(p, cam.fx, cam.fy, cam.cx, cam.cy)
    u2, v2, _ = G.project_points(p, s.fx, s.fy, s.cx, s.cy)
    assert abs((u[0] + 0.5) * 0.5 - 0.5 - u2[0]) < 1e-9
    assert abs((v[0] + 0.5) * 0.5 - 0.5 - v2[0]) < 1e-9


def test_write_frame_rejects_wrong_size(tmp_path):
    take = Take.create(tmp_path / "t", "t", "mock", 30, [_cam()])
    with pytest.raises(ValueError):
        take.write_frame("cam0", 0, np.zeros((10, 10, 3), np.uint8), np.zeros((10, 10)))


# ---------------------------------------------------------------- geometry
def test_unproject_project_roundtrip():
    cam = _cam()
    depth = np.full((48, 64), 2.0, np.float32)
    depth[10, 20] = 3.5
    depth[0, :] = 0
    pts, valid = G.unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy)
    assert valid.sum() == len(pts) == 47 * 64
    u, v, z = G.project_points(pts, cam.fx, cam.fy, cam.cx, cam.cy)
    vs, us = np.nonzero(valid)
    assert np.allclose(u, us, atol=1e-4) and np.allclose(v, vs, atol=1e-4)
    assert np.allclose(z, depth[valid])


def test_unproject_stride_matches_colour_indexing():
    depth = np.arange(1, 1 + 48 * 64, dtype=np.float32).reshape(48, 64) / 1000
    pts, valid = G.unproject_depth(depth, 50, 50, 32, 24, stride=4)
    assert valid.shape == (12, 16)
    assert np.allclose(pts[:, 2], depth[::4, ::4][valid])


def test_look_at_basis_and_cam0_convention():
    T = G.look_at([0, 0, 0], [0, 0, -3])
    assert np.allclose(T, G.CV_TO_GL)
    for eye in ([1, 2, 3], [-4, 0.5, -1], [0.1, -3, 2]):
        T = G.look_at(eye, [0, 0, -3])
        R = T[:3, :3]
        assert np.allclose(R.T @ R, np.eye(3), atol=1e-9)
        assert abs(np.linalg.det(R) - 1) < 1e-9
        # optical axis points at the target, image-down has negative world-Y component
        f = R[:, 2]
        tgt = np.array([0, 0, -3]) - np.array(eye, float)
        assert np.allclose(f, tgt / np.linalg.norm(tgt))
        assert R[1, 1] <= 1e-9


def test_orbit_roundtrip_and_reference():
    pivot = np.array([0.5, 0.2, -3.0])
    eye = G.orbit_eye(pivot, 2.5, 37.0, 12.0)
    r, az, el = G.orbit_params(eye, pivot)
    assert np.allclose([r, az, el], [2.5, 37.0, 12.0])
    ref = G.look_at([0.1, 0.3, 0.0], pivot)
    same = G.orbit_from_reference(ref, pivot, 0, 0)
    assert np.allclose(same, ref, atol=1e-9)
    turned = G.orbit_from_reference(ref, pivot, 90, 0)
    r0, a0, _ = G.orbit_params(ref[:3, 3], pivot)
    r1, a1, _ = G.orbit_params(turned[:3, 3], pivot)
    assert abs(r0 - r1) < 1e-9 and abs(((a1 - a0) % 360) - 90) < 1e-6


def test_render_points_zbuffer_nearest_wins():
    pose = G.CV_TO_GL  # camera at origin looking down -Z
    pts = np.array([[0, 0, -2.0], [0, 0, -1.0], [0, 0, -3.0]])
    cols = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255]], np.uint8)
    rgb, depth, holes = G.render_points(pts, cols, pose, 50, 50, 10, 10, 21, 21, splat=0)
    assert rgb[10, 10].tolist() == [0, 255, 0]
    assert abs(depth[10, 10] - 1.0) < 1e-6
    assert holes.sum() == 21 * 21 - 1


def test_render_reprojects_capture_view():
    cam = _cam()
    rng = np.random.default_rng(0)
    depth = rng.uniform(1.0, 3.0, (48, 64)).astype(np.float32)
    rgb = rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)
    pts, valid = G.unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy)
    pw = G.transform_points(cam.pose, pts)
    out, d2, holes = G.render_points(pw, rgb[valid], cam.pose, cam.fx, cam.fy, cam.cx, cam.cy, 64, 48, splat=0)
    assert not holes.any()
    assert np.array_equal(out, rgb)
    assert np.allclose(d2, depth, atol=1e-5)


def test_render_splat_depth_tol_keeps_own_pixel_but_foreground_covers():
    cam = _cam()
    rng = np.random.default_rng(1)
    # slanted, noisy surface: the nearer neighbour's splat would win almost everywhere
    vv = np.arange(48, dtype=np.float32)[:, None]
    depth = (4.0 - 0.04 * vv) * (1.0 + rng.normal(0, 0.005, (48, 64)))
    depth = depth.astype(np.float32)
    rgb = rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)
    pts, valid = G.unproject_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy)
    pw = G.transform_points(cam.pose, pts)
    args = (pw, rgb[valid], cam.pose, cam.fx, cam.fy, cam.cx, cam.cy, 64, 48)
    plain, _, _ = G.render_points(*args, splat=1)
    assert np.all(plain == rgb, axis=2).mean() < 0.5  # the old z-buffer shifts/jitters colours
    out, d2, holes = G.render_points(*args, splat=1, depth_tol=0.1)
    assert not holes.any() and np.array_equal(out, rgb)
    assert np.allclose(d2, depth, atol=1e-5)
    # a single near point still covers its 3x3 splat over the far surface
    near = G.transform_points(cam.pose, np.array([[0.0, 0.0, 1.0]]))
    cols = np.vstack([rgb[valid], [[1, 2, 3]]]).astype(np.uint8)
    out2, _, _ = G.render_points(np.vstack([pw, near]), cols, cam.pose, cam.fx, cam.fy, cam.cx, cam.cy,
                                 64, 48, splat=1, depth_tol=0.1)
    u, v = int(round(cam.cx)), int(round(cam.cy))
    assert (out2[v - 1:v + 2, u - 1:u + 2] == [1, 2, 3]).all()


def test_mesh_from_depth_plane_and_winding():
    cam = _cam()
    depth = np.full((48, 64), 2.0, np.float32)
    v, uv, f = G.mesh_from_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride=1)
    assert len(v) == 48 * 64 and len(f) == 2 * 47 * 63
    assert uv.min() > 0 and uv.max() < 1
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    assert np.all(n[:, 2] < 0)  # normals point back at the camera (-Z in camera frame)


def test_mesh_drops_discontinuities_and_invalid():
    depth = np.full((10, 10), 2.0, np.float32)
    depth[:, 5:] = 4.0
    depth[0, 0] = 0
    v, uv, f = G.mesh_from_depth(depth, 10, 10, 5, 5, stride=1, max_rel_jump=0.05)
    z = v[f][:, :, 2]
    assert np.all(z.max(1) - z.min(1) < 1e-6)
    # 9x9 quads; the column of quads spanning the step is dropped (18 tris), plus the
    # one triangle of quad (0,0) that touches the invalid pixel
    assert len(f) == 2 * 9 * 9 - 18 - 1


def test_filter_depth_edges_drops_far_side_only():
    d = np.full((8, 8), 2.0, np.float32)
    d[:, 4:] = 5.0
    out = G.filter_depth_edges(d, 0.05)
    assert np.all(out[:, :4] == 2.0)
    assert np.all(out[:, 4] == 0.0)
    assert np.all(out[:, 5:] == 5.0)


def test_take_point_cloud_world_space(tmp_path):
    take = generate(tmp_path / "m", frames=1, cameras=2, width=64, height=36, noise=False)
    pts, cols, ci = G.take_point_cloud(take, 0, stride=2)
    assert len(pts) == len(cols) == len(ci) > 0
    assert set(np.unique(ci)) == {0, 1}
    # subject points from both cameras should cluster around the pivot
    sp, _, _ = G.take_point_cloud(take, 0, stride=1, use_mask=True)
    c = G.subject_pivot(sp)
    assert np.linalg.norm(c - take.pivot_array) < 0.4


# ---------------------------------------------------------------- timeline
def test_plan_orbit():
    plan = bullet_time_plan(60, freeze_frame=30, mode="orbit", orbit_frames=90)
    assert len(plan) == 30 + 90 + 29
    assert [s.t for s in plan] == list(range(len(plan)))
    fr = freeze_shots(plan)
    assert all(s.capture_frame == 30 for s in fr)
    assert fr[0].yaw_deg == 0 and abs(fr[-1].yaw_deg - 360) < 1e-9
    yaws = [s.yaw_deg for s in fr]
    assert all(b >= a - 1e-9 for a, b in zip(yaws, yaws[1:]))
    post = [s for s in plan if s.phase == "post"]
    assert post[0].capture_frame == 31 and post[0].yaw_deg == 0.0
    assert plan_to_json(plan)[0]["phase"] == "pre"


def test_plan_sweep_and_partial_orbit():
    plan = bullet_time_plan(10, freeze_frame=100, mode="sweep", orbit_deg=30, orbit_frames=41)
    fr = freeze_shots(plan)
    assert fr[0].capture_frame == 9
    assert max(s.yaw_deg for s in fr) == pytest.approx(30, abs=0.2)
    assert min(s.yaw_deg for s in fr) == pytest.approx(-30, abs=0.2)
    assert abs(fr[-1].yaw_deg) < 1e-9
    plan2 = bullet_time_plan(10, 2, "orbit", orbit_deg=90, orbit_frames=5)
    post = [s for s in plan2 if s.phase == "post"]
    assert all(abs(s.yaw_deg - 90) < 1e-9 for s in post)


def test_plan_rejects_bad_input():
    with pytest.raises(ValueError):
        bullet_time_plan(0)
    with pytest.raises(ValueError):
        bullet_time_plan(10, mode="spin")


# ------------------------------------------------------------------- matte
def test_depth_band_matte_and_bbox():
    d = np.full((40, 40), 6.0, np.float32)
    d[10:30, 15:25] = 3.0
    m = depth_band_matte(d)  # auto band from the image centre
    assert m[20, 20] and not m[2, 2]
    assert bbox(m) == (15, 10, 25, 30)
    assert bbox(np.zeros((4, 4), bool)) is None


def test_auto_band_picks_nearest_substantial_surface_not_median():
    from bt.matte import auto_band
    d = np.full((90, 160), 9.0, np.float32)  # wide lens: far wall fills most of the centre
    d[20:80, 74:86] = 2.8  # narrow performer, ~25% of the central window
    d[45, 70] = 0.5  # a lone flying pixel must not win
    near, far = auto_band(d)
    assert near < 2.8 < far < 9.0
    m = depth_band_matte(d)
    assert m[50, 80] and not m[50, 20]
    assert auto_band(np.zeros((8, 8), np.float32)) == (0.3, 3.0)


# -------------------------------------------------------------------- mock
def test_mock_generate_small(tmp_path):
    take = generate(tmp_path / "m", frames=3, cameras=1, width=80, height=45)
    t2 = Take.load(take.root)
    assert t2.frame_count == 3 and t2.source == "mock"
    m = t2.read_mask("cam0", 1)
    assert m is not None and m.sum() > 20
    d = t2.read_depth_m("cam0", 1)
    assert np.median(d[m]) == pytest.approx(3.0, abs=0.6)
    bodies = t2.read_bodies(1)
    assert len(bodies) == 1 and len(bodies[0]["keypoints"]) == len(SKELETON_NAMES)
    assert t2.body_info["bones"]
    # skeleton head is above the pelvis and near the pivot
    kp = np.array(bodies[0]["keypoints"])
    assert kp[3, 1] > kp[0, 1]
    assert np.linalg.norm(kp[0] - np.array(t2.pivot)) < 0.6
