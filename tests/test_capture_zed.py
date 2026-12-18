"""Tests for bt.capture_zed against a fake pyzed.sl (tests/fake_pyzed) rendering the mock scene."""
import argparse
import json
import math
import os
import signal
import sys
import threading

import numpy as np
import pytest

from bt import capture_zed as cz
from bt import mock_capture as mc
from bt.bundle import Take
from bt.geometry import CV_TO_GL

FAKE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_pyzed")


def _is_pyzed(name):
    return name == "pyzed" or name.startswith("pyzed.")


@pytest.fixture
def sl():
    """Import the fake pyzed.sl with tests/fake_pyzed first on sys.path; restore afterwards."""
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.pop(k) for k in list(sys.modules) if _is_pyzed(k)}
    sys.path.insert(0, FAKE_DIR)
    try:
        import pyzed.sl as fake

        assert os.path.dirname(os.path.dirname(fake.__file__)) == FAKE_DIR
        fake.reset()
        yield fake
    finally:
        for k in [k for k in sys.modules if _is_pyzed(k)]:
            del sys.modules[k]
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path


def parse(*argv):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command")
    cz.register(sub)
    return p.parse_args(["capture"] + [str(a) for a in argv])


def write_svo(path, sl, frames=10, serial=None, first_frame=0):
    serial = serial or sl.DEVICES[0]
    with open(str(path), "w", encoding="utf-8") as f:
        json.dump({"fake_svo": 1, "serial": serial, "resolution": "HD720", "fps": 30.0,
                   "frames": frames, "first_frame": first_frame}, f)
    return path


def render(sl, frame, cam_index=0, count=1):
    """Ground truth: what the fake camera renders for ``frame``."""
    w, h = int(round(1280 * sl.SCALE)), int(round(720 * sl.SCALE))
    cam = mc.ring_cameras(count, w, h)[cam_index]
    t = (frame / 30.0) % sl.DURATION
    return mc.render_view(cam, t, sl.DURATION, None, noise=False)


# ------------------------------------------------------------ live capture
def test_single_camera_take(sl, tmp_path):
    out = tmp_path / "take01"
    assert cz.main(parse("--out", out, "--frames", 6)) == 0
    take = Take.load(out)
    assert take.frame_count == 6 and take.source == "zed2i" and take.fps == 30
    assert len(take.cameras) == 1
    cam = take.cameras[0]
    assert cam.id == "cam0" and cam.serial == sl.DEVICES[0] and cam.model == "ZED2i"
    assert (cam.width, cam.height) == (160, 90)
    assert cam.fx == pytest.approx(0.41 * 160) and cam.cx == pytest.approx(79.5)
    assert np.allclose(cam.pose, CV_TO_GL)  # single camera: world = cam0's OpenGL frame
    ts = np.array(take.timestamps_ms)
    assert len(ts) == 6 and np.all(np.diff(ts) > 30) and np.all(np.diff(ts) < 37)
    # pixels: BGRA -> RGB conversion and depth survive exactly (1 mm quantisation)
    rgb_gt, depth_gt, subj_gt = render(sl, 3)
    assert np.array_equal(take.read_rgb("cam0", 3), rgb_gt)
    d = take.read_depth_m("cam0", 3)
    ok = (depth_gt > 0) & (depth_gt <= 10.0)
    assert np.max(np.abs(d[ok] - depth_gt[ok])) <= 0.0006
    assert np.all(d[depth_gt <= 0] == 0)
    for f in range(6):  # auto matte saved with every frame and covers the performer
        m = take.read_mask("cam0", f)
        assert m is not None and m.sum() > 50
    m = take.read_mask("cam0", 3)
    assert (m & subj_gt).sum() > 0.8 * subj_gt.sum()
    assert np.linalg.norm(take.pivot_array - mc.PIVOT) < 0.4
    assert take.extra["capture"]["depth_mode"] == "NEURAL"
    assert take.extra["capture"]["dropped_frames"] == 0


def test_seconds_force_matte_pivot_options(sl, tmp_path):
    out = tmp_path / "t"
    assert cz.main(parse("--out", out, "--seconds", 0.2, "--matte", "none", "--pivot", "0.1,0.2,-2.5")) == 0
    take = Take.load(out)
    assert take.frame_count == 6  # 0.2 s at 30 fps
    assert take.read_mask("cam0", 0) is None
    assert take.pivot == [0.1, 0.2, -2.5]
    # an existing take is not overwritten without --force
    assert cz.main(parse("--out", out, "--frames", 2)) == 2
    assert cz.main(parse("--out", out, "--frames", 2, "--force", "--matte", "2.0,3.5")) == 0
    take = Take.load(out)
    assert take.frame_count == 2
    d, m = take.read_depth_m("cam0", 1), take.read_mask("cam0", 1)
    inside = (d[m] >= 2.0) & (d[m] <= 3.5)  # the matte's closing step may fill a few gaps
    assert m.sum() > 0 and inside.mean() > 0.9


def test_ctrl_c_stops_capture_and_keeps_frames(sl, tmp_path, monkeypatch):
    orig = sl.Camera.grab

    def grab(self, runtime=None):
        if self._frame == 6:  # Ctrl+C while the 8th frame is being grabbed
            signal.raise_signal(signal.SIGINT)
        return orig(self, runtime)

    monkeypatch.setattr(sl.Camera, "grab", grab)
    before = signal.getsignal(signal.SIGINT)
    assert cz.main(parse("--out", tmp_path / "t", "--frames", 0)) == 0  # 0 = until Ctrl+C
    assert signal.getsignal(signal.SIGINT) is before  # handler restored
    assert Take.load(tmp_path / "t").frame_count in (7, 8)


# ---------------------------------------------------------------------- SVO
def test_svo_playback_until_end_of_file(sl, tmp_path):
    svo = write_svo(tmp_path / "rec.svo2", sl, frames=10)
    out = tmp_path / "svo"
    assert cz.main(parse("--out", out, "--svo", svo, "--start-frame", 4, "--frames", 100)) == 0
    take = Take.load(out)
    assert take.source == "svo" and take.frame_count == 6  # frames 4..9, then END_OF_SVOFILE_REACHED
    assert np.array_equal(take.read_rgb("cam0", 0), render(sl, 4)[0])
    assert take.extra["capture"]["start_frame"] == 4
    # --frames 0 = whole file
    assert cz.main(parse("--out", tmp_path / "all", "--svo", svo, "--frames", 0)) == 0
    assert Take.load(tmp_path / "all").frame_count == 10
    # bad start frame / bad file / option conflicts give clean errors
    assert cz.main(parse("--out", tmp_path / "x", "--svo", svo, "--start-frame", 10)) == 2
    bad = tmp_path / "bad.svo2"
    bad.write_text("not an svo", encoding="utf-8")
    assert cz.main(parse("--out", tmp_path / "y", "--svo", bad)) == 2
    assert cz.main(parse("--out", tmp_path / "z", "--start-frame", 3)) == 2
    assert cz.main(parse("--out", tmp_path / "z", "--svo", svo, "--record-svo", tmp_path / "r.svo2")) == 2


def test_record_svo_then_play_it_back(sl, tmp_path):
    rec = tmp_path / "rec" / "take.svo2"
    assert cz.main(parse("--out", tmp_path / "live", "--frames", 5, "--record-svo", rec)) == 0
    assert rec.exists() and json.loads(rec.read_text())["frames"] == 5
    assert cz.main(parse("--out", tmp_path / "replay", "--svo", rec, "--frames", 0)) == 0
    live, replay = Take.load(tmp_path / "live"), Take.load(tmp_path / "replay")
    assert replay.frame_count == 5
    assert np.array_equal(live.read_rgb("cam0", 2), replay.read_rgb("cam0", 2))
    assert live.timestamps_ms == replay.timestamps_ms


# ------------------------------------------------------------------- bodies
def test_body_tracking_writes_world_skeleton(sl, tmp_path):
    out = tmp_path / "body"
    assert cz.main(parse("--out", out, "--frames", 4, "--body", "BODY_18", "--body-model", "ACCURATE")) == 0
    take = Take.load(out)
    info = take.body_info
    assert info["format"] == "BODY_18"
    assert len(info["names"]) == 18 and info["names"][0] == "nose" and info["names"][17] == "left_ear"
    assert len(info["bones"]) == 18 and [0, 1] in info["bones"]
    assert all(0 <= a < 18 and 0 <= b < 18 for a, b in info["bones"])
    for f in range(4):
        bodies = take.read_bodies(f)
        assert len(bodies) == 1 and len(bodies[0]["keypoints"]) == 18
    kp = take.read_bodies(2)[0]["keypoints"]
    gt = mc.skeleton((2 / 30.0) % sl.DURATION, sl.DURATION)
    names = mc.SKELETON_NAMES
    assert np.allclose(kp[0], gt[names.index("head")], atol=1e-3)  # nose slot <- mock head
    assert np.allclose(kp[13], gt[names.index("left_foot")], atol=1e-3)
    assert kp[14] is None and take.read_bodies(2)[0]["confidence"][14] is None  # eye not detected
    assert kp[0][1] > kp[13][1]  # head above feet: world is Y-up


def test_body_layout_other_formats(sl):
    bones, names = cz.body_layout(sl, "BODY_38")
    assert len(names) == 38 and bones[0] == (0, 1)


# -------------------------------------------------------------- multi-cam
def _rotvec(R):
    """Rotation matrix -> Rodrigues vector (robust at 180 degrees)."""
    th = math.acos(max(-1.0, min(1.0, (np.trace(R) - 1) / 2)))
    if th < 1e-9:
        return [0.0, 0.0, 0.0]
    if abs(th - math.pi) < 1e-6:
        M = (R + np.eye(3)) / 2  # = k k^T
        i = int(np.argmax(np.diag(M)))
        k = M[:, i] / math.sqrt(M[i, i])
    else:
        k = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (2 * math.sin(th))
    return (k * th).tolist()


def write_calib(path, serials, w=160, h=90):
    """ZED360-style configuration for the fake ring (file poses in COORDINATE_SYSTEM.IMAGE, metres)."""
    conf = {}
    flip = np.diag([1.0, -1.0, -1.0, 1.0])  # IMAGE <-> RIGHT_HANDED_Y_UP (world and camera axes)
    for s, cam in zip(serials, mc.ring_cameras(len(serials), w, h)):
        pose_img = flip @ (cam.pose @ CV_TO_GL) @ flip
        conf[str(s)] = {"input": {"zed": {"type": "USB_SERIAL", "configuration": str(s)}},
                        "world": {"rotation": _rotvec(pose_img[:3, :3]), "translation": pose_img[:3, 3].tolist()}}
    path.write_text(json.dumps(conf), encoding="utf-8")
    return path


def test_multi_camera_with_calibration(sl, tmp_path):
    sl.DEVICES = [111, 222, 333, 444]
    calib = write_calib(tmp_path / "zed360.json", sl.DEVICES)
    out = tmp_path / "ring"
    assert cz.main(parse("--out", out, "--serials", "111,222,333,444", "--calib", calib, "--frames", 3)) == 0
    take = Take.load(out)
    assert take.frame_count == 3 and [c.id for c in take.cameras] == ["cam0", "cam1", "cam2", "cam3"]
    ring = mc.ring_cameras(4, 160, 90)
    for c, gt, s in zip(take.cameras, ring, sl.DEVICES):
        assert c.serial == s
        assert np.allclose(c.pose, gt.pose, atol=1e-9)  # includes the 180-degree camera
    rgb_gt, _, _ = render(sl, 1, cam_index=2, count=4)
    assert np.array_equal(take.read_rgb("cam2", 1), rgb_gt)
    assert np.linalg.norm(take.pivot_array - mc.PIVOT) < 0.25  # all four sides cancel out
    cap = take.extra["capture"]
    assert cap["sync_skew_ms"]["max"] == pytest.approx(3 * sl.SKEW_MS, abs=1.01)
    assert "not hardware-synced" in cap["sync"]
    # camera order follows --serials; 'all' uses the SDK device list
    assert cz.main(parse("--out", tmp_path / "rev", "--serials", "222,111", "--calib", calib, "--frames", 1)) == 0
    assert [c.serial for c in Take.load(tmp_path / "rev").cameras] == [222, 111]
    assert cz.main(parse("--out", tmp_path / "all", "--serials", "all", "--calib", calib, "--frames", 1)) == 0
    assert len(Take.load(tmp_path / "all").cameras) == 4


def test_multi_camera_errors(sl, tmp_path, capsys):
    sl.DEVICES = [111, 222]
    assert cz.main(parse("--out", tmp_path / "a", "--serials", "111,222", "--frames", 1)) == 2
    assert "ZED360" in capsys.readouterr().err
    calib = write_calib(tmp_path / "c.json", [111])
    assert cz.main(parse("--out", tmp_path / "b", "--serials", "111,222", "--calib", calib, "--frames", 1)) == 2
    assert "not in the calibration" in capsys.readouterr().err
    assert cz.main(parse("--out", tmp_path / "c", "--serials", "999", "--frames", 1)) == 2
    assert "USB 3" in capsys.readouterr().err


# ------------------------------------------------------------ replay buffer
def test_ring_buffer_push_snapshot():
    rb = cz.RingBuffer(3)
    assert len(rb) == 0 and rb.snapshot() == []
    for i in range(1, 6):
        rb.push(i)
    assert len(rb) == 3 and rb.pushed == 5
    snap = rb.snapshot()
    assert snap == [3, 4, 5]
    assert rb.snapshot(last=2) == [4, 5] and rb.snapshot(last=0) == [] and rb.snapshot(last=9) == [3, 4, 5]
    rb.push(6)
    assert snap == [3, 4, 5] and rb.snapshot() == [4, 5, 6]  # snapshots are independent copies
    assert cz.RingBuffer.for_seconds(2.0, 30).capacity == 60
    assert cz.RingBuffer.for_seconds(0.001, 30).capacity == 1
    rb.clear()
    assert len(rb) == 0
    with pytest.raises(ValueError):
        cz.RingBuffer(0)


def test_ring_buffer_threaded_push():
    rb = cz.RingBuffer(50)
    threads = [threading.Thread(target=lambda: [rb.push(i) for i in range(1000)]) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert rb.pushed == 4000 and len(rb) == 50


def test_replay_buffer_saves_last_seconds(sl, tmp_path):
    calls = {"n": 0}

    def poll():  # a scripted console: Enter after 12 ticks and after 15, then q
        calls["n"] += 1
        return {12: "save", 15: "save", 16: "help", 18: "quit"}.get(calls["n"])

    out = tmp_path / "replays"
    args = parse("--out", out, "--replay-buffer", 0.2)  # 6 ticks at 30 fps
    assert cz.run(args, sl, poll=poll) == 0
    takes = sorted(p for p in out.iterdir() if p.is_dir())
    assert len(takes) == 2 and all(p.name.startswith("take_") for p in takes)
    first, second = Take.load(takes[0]), Take.load(takes[1])
    assert first.frame_count == 6 and second.frame_count == 6
    # the first save holds ticks 7..12 (frames 6..11), the second frames 9..14
    ts0 = sl.BASE_MS + np.arange(6, 12) * 1000.0 / 30.0
    assert np.allclose(first.timestamps_ms, np.floor(ts0 + 0.5), atol=1)
    assert np.array_equal(first.read_rgb("cam0", 0), render(sl, 6)[0])
    assert np.array_equal(second.read_rgb("cam0", 5), render(sl, 14)[0])
    assert first.extra["capture"]["replay_buffer_s"] == 0.2


def test_command_for_line_and_take_dirs(tmp_path):
    assert cz.command_for_line("\r\n") == "save"
    assert cz.command_for_line(" Q \n") == "quit"
    assert cz.command_for_line("what") == "help"
    a, b = cz.new_take_dir(tmp_path), cz.new_take_dir(tmp_path)
    assert a != b and a.is_dir() and b.is_dir() and a.name.startswith("take_")


# -------------------------------------------------------------- helpers/errors
def test_depth_to_mm_and_bgra():
    d = np.array([[np.nan, np.inf, -np.inf, -1.0], [0.0, 1.234, 70.0, 0.3]], np.float32)
    assert cz.depth_to_mm(d).tolist() == [[0, 0, 0, 0], [0, 1234, 65535, 300]]
    bgra = np.zeros((2, 2, 4), np.uint8)
    bgra[..., 0], bgra[..., 1], bgra[..., 2] = 10, 20, 30
    rgb = cz.bgra_to_rgb(bgra)
    assert rgb.shape == (2, 2, 3) and rgb[0, 0].tolist() == [30, 20, 10] and rgb.flags["C_CONTIGUOUS"]
    bgra[0, 0, 2] = 99
    assert rgb[0, 0, 0] == 30  # a copy, not a view of the SDK buffer


def test_keypoints_to_world():
    kp_gl = np.array([[0.0, 0.5, -2.0], [np.nan, np.nan, np.nan]])
    assert np.allclose(cz.keypoints_to_world(kp_gl, CV_TO_GL)[0], [0.0, 0.5, -2.0])
    pose = np.eye(4)
    pose[:3, 3] = [1, 2, 3]
    w = cz.keypoints_to_world(kp_gl, pose)  # identity rotation: CV frame = flipped GL
    assert np.allclose(w[0], [1.0, 1.5, 5.0]) and np.all(np.isnan(w[1]))


def test_option_parsing():
    assert cz.parse_matte("auto") == ("auto", None, None)
    assert cz.parse_matte("1.5, 3") == ("band", 1.5, 3.0)
    assert cz.parse_pivot("auto") is None and cz.parse_pivot("1,2,3") == [1.0, 2.0, 3.0]
    assert cz.parse_serials(None) is None and cz.parse_serials("ALL") == "all"
    assert cz.parse_serials("12, 34") == [12, 34]
    for bad in (lambda: cz.parse_matte("3,1"), lambda: cz.parse_matte("near"), lambda: cz.parse_pivot("1,2"),
                lambda: cz.parse_serials("1,1"), lambda: cz.parse_serials("abc")):
        with pytest.raises(cz.CaptureError):
            bad()


def test_bad_depth_mode_lists_names(sl, tmp_path, capsys):
    assert cz.main(parse("--out", tmp_path / "t", "--depth-mode", "BOGUS")) == 2
    err = capsys.readouterr().err
    assert "NEURAL" in err and "PERFORMANCE" in err
    assert cz.main(parse("--out", tmp_path / "t", "--depth-mode", "neural_plus", "--frames", 1)) == 0


def test_no_camera_prints_hints(sl, tmp_path, capsys):
    sl.DEVICES = []
    assert cz.main(parse("--out", tmp_path / "t", "--frames", 1)) == 2
    err = capsys.readouterr().err
    assert "CAMERA_NOT_DETECTED" in err and "USB 3" in err and "ZED Explorer" in err


def test_missing_pyzed_message(monkeypatch, tmp_path, capsys):
    for k in [k for k in sys.modules if _is_pyzed(k)]:
        monkeypatch.delitem(sys.modules, k)
    monkeypatch.setitem(sys.modules, "pyzed", None)  # makes `import pyzed.sl` fail
    assert cz.main(parse("--out", tmp_path / "t")) == 3
    err = capsys.readouterr().err
    assert "get_python_api.py" in err and "CUDA" in err
    assert not (tmp_path / "t").exists()


def test_auto_subject_band_prefers_nearest_cluster():
    d = np.full((90, 160), 9.0, np.float32)  # far wall fills most of the centre window
    d[20:80, 74:86] = 2.8  # narrow performer: ~25% of the central third
    d[0:5, :] = np.nan
    near, far = cz.auto_subject_band(d)
    assert near < 2.8 < far < 9.0
    m = cz.subject_matte(d)
    assert m[50, 80] and not m[50, 20]


def test_estimate_pivot_fallback_on_axis():
    cam = mc.ring_cameras(1, 40, 30)[0]
    depth = np.zeros((30, 40), np.float32)
    depth[14:16, 19:21] = 2.5  # too few points for the masked median -> on-axis fallback
    p = cz.estimate_pivot([cam], [depth], [depth > 0])
    assert np.allclose(p, [0.0, 0.0, -2.5])


# ------------------------------------------------------- review fixes (SDK 5.x semantics)
def test_sdk_ok_treats_5x_warnings_as_success(sl):
    E = sl.ERROR_CODE
    assert cz.sdk_ok(sl, E.SUCCESS) and cz.sdk_ok(sl, E.POTENTIAL_CALIBRATION_ISSUE)
    assert not cz.sdk_ok(sl, E.FAILURE) and not cz.sdk_ok(sl, E.END_OF_SVOFILE_REACHED)
    import enum

    class OldCodes(enum.Enum):  # pyzed without ordered ERROR_CODE: only SUCCESS is OK
        CAMERA_REBOOTING = -1
        SUCCESS = 0
        FAILURE = 1

    class OldSl(object):
        ERROR_CODE = OldCodes

    assert cz.sdk_ok(OldSl, OldCodes.SUCCESS) and not cz.sdk_ok(OldSl, OldCodes.CAMERA_REBOOTING)


def test_grab_and_open_warnings_keep_frames(sl, tmp_path, capsys):
    sl.OPEN_WARNING = sl.ERROR_CODE.CONFIGURATION_FALLBACK
    sl.GRAB_WARNING = sl.ERROR_CODE.POTENTIAL_CALIBRATION_ISSUE  # every grab warns, frames valid
    out = tmp_path / "warn"
    assert cz.main(parse("--out", out, "--frames", 4)) == 0
    assert Take.load(out).frame_count == 4
    log = capsys.readouterr().out
    assert "opened with CONFIGURATION_FALLBACK" in log
    assert log.count("POTENTIAL_CALIBRATION_ISSUE") == 1  # reported once, not per frame


def test_corrupted_frames_are_dropped_then_reported(sl, tmp_path, capsys):
    sl.GRAB_WARNING = sl.ERROR_CODE.CORRUPTED_FRAME  # a warning code, but no usable image
    assert cz.main(parse("--out", tmp_path / "bad", "--frames", 3)) == 2
    assert "CORRUPTED_FRAME" in capsys.readouterr().err
    assert not (tmp_path / "bad" / "take.json").exists()


def test_tiny_seconds_captures_one_frame_not_forever(sl, tmp_path):
    assert cz.main(parse("--out", tmp_path / "t", "--seconds", 0.001)) == 0  # round(0.03) == 0
    assert Take.load(tmp_path / "t").frame_count == 1


def test_force_removes_stale_masks_and_bodies(sl, tmp_path):
    out = tmp_path / "t"
    (out / "web").mkdir(parents=True)
    (out / "web" / "keep.txt").write_text("derived output", encoding="utf-8")
    assert cz.main(parse("--out", out, "--frames", 5, "--body", "BODY_18")) == 0
    assert Take.load(out).read_mask("cam0", 1) is not None and Take.load(out).read_bodies(1)
    assert cz.main(parse("--out", out, "--frames", 2, "--matte", "none", "--force")) == 0
    take = Take.load(out)
    assert take.frame_count == 2 and take.body_info is None
    assert take.read_mask("cam0", 1) is None  # no stale mask from the first take
    assert take.read_bodies(1) == [] and not (out / "bodies").exists()
    assert not (out / "cam0" / "000004_rgb.png").exists()
    assert (out / "web" / "keep.txt").exists()  # only frame files are removed


def test_depth_mode_without_depth_and_bad_numbers_rejected(sl, tmp_path, capsys):
    assert cz.main(parse("--out", tmp_path / "a", "--depth-mode", "NONE")) == 2
    assert "computes no depth" in capsys.readouterr().err
    assert cz.main(parse("--out", tmp_path / "b", "--depth-mode", "NEURAL_LIGHT", "--frames", 1)) == 0
    assert cz.main(parse("--out", tmp_path / "c", "--confidence", 0)) == 2
    assert cz.main(parse("--out", tmp_path / "d", "--fps", 0)) == 2


def test_lossless_svo_without_timestamps_gets_index_times(sl, tmp_path):
    svo = tmp_path / "lossless.svo"
    with open(str(svo), "w", encoding="utf-8") as f:
        json.dump({"fake_svo": 1, "serial": sl.DEVICES[0], "resolution": "HD720", "fps": 30.0,
                   "frames": 4, "first_frame": 0, "compression": "LOSSLESS"}, f)
    assert cz.main(parse("--out", tmp_path / "t", "--svo", svo, "--frames", 0)) == 0
    take = Take.load(tmp_path / "t")
    assert np.allclose(take.timestamps_ms, [0.0, 1000 / 30.0, 2000 / 30.0, 3000 / 30.0])
    assert take.frame_time_s(3) == pytest.approx(0.1)


def test_recorded_svo_keeps_compression_and_uses_h264(sl, tmp_path):
    rec = tmp_path / "r.svo2"
    assert cz.main(parse("--out", tmp_path / "live", "--frames", 2, "--record-svo", rec)) == 0
    assert json.loads(rec.read_text())["compression"] == "H264"  # explicit, not the SDK default H265


def test_calibration_requests_rh_y_up_metres(sl, tmp_path):
    sl.DEVICES = [111, 222]
    calib = cz.load_calibration(sl, write_calib(tmp_path / "c.json", sl.DEVICES))
    ring = mc.ring_cameras(2, 160, 90)
    assert np.allclose(calib[111], ring[0].pose) and np.allclose(calib[222], ring[1].pose)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(cz.CaptureError):
        cz.load_calibration(sl, bad)


def test_out_of_memory_keeps_captured_frames(sl, tmp_path, monkeypatch):
    calls = {"n": 0}
    orig = cz.depth_to_mm

    def flaky(d):
        calls["n"] += 1
        if calls["n"] == 4:
            raise MemoryError("Unable to allocate")
        return orig(d)

    monkeypatch.setattr(cz, "depth_to_mm", flaky)
    assert cz.main(parse("--out", tmp_path / "t", "--frames", 0)) == 0
    assert Take.load(tmp_path / "t").frame_count == 3


def test_out_path_is_a_file_gives_clean_error(sl, tmp_path, capsys):
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")
    assert cz.main(parse("--out", f, "--frames", 1)) == 2  # caught before opening the camera
    assert "is a file" in capsys.readouterr().err
    # an OSError deeper down (SVO folder under a file) is reported, not a traceback
    assert cz.main(parse("--out", tmp_path / "t", "--frames", 1, "--record-svo", f / "r.svo2")) == 2
    assert "file system error" in capsys.readouterr().err


def test_fake_mat_get_data_rejects_non_mem(sl):
    m = sl.Mat()
    m._store(np.zeros((2, 2), np.float32))
    with pytest.raises(TypeError):
        m.get_data(None)
    assert m.get_data().shape == (2, 2) and m.get_data(sl.MEM.CPU).shape == (2, 2)


# Real pyzed names bt.capture_zed relies on (checked against zed-python-api src/pyzed/sl.pyx);
# the fake must spell them identically so a typo in capture_zed cannot pass the tests.
REAL_ENUM_MEMBERS = {
    "ERROR_CODE": ["SUCCESS", "END_OF_SVOFILE_REACHED", "CORRUPTED_FRAME", "CAMERA_REBOOTING",
                   "CONFIGURATION_FALLBACK", "POTENTIAL_CALIBRATION_ISSUE", "CAMERA_NOT_DETECTED"],
    "DEPTH_MODE": ["NONE", "PERFORMANCE", "QUALITY", "ULTRA", "NEURAL_LIGHT", "NEURAL", "NEURAL_PLUS"],
    "RESOLUTION": ["HD2K", "HD1080", "HD720", "VGA"],
    "UNIT": ["METER"], "COORDINATE_SYSTEM": ["RIGHT_HANDED_Y_UP", "IMAGE"],
    "REFERENCE_FRAME": ["CAMERA"], "VIEW": ["LEFT"], "MEASURE": ["DEPTH"], "TIME_REFERENCE": ["IMAGE"],
    "SVO_COMPRESSION_MODE": ["H264", "H265", "LOSSLESS"], "MODEL": ["ZED2i"], "MEM": ["CPU"],
    "BODY_FORMAT": ["BODY_18", "BODY_34", "BODY_38"],
    "BODY_TRACKING_MODEL": ["HUMAN_BODY_FAST", "HUMAN_BODY_MEDIUM", "HUMAN_BODY_ACCURATE"],
    "OBJECT_TRACKING_STATE": ["OFF", "OK", "SEARCHING", "TERMINATE"],
}
REAL_ATTRS = {
    "InitParameters": ["depth_mode", "coordinate_units", "coordinate_system", "depth_minimum_distance",
                       "depth_maximum_distance", "svo_real_time_mode", "camera_resolution", "camera_fps",
                       "set_from_svo_file", "set_from_serial_number"],
    "RuntimeParameters": ["confidence_threshold", "measure3D_reference_frame"],
    "PositionalTrackingParameters": ["set_as_static"],
    "BodyTrackingParameters": ["enable_tracking", "enable_body_fitting", "detection_model", "body_format"],
    "Camera": ["open", "close", "grab", "retrieve_image", "retrieve_measure", "get_timestamp",
               "get_camera_information", "get_frame_dropped_count", "get_svo_number_of_frames",
               "set_svo_position", "enable_recording", "disable_recording", "enable_positional_tracking",
               "enable_body_tracking", "retrieve_bodies", "get_device_list", "get_sdk_version"],
}


def test_fake_mirrors_real_pyzed_names(sl):
    for enum_name, members in REAL_ENUM_MEMBERS.items():
        for m in members:
            assert hasattr(getattr(sl, enum_name), m), "%s.%s" % (enum_name, m)
    for cls, attrs in REAL_ATTRS.items():
        inst = getattr(sl, cls)() if cls != "Camera" else sl.Camera
        for a in attrs:
            assert hasattr(inst, a), "%s.%s" % (cls, a)
    for fmt in ("BODY_18", "BODY_34", "BODY_38"):
        assert hasattr(sl, fmt + "_BONES") and hasattr(getattr(sl, fmt + "_PARTS"), "LAST")
    fc = sl.FusionConfiguration(1, sl.Transform())
    assert fc.serial_number == 1 and fc.pose.m.shape == (4, 4)


def test_ctrl_c_while_writing_skips_queued_frames(sl, tmp_path, monkeypatch, capsys):
    calls = {"n": 0}
    orig = Take.write_frame

    def write_frame(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return orig(self, *a, **k)

    monkeypatch.setattr(Take, "write_frame", write_frame)
    assert cz.main(parse("--out", tmp_path / "t", "--frames", 40)) == 130
    assert calls["n"] < 40  # queued frames were cancelled instead of all being encoded
    assert "aborted by Ctrl+C" in capsys.readouterr().err
