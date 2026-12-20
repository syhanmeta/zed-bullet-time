"""Tests for bt.capture_zed against a fake pyzed.sl (tests/fake_pyzed) rendering the mock scene."""
import argparse
import json
import math
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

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


def test_analysis_mark_delayed_approval(sl,tmp_path,monkeypatch,capsys):
    monkeypatch.setenv("BT_ANALYSIS_FEED","1")
    sl.SCALE = .05
    ticks = iter(range(1,161))
    def poll():
        return {145:"mark 107 save block basketball .3 .2 .7 .9 87 91",150:"quit"}.get(next(ticks))

    args = parse("--out",tmp_path,"--replay-buffer",6,"--live-monitor")
    assert cz.run(args,sl,poll=poll)==0
    lines = capsys.readouterr().out.splitlines()
    for prefix in ("@analysis ","@live "):
        assert any(json.loads(line[len(prefix):])["seq"]>0 for line in lines if line.startswith(prefix))
    take = Take.load(next(tmp_path.glob("take_*")))
    capture = take.extra["capture"]
    assert take.frame_count==121 and capture["event_frame"]==90
    assert capture["director"]["importance"]==87
    assert 0<=capture["director"]["depth_valid_pct"]<=100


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


@pytest.mark.parametrize("disk_failure",[False,True])
def test_late_canon_after_live_quit(sl,tmp_path,monkeypatch,disk_failure):
    """Camera transport lags behind quit. No real video, network or motor I/O."""
    from bt import canon,live
    from PIL import Image
    from io import BytesIO
    buf = BytesIO()
    Image.new("RGB",(32,18),"orange").save(buf,"JPEG")
    instances = []
    class Monitor:
        def __init__(self,h):
            self.h = h
            instances.append(self)
            self.closed = False

        def submit(self,tick,*_):
            self.last = tick.sync_time

        def close(self):
            self.closed = True

    def receive(h):
        if h.motor_stop.wait(3) and not h.stop.wait(.015):
            with h.lock:
                h.frames.append((instances[0].last+.120,buf.getvalue()))

    def fail(*args):
        raise OSError("disk full")

    if disk_failure:
        monkeypatch.setattr(canon,"save_pair",fail)
    monkeypatch.setattr(canon.Hybrid,"receive",receive)
    monkeypatch.setattr(live,"LiveFeed",Monitor)
    monkeypatch.setenv("BT_HYBRID_SESSION",json.dumps(dict(
        source="rtsp://127.0.0.1/source",x=0,y=0,z=-6,yaw=180,delay=120,tolerance=20)))
    commands = iter([None,"save","quit"])
    args = parse("--out",tmp_path,"--replay-buffer",.2,"--live-monitor")
    assert cz.run(args,sl,poll=lambda:next(commands)) == int(disk_failure)
    m, = instances
    assert m.closed and m.h.stop.is_set() and m.h.motor_stop.is_set()
    assert not any(t.is_alive() for t in m.h.threads)
    root, = tmp_path.glob("take_*")
    assert Take.load(root).frame_count == 3
    if not disk_failure:
        report = json.loads((root/"canon"/"sync.json").read_text())
        assert report["frames"][-1]["file"] and report["frames"][-1]["skew_ms"] == 0
    else:
        assert not (root/"canon"/"sync.json").exists()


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
    "VIDEO_SETTINGS": ["EXPOSURE", "GAIN", "AEC_AGC", "WHITEBALANCE_TEMPERATURE", "WHITEBALANCE_AUTO"],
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
               "enable_body_tracking", "retrieve_bodies", "get_device_list", "get_sdk_version",
               "set_camera_settings"],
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


# ------------------------------------------------------------ parallel grab
def test_parallel_grab_runs_cameras_concurrently(sl, monkeypatch):
    sl.DEVICES = [111, 222, 333, 444]
    units = []
    args = parse("--out", "unused", "--serials", "111,222,333,444")
    for i, s in enumerate(sl.DEVICES):
        units.append(cz._open_unit(sl, i, s, args, sl.DEPTH_MODE.NEURAL, sl.RESOLUTION.HD720, None, True))
    runtime = sl.RuntimeParameters()

    orig_grab = sl.Camera.grab
    barrier = threading.Barrier(4, timeout=2.0)
    delay_s = 0.08

    def slow_grab(self, rt=None):
        barrier.wait()  # only succeeds if all 4 cameras are inside grab() simultaneously
        time.sleep(delay_s)
        return orig_grab(self, rt)

    monkeypatch.setattr(sl.Camera, "grab", slow_grab)
    try:
        # 1) Backward-compatible 3-arg call (executor=None) still grabs concurrently
        t0 = time.perf_counter()
        status, tick0 = cz.grab_tick(sl, units, runtime)
        dt0 = time.perf_counter() - t0
        assert status == "ok" and dt0 < delay_s * 3.0
        assert len(tick0.rgb) == 4
        assert np.allclose(np.diff(tick0.ts_ms), sl.SKEW_MS, atol=1.01)
        for ci in range(4):
            assert np.array_equal(tick0.rgb[ci], render(sl, 0, cam_index=ci, count=4)[0])

        # 2) Reusable executor passed explicitly
        with ThreadPoolExecutor(max_workers=4) as ex:
            t1 = time.perf_counter()
            status, tick1 = cz.grab_tick(sl, units, runtime, executor=ex)
            dt1 = time.perf_counter() - t1
        assert status == "ok" and dt1 < delay_s * 3.0
        for ci in range(4):
            assert np.array_equal(tick1.rgb[ci], render(sl, 1, cam_index=ci, count=4)[0])
    finally:
        for u in units:
            u.close()


def test_parallel_grab_single_direct_and_multi_metadata(sl, tmp_path, monkeypatch):
    # Single camera: direct zero-overhead grab on main thread, no parallel_grab flag
    threads_seen = []
    orig_grab = sl.Camera.grab

    def record_grab(self, rt=None):
        threads_seen.append(threading.current_thread())
        return orig_grab(self, rt)

    monkeypatch.setattr(sl.Camera, "grab", record_grab)
    out1 = tmp_path / "single"
    assert cz.main(parse("--out", out1, "--frames", 2)) == 0
    take1 = Take.load(out1)
    assert all(t is threading.main_thread() for t in threads_seen)
    assert "parallel_grab" not in take1.extra["capture"]

    # Multi-camera: parallel worker threads + parallel_grab metadata True
    threads_seen.clear()
    sl.DEVICES = [111, 222]
    calib = write_calib(tmp_path / "c.json", sl.DEVICES)
    out2 = tmp_path / "multi"
    assert cz.main(parse("--out", out2, "--serials", "111,222", "--calib", calib, "--frames", 2)) == 0
    take2 = Take.load(out2)
    assert take2.extra["capture"]["parallel_grab"] is True
    assert all(t is not threading.main_thread() for t in threads_seen)


def test_parallel_grab_eof_and_fail_handling(sl, monkeypatch):
    sl.DEVICES = [111, 222]
    args = parse("--out", "unused", "--serials", "111,222")
    units = [cz._open_unit(sl, i, s, args, sl.DEPTH_MODE.NEURAL, sl.RESOLUTION.HD720, None, True)
             for i, s in enumerate(sl.DEVICES)]
    runtime = sl.RuntimeParameters()
    orig_grab = sl.Camera.grab
    try:
        def eof_on_second(self, rt=None):
            if self._serial == 222:
                return sl.ERROR_CODE.END_OF_SVOFILE_REACHED
            return orig_grab(self, rt)

        monkeypatch.setattr(sl.Camera, "grab", eof_on_second)
        assert cz.grab_tick(sl, units, runtime) == ("eof", None)

        def fail_on_first(self, rt=None):
            if self._serial == 111:
                return sl.ERROR_CODE.CORRUPTED_FRAME
            return orig_grab(self, rt)

        monkeypatch.setattr(sl.Camera, "grab", fail_on_first)
        status, err = cz.grab_tick(sl, units, runtime)
        assert status == "fail" and err == sl.ERROR_CODE.CORRUPTED_FRAME
    finally:
        for u in units:
            u.close()


# ------------------------------------------------------------ stream-save
def test_stream_save_matches_buffered_single_and_multi(sl, tmp_path):
    # Single camera + body tracking
    out_buf = tmp_path / "buf1"
    out_str = tmp_path / "str1"
    assert cz.main(parse("--out", out_buf, "--frames", 6, "--body", "BODY_18")) == 0
    assert cz.main(parse("--out", out_str, "--frames", 6, "--body", "BODY_18", "--stream-save")) == 0
    tb, ts = Take.load(out_buf), Take.load(out_str)
    assert ts.frame_count == tb.frame_count == 6
    assert ts.timestamps_ms == tb.timestamps_ms
    assert np.allclose(ts.pivot, tb.pivot)
    assert ts.body_info == tb.body_info
    assert ts.extra["capture"]["stream_save"] is True
    assert ts.extra["capture"]["dropped_frames"] == 0
    for f in range(6):
        assert np.array_equal(ts.read_rgb("cam0", f), tb.read_rgb("cam0", f))
        assert np.array_equal(ts.read_depth_m("cam0", f), tb.read_depth_m("cam0", f))
        assert np.array_equal(ts.read_mask("cam0", f), tb.read_mask("cam0", f))
        assert ts.read_bodies(f) == tb.read_bodies(f)

    # Multi-camera ring
    sl.DEVICES = [111, 222, 333]
    calib = write_calib(tmp_path / "c3.json", sl.DEVICES)
    out_mb = tmp_path / "buf3"
    out_ms = tmp_path / "str3"
    assert cz.main(parse("--out", out_mb, "--serials", "111,222,333", "--calib", calib, "--frames", 5)) == 0
    assert cz.main(parse("--out", out_ms, "--serials", "111,222,333", "--calib", calib, "--frames", 5,
                         "--stream-save")) == 0
    mb, ms = Take.load(out_mb), Take.load(out_ms)
    assert ms.frame_count == mb.frame_count == 5
    assert ms.timestamps_ms == mb.timestamps_ms
    assert np.allclose(ms.pivot, mb.pivot)
    assert ms.extra["capture"]["sync_skew_ms"] == mb.extra["capture"]["sync_skew_ms"]
    assert ms.extra["capture"]["parallel_grab"] is True
    assert ms.extra["capture"]["stream_save"] is True
    for cam in mb.cameras:
        for f in range(5):
            assert np.array_equal(ms.read_rgb(cam.id, f), mb.read_rgb(cam.id, f))
            assert np.array_equal(ms.read_depth_m(cam.id, f), mb.read_depth_m(cam.id, f))
            assert np.array_equal(ms.read_mask(cam.id, f), mb.read_mask(cam.id, f))


def test_stream_save_backpressure_force_and_conflicts(sl, tmp_path, capsys, monkeypatch):
    # Conflict with --replay-buffer
    assert cz.main(parse("--out", tmp_path / "bad", "--stream-save", "--replay-buffer", 0.2)) == 2
    assert "replay-buffer" in capsys.readouterr().err

    # --force clears stale masks & bodies while keeping derived folders
    out = tmp_path / "forced"
    (out / "web").mkdir(parents=True)
    (out / "web" / "keep.txt").write_text("derived", encoding="utf-8")
    assert cz.main(parse("--out", out, "--frames", 4, "--body", "BODY_18")) == 0
    assert cz.main(parse("--out", out, "--frames", 2, "--matte", "none", "--stream-save")) == 2
    assert cz.main(parse("--out", out, "--frames", 2, "--matte", "none", "--stream-save", "--force")) == 0
    take = Take.load(out)
    assert take.frame_count == 2 and take.body_info is None
    assert take.read_mask("cam0", 1) is None
    assert take.read_bodies(1) == [] and not (out / "bodies").exists()
    assert not (out / "cam0" / "000003_rgb.png").exists()
    assert (out / "web" / "keep.txt").exists()

    # Backpressure: queue_size=2 + workers=1 blocks submit() once 1 is in-flight + 2 are queued
    cams = mc.ring_cameras(1, 32, 24)
    rgb = np.zeros((24, 32, 3), np.uint8)
    dmm = np.full((24, 32), 2500, np.uint16)
    gate = threading.Event()
    first_started = threading.Event()
    orig_write = Take.write_frame

    def gated_write(self, cam_id, index, *a, **k):
        if index == 0:
            first_started.set()
            gate.wait(timeout=5.0)
        return orig_write(self, cam_id, index, *a, **k)

    monkeypatch.setattr(Take, "write_frame", gated_write)
    bp_out = tmp_path / "bp"
    writer = cz._StreamTakeWriter(bp_out, cams, workers=1, queue_size=2, matte=("none", None, None),
                                  pivot=[0.0, 0.0, -2.5])
    try:
        writer.submit(cz.Tick([rgb], [dmm], [1000.0]))
        assert first_started.wait(timeout=2.0)  # worker took tick 0; queue is now empty
        writer.submit(cz.Tick([rgb], [dmm], [1033.0]))  # fills slot 1
        writer.submit(cz.Tick([rgb], [dmm], [1066.0]))  # fills slot 2 (queue full)

        submitted3 = threading.Event()
        err_box = []

        def push_fourth():
            try:
                writer.submit(cz.Tick([rgb], [dmm], [1100.0]))
                submitted3.set()
            except BaseException as exc:
                err_box.append(exc)

        t = threading.Thread(target=push_fourth)
        t.start()
        assert not submitted3.wait(timeout=0.12)  # blocked by backpressure!
        gate.set()
        assert submitted3.wait(timeout=3.0)
        t.join(timeout=2.0)
        assert not err_box
        final = writer.close()
        assert final.frame_count == 4 and Take.load(bp_out).frame_count == 4
    finally:
        gate.set()
        writer.abort()


def test_stream_save_ctrl_c_graceful_flush(sl, tmp_path, monkeypatch):
    orig = sl.Camera.grab

    def grab(self, runtime=None):
        if self._frame == 6:
            signal.raise_signal(signal.SIGINT)
        return orig(self, runtime)

    monkeypatch.setattr(sl.Camera, "grab", grab)
    before = signal.getsignal(signal.SIGINT)
    out = tmp_path / "stream_sigint"
    assert cz.main(parse("--out", out, "--frames", 0, "--stream-save")) == 0
    assert signal.getsignal(signal.SIGINT) is before
    take = Take.load(out)
    assert take.frame_count in (7, 8)
    assert len(take.timestamps_ms) == take.frame_count
    assert np.linalg.norm(take.pivot_array - mc.PIVOT) < 0.4
    for f in range(take.frame_count):
        assert take.read_rgb("cam0", f).shape == (90, 160, 3)


def test_stream_save_worker_errors_and_zero_frames(sl, tmp_path, monkeypatch, capsys):
    # OSError in worker -> exit code 2, clean file system error
    orig_write = Take.write_frame

    def disk_full(self, *a, **k):
        raise OSError("No space left on device")

    monkeypatch.setattr(Take, "write_frame", disk_full)
    assert cz.main(parse("--out", tmp_path / "err_os", "--frames", 5, "--stream-save")) == 2
    assert "file system error" in capsys.readouterr().err

    # Generic worker exception -> wrapped in CaptureError -> exit code 2
    def boom(self, *a, **k):
        raise RuntimeError("encoder crash")

    monkeypatch.setattr(Take, "write_frame", boom)
    assert cz.main(parse("--out", tmp_path / "err_rt", "--frames", 5, "--stream-save")) == 2
    assert "streaming write failed" in capsys.readouterr().err

    # KeyboardInterrupt in worker -> exit code 130, skips remaining queued frames
    calls = {"n": 0}

    def kb_interrupt(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return orig_write(self, *a, **k)

    monkeypatch.setattr(Take, "write_frame", kb_interrupt)
    assert cz.main(parse("--out", tmp_path / "err_kb", "--frames", 30, "--stream-save")) == 130
    assert calls["n"] < 30
    assert "aborted by Ctrl+C" in capsys.readouterr().err

    # Zero frames captured (corrupted frames) -> no take.json created
    monkeypatch.setattr(Take, "write_frame", orig_write)
    sl.GRAB_WARNING = sl.ERROR_CODE.CORRUPTED_FRAME
    assert cz.main(parse("--out", tmp_path / "zero", "--frames", 3, "--stream-save")) == 2
    assert not (tmp_path / "zero" / "take.json").exists()


def test_stream_save_lossless_svo_zero_timestamps(sl, tmp_path):
    svo = tmp_path / "lossless.svo"
    with open(str(svo), "w", encoding="utf-8") as f:
        json.dump({"fake_svo": 1, "serial": sl.DEVICES[0], "resolution": "HD720", "fps": 30.0,
                   "frames": 4, "first_frame": 0, "compression": "LOSSLESS"}, f)
    out = tmp_path / "stream_ll"
    assert cz.main(parse("--out", out, "--svo", svo, "--frames", 0, "--stream-save")) == 0
    take = Take.load(out)
    assert take.frame_count == 4
    assert np.allclose(take.timestamps_ms, [0.0, 1000 / 30.0, 2000 / 30.0, 3000 / 30.0])


# ------------------------------------------------------------ auto-fixed matte
def test_parse_matte_auto_fixed():
    assert cz.parse_matte("auto-fixed") == ("auto-fixed", None, None)
    assert cz.parse_matte(" AUTO-FIXED ") == ("auto-fixed", None, None)


def _synth_depth_mm(z_m, h=30, w=40):
    d = np.zeros((h, w), np.uint16)
    if z_m > 0:
        d[5:25, 10:30] = int(round(z_m * 1000.0))
    return d


def test_matte_auto_fixed_buffered_uses_middle_tick_once_per_camera(tmp_path, monkeypatch):
    cams = mc.ring_cameras(2, 40, 30)
    rgb = np.full((30, 40, 3), 120, np.uint8)
    # Depth shifts widely per frame; middle tick (index 2) is cam0=3.0m, cam1=2.2m
    c0_depths = [1.4, 2.0, 3.0, 4.6, 5.2]
    c1_depths = [5.0, 4.0, 2.2, 1.2, 1.0]
    ticks = [
        cz.Tick([rgb, rgb], [_synth_depth_mm(z0), _synth_depth_mm(z1)], [1000.0 + i * 33.3, 1003.0 + i * 33.3])
        for i, (z0, z1) in enumerate(zip(c0_depths, c1_depths))
    ]
    band_calls = []
    orig_band = cz.auto_subject_band

    def spy_band(d, *a, **k):
        res = orig_band(d, *a, **k)
        band_calls.append(res)
        return res

    monkeypatch.setattr(cz, "auto_subject_band", spy_band)
    out = tmp_path / "fixed_buf"
    cz.write_take(out, ticks, cams, matte=("auto-fixed", None, None))
    assert len(band_calls) == 2  # computed ONCE per camera
    assert band_calls[0] == pytest.approx((2.4, 3.6), abs=0.02)
    assert band_calls[1] == pytest.approx((1.6, 2.8), abs=0.02)

    take = Take.load(out)
    # cam0: only middle frame (3.0m) falls inside fixed 2.4..3.6m; frame 0 (1.4m) & frame 3 (4.6m) are excluded
    assert take.read_mask("cam0", 2).sum() > 100
    assert take.read_mask("cam0", 0).sum() == 0
    assert take.read_mask("cam0", 3).sum() == 0
    # cam1: only middle frame (2.2m) falls inside fixed 1.6..2.8m; frame 0 (5.0m) & frame 3 (1.2m) are excluded
    assert take.read_mask("cam1", 2).sum() > 100
    assert take.read_mask("cam1", 0).sum() == 0
    assert take.read_mask("cam1", 3).sum() == 0


def test_matte_auto_fixed_stream_computes_once_on_first_valid_depth(tmp_path, monkeypatch):
    cams = mc.ring_cameras(2, 40, 30)
    rgb = np.full((30, 40, 3), 120, np.uint8)
    # Tick 0: cam0 has NO valid depth (0), cam1 has 2.4m -> cam1 locks on tick 0, cam0 locks on tick 1 (3.2m)
    c0_depths = [0.0, 3.2, 5.0, 3.2]
    c1_depths = [2.4, 4.8, 2.4, 4.8]
    ticks = [
        cz.Tick([rgb, rgb], [_synth_depth_mm(z0), _synth_depth_mm(z1)], [1000.0 + i * 33.3, 1003.0 + i * 33.3])
        for i, (z0, z1) in enumerate(zip(c0_depths, c1_depths))
    ]
    band_calls = []
    orig_band = cz.auto_subject_band

    def spy_band(d, *a, **k):
        res = orig_band(d, *a, **k)
        band_calls.append(res)
        return res

    monkeypatch.setattr(cz, "auto_subject_band", spy_band)
    out = tmp_path / "fixed_str"
    writer = cz._StreamTakeWriter(out, cams, matte=("auto-fixed", None, None), workers=2, planned_frames=4)
    for t in ticks:
        writer.submit(t)
    writer.close()

    assert len(band_calls) == 2  # ONCE per camera total (skipping all-zero tick 0 for cam0)
    assert writer.fixed_bands[0] == pytest.approx((2.6, 3.8), abs=0.02)
    assert writer.fixed_bands[1] == pytest.approx((1.8, 3.0), abs=0.02)

    take = Take.load(out)
    assert take.read_mask("cam0", 0).sum() == 0  # all-zero depth
    assert take.read_mask("cam0", 1).sum() > 100  # 3.2m in fixed band
    assert take.read_mask("cam0", 2).sum() == 0  # 5.0m outside fixed band
    assert take.read_mask("cam0", 3).sum() > 100  # 3.2m in fixed band
    assert take.read_mask("cam1", 0).sum() > 100  # 2.4m in fixed band
    assert take.read_mask("cam1", 1).sum() == 0  # 4.8m outside fixed band
    assert take.read_mask("cam1", 2).sum() > 100  # 2.4m in fixed band
    assert take.read_mask("cam1", 3).sum() == 0  # 4.8m outside fixed band


def test_matte_auto_fixed_cli_buffered_and_stream(sl, tmp_path):
    out_b = tmp_path / "af_buf"
    out_s = tmp_path / "af_str"
    assert cz.main(parse("--out", out_b, "--frames", 4, "--matte", "auto-fixed")) == 0
    assert cz.main(parse("--out", out_s, "--frames", 4, "--matte", "auto-fixed", "--stream-save")) == 0
    for out in (out_b, out_s):
        take = Take.load(out)
        assert take.extra["capture"]["matte"] == "auto-fixed"
        for f in range(4):
            assert take.read_mask("cam0", f).sum() > 50


# ------------------------------------------------------------ multi-SVO
def test_parse_svos():
    assert cz.parse_svos(None) is None
    assert cz.parse_svos("   ") is None
    assert cz.parse_svos("a.svo2") == ["a.svo2"]
    assert cz.parse_svos("dir name/a.svo2, dir name/b.svo2 ") == ["dir name/a.svo2", "dir name/b.svo2"]
    with pytest.raises(cz.CaptureError):
        cz.parse_svos(" , ")


def test_multi_svo_validation_errors(sl, tmp_path, capsys):
    sl.DEVICES = [111, 222]
    s0 = write_svo(tmp_path / "c0.svo2", sl, frames=6, serial=111)
    s1 = write_svo(tmp_path / "c1.svo2", sl, frames=6, serial=222)
    calib = write_calib(tmp_path / "c.json", sl.DEVICES)

    # Multi-SVO requires --calib
    assert cz.main(parse("--out", tmp_path / "no_cal", "--svo", "%s,%s" % (s0, s1))) == 2
    assert "ZED360" in capsys.readouterr().err

    # Missing path in list gives clean error
    missing = tmp_path / "missing.svo2"
    assert cz.main(parse("--out", tmp_path / "miss", "--svo", "%s,%s" % (s0, missing), "--calib", calib)) == 2
    assert "SVO file not found" in capsys.readouterr().err

    # Conflicts with --serials and --record-svo
    assert cz.main(parse("--out", tmp_path / "conf1", "--svo", "%s,%s" % (s0, s1), "--calib", calib,
                         "--serials", "111,222")) == 2
    assert cz.main(parse("--out", tmp_path / "conf2", "--svo", "%s,%s" % (s0, s1), "--calib", calib,
                         "--record-svo", tmp_path / "r.svo2")) == 2


def test_multi_svo_timestamp_alignment_out_of_phase(sl, tmp_path):
    sl.DEVICES = [111, 222, 333]
    calib = write_calib(tmp_path / "zed360.json", sl.DEVICES)
    # Recordings started out of phase: cam0 at rec 0, cam1 at rec 3, cam2 at rec 1
    s0 = write_svo(tmp_path / "c0.svo2", sl, frames=10, serial=111, first_frame=0)
    s1 = write_svo(tmp_path / "c1.svo2", sl, frames=10, serial=222, first_frame=3)
    s2 = write_svo(tmp_path / "c2.svo2", sl, frames=10, serial=333, first_frame=1)

    out = tmp_path / "msvo"
    assert cz.main(parse("--out", out, "--svo", "%s,%s,%s" % (s0, s1, s2), "--calib", calib, "--frames", 0)) == 0
    take = Take.load(out)
    assert take.source == "svo"
    assert [c.serial for c in take.cameras] == [111, 222, 333]
    # cam0 skipped 3 frames (0,1,2) so remaining frames are rec 3..9 = 7 aligned frames
    assert take.frame_count == 7
    ring = mc.ring_cameras(3, 160, 90)
    for ci, (cam, gt) in enumerate(zip(take.cameras, ring)):
        assert np.allclose(cam.pose, gt.pose, atol=1e-9)
        assert np.array_equal(take.read_rgb(cam.id, 0), render(sl, 3, cam_index=ci, count=3)[0])
        assert np.array_equal(take.read_rgb(cam.id, 6), render(sl, 9, cam_index=ci, count=3)[0])
    cap = take.extra["capture"]
    assert cap["parallel_grab"] is True
    assert cap["svo"] == [str(s0), str(s1), str(s2)]
    assert cap["sync_skew_ms"]["max"] <= 0.5 * (1000.0 / 30.0)
    assert cap["sync_skew_ms"]["max"] == pytest.approx(2 * sl.SKEW_MS, abs=1.01)


def test_multi_svo_threshold_boundary_eof_and_lossless(sl, tmp_path, monkeypatch):
    sl.DEVICES = [111, 222]
    calib = write_calib(tmp_path / "c2.json", sl.DEVICES)

    def write_custom_svo(path, serial, frames, first_frame=0, ts_offset_ms=0.0, compression="H264"):
        with open(str(path), "w", encoding="utf-8") as f:
            json.dump({"fake_svo": 1, "serial": serial, "resolution": "HD720", "fps": 30.0,
                       "frames": frames, "first_frame": first_frame,
                       "ts_offset_ms": ts_offset_ms, "compression": compression}, f)
        return path

    monkeypatch.setattr(sl, "SKEW_MS", 0.0)
    # 1) Lag <= 0.5 * (1000/30) = 16.67 ms -> no advancement, all 5 frames kept
    a0 = write_custom_svo(tmp_path / "a0.svo2", 111, frames=5, ts_offset_ms=0.0)
    a1 = write_custom_svo(tmp_path / "a1.svo2", 222, frames=5, ts_offset_ms=14.0)
    assert cz.main(parse("--out", tmp_path / "within", "--svo", "%s,%s" % (a0, a1), "--calib", calib,
                         "--frames", 0)) == 0
    t_within = Take.load(tmp_path / "within")
    assert t_within.frame_count == 5
    assert t_within.extra["capture"]["sync_skew_ms"]["max"] == pytest.approx(14.0, abs=1.01)

    # 2) Lag > 16.67 ms (22 ms) -> cam0 advances by 1 frame (33.33 ms vs 22 ms -> skew ~11.3 ms), 4 frames kept
    b0 = write_custom_svo(tmp_path / "b0.svo2", 111, frames=5, ts_offset_ms=0.0)
    b1 = write_custom_svo(tmp_path / "b1.svo2", 222, frames=5, ts_offset_ms=22.0)
    assert cz.main(parse("--out", tmp_path / "over", "--svo", "%s,%s" % (b0, b1), "--calib", calib,
                         "--frames", 0)) == 0
    t_over = Take.load(tmp_path / "over")
    assert t_over.frame_count == 4
    assert t_over.extra["capture"]["sync_skew_ms"]["max"] == pytest.approx(1000.0 / 30.0 - 22.0, abs=1.01)

    # 3) Non-overlapping SVOs hit EOF during alignment -> clean error, no take written
    n0 = write_custom_svo(tmp_path / "n0.svo2", 111, frames=3, first_frame=0)
    n1 = write_custom_svo(tmp_path / "n1.svo2", 222, frames=3, first_frame=10)
    assert cz.main(parse("--out", tmp_path / "no_overlap", "--svo", "%s,%s" % (n0, n1), "--calib", calib,
                         "--frames", 0)) == 2
    assert not (tmp_path / "no_overlap" / "take.json").exists()

    # 4) Lossless SVOs (timestamps == 0) skip alignment cleanly and fall back to index timestamps
    l0 = write_custom_svo(tmp_path / "l0.svo2", 111, frames=4, compression="LOSSLESS")
    l1 = write_custom_svo(tmp_path / "l1.svo2", 222, frames=4, compression="LOSSLESS")
    assert cz.main(parse("--out", tmp_path / "lossless", "--svo", "%s,%s" % (l0, l1), "--calib", calib,
                         "--frames", 0)) == 0
    t_ll = Take.load(tmp_path / "lossless")
    assert t_ll.frame_count == 4
    assert np.allclose(t_ll.timestamps_ms, [0.0, 1000 / 30.0, 2000 / 30.0, 3000 / 30.0])


def test_multi_svo_stream_save_auto_fixed_and_body_combined(sl, tmp_path):
    sl.DEVICES = [111, 222, 333]
    calib = write_calib(tmp_path / "zed360.json", sl.DEVICES)
    s0 = write_svo(tmp_path / "s0.svo2", sl, frames=8, serial=111, first_frame=0)
    s1 = write_svo(tmp_path / "s1.svo2", sl, frames=8, serial=222, first_frame=2)
    s2 = write_svo(tmp_path / "s2.svo2", sl, frames=8, serial=333, first_frame=1)

    out = tmp_path / "all_four"
    assert cz.main(parse(
        "--out", out,
        "--svo", "%s,%s,%s" % (s0, s1, s2),
        "--calib", calib,
        "--frames", 0,
        "--stream-save",
        "--matte", "auto-fixed",
        "--body", "BODY_18",
    )) == 0
    take = Take.load(out)
    assert take.source == "svo" and take.frame_count == 6  # rec frames 2..7
    assert take.extra["capture"]["parallel_grab"] is True
    assert take.extra["capture"]["stream_save"] is True
    assert take.extra["capture"]["matte"] == "auto-fixed"
    assert take.extra["capture"]["sync_skew_ms"]["max"] <= 0.5 * (1000.0 / 30.0)
    assert np.linalg.norm(take.pivot_array - mc.PIVOT) < 0.3
    for ci in range(3):
        assert np.array_equal(take.read_rgb("cam%d" % ci, 0), render(sl, 2, cam_index=ci, count=3)[0])
        assert take.read_mask("cam%d" % ci, 0).sum() > 50
    # Body keypoints on frame 0 match aligned recording frame 2
    kp0 = take.read_bodies(0)[0]["keypoints"]
    gt2 = mc.skeleton((2 / 30.0) % sl.DURATION, sl.DURATION)
    assert np.allclose(kp0[0], gt2[mc.SKELETON_NAMES.index("head")], atol=1e-3)

    # Fixed frame count (--frames 1 and --frames 3) with multi-SVO respects exact count
    out1 = tmp_path / "msvo_one"
    assert cz.main(parse("--out", out1, "--svo", "%s,%s,%s" % (s0, s1, s2), "--calib", calib, "--frames", 1)) == 0
    t1 = Take.load(out1)
    assert t1.frame_count == 1
    assert np.array_equal(t1.read_rgb("cam0", 0), render(sl, 2, cam_index=0, count=3)[0])

    # Multi-camera replay buffer uses parallel grab and records parallel_grab metadata
    calls = {"n": 0}

    def poll():
        calls["n"] += 1
        return {4: "save", 5: "quit"}.get(calls["n"])

    rep_out = tmp_path / "msvo_replay"
    args = parse("--out", rep_out, "--svo", "%s,%s,%s" % (s0, s1, s2), "--calib", calib, "--replay-buffer", 0.1)
    assert cz.run(args, sl, poll=poll) == 0
    saved = sorted(p for p in rep_out.iterdir() if p.is_dir())
    assert len(saved) == 1
    rt = Take.load(saved[0])
    assert rt.frame_count == 3 and rt.extra["capture"]["parallel_grab"] is True
    assert rt.extra["capture"]["sync_skew_ms"]["max"] <= 0.5 * (1000.0 / 30.0)
    # 4 ticks pushed (rec frames 2,3,4,5) into capacity-3 ring -> saved rec frames 3,4,5
    assert np.array_equal(rt.read_rgb("cam0", 0), render(sl, 3, cam_index=0, count=3)[0])


def test_usb2_fallback_hint_and_retry(sl, tmp_path, monkeypatch, capsys):
    orig_open = sl.Camera.open
    opened = []

    def fail_hd720(self, init):
        opened.append((init.camera_resolution, init.camera_fps))
        if init.camera_resolution != sl.RESOLUTION.VGA:
            return sl.ERROR_CODE.CAMERA_FAILED_TO_SETUP
        return orig_open(self, init)

    monkeypatch.setattr(sl.Camera, "open", fail_hd720)
    # Without --usb2-fallback: fails with explicit USB 2.0 hint
    assert cz.main(parse("--out", tmp_path / "fail", "--resolution", "HD720", "--fps", 30, "--frames", 3)) == 2
    err = capsys.readouterr().err
    assert "USB 2.0" in err and "--usb2-fallback" in err

    # With --usb2-fallback: retries VGA @ 15fps and succeeds
    opened.clear()
    out = tmp_path / "fb"
    assert cz.main(parse("--out", out, "--resolution", "HD720", "--fps", 30, "--frames", 3, "--usb2-fallback")) == 0
    assert opened == [(sl.RESOLUTION.HD720, 30), (sl.RESOLUTION.VGA, 15)]
    take = Take.load(out)
    assert take.frame_count == 3
    assert take.extra["capture"]["resolution"] == "VGA"
    assert take.extra["capture"]["usb2_fallback"] is True


def test_4cam_exposure_lock_world_matte_skew_and_body_fusion(sl, tmp_path, monkeypatch, capsys):
    sl.DEVICES = [401, 402, 403, 404]
    calib = write_calib(tmp_path / "ring4.json", sl.DEVICES)

    # 1) parse_matte world cylinder syntax & validation
    assert cz.parse_matte("world:1.5") == ("world", 1.5, None)
    assert cz.parse_matte("world:1.8,0.0,2.2") == ("world", 1.8, (0.0, 2.2))
    with pytest.raises(cz.CaptureError):
        cz.parse_matte("world:0")
    with pytest.raises(cz.CaptureError):
        cz.parse_matte("world:1.5,2.0,1.0")

    # 2) Track set_camera_settings calls across all 4 cameras
    settings_log = []
    orig_set = sl.Camera.set_camera_settings

    def spy_set(self, setting, value=-1):
        settings_log.append((self._serial, setting.name, value))
        return orig_set(self, setting, value)

    monkeypatch.setattr(sl.Camera, "set_camera_settings", spy_set)

    # 3) Full 4-cam capture with exposure/gain/WB lock + world cylinder matte + body fusion + max-skew-ms + workers
    out = tmp_path / "ring4_hardened"
    rc = cz.main(parse(
        "--out", out, "--serials", "all", "--calib", calib, "--frames", 3,
        "--exposure", 45, "--gain", 20, "--whitebalance", 5200,
        "--matte", "world:1.5,-0.9,1.5",
        "--body", "BODY_18", "--body-cameras", "all",
        "--workers", 4, "--max-skew-ms", 5.0,
    ))
    assert rc == 0
    take = Take.load(out)
    assert take.frame_count == 3 and len(take.cameras) == 4
    cap = take.extra["capture"]
    assert cap["camera_settings"] == {"exposure": 45, "gain": 20, "whitebalance": 5200}
    assert cap["body_fusion"] is True
    # SKEW_MS=3.0 across 4 cameras -> 9.0 ms > max_skew_ms=5.0 -> recorded on every frame
    assert cap["skew_exceeded"] == 3 and cap["skew_dropped"] == 0
    # Every camera got AEC_AGC=0, EXPOSURE=45, GAIN=20, WHITEBALANCE_AUTO=0, WHITEBALANCE_TEMPERATURE=5200
    for s in sl.DEVICES:
        got = {(k, v) for ser, k, v in settings_log if ser == s}
        assert ("AEC_AGC", 0) in got and ("EXPOSURE", 45) in got and ("GAIN", 20) in got
        assert ("WHITEBALANCE_AUTO", 0) in got and ("WHITEBALANCE_TEMPERATURE", 5200) in got
    # World cylinder matte isolates performer cleanly in every camera (excludes distant room walls & floor!)
    for ci in range(4):
        m = take.read_mask("cam%d" % ci, 0)
        assert m is not None and 0.02 < m.mean() < 0.65
    # Fused bodies produce accurate 3D world skeleton across all 4 cameras
    b0 = take.read_bodies(0)
    assert len(b0) == 1
    gt0 = mc.skeleton(0.0, sl.DURATION)
    assert np.allclose(b0[0]["keypoints"][0], gt0[mc.SKELETON_NAMES.index("head")], atol=1e-2)

    # 4) Stream-save mode also supports world cylinder matte
    out_st = tmp_path / "ring4_stream_world"
    assert cz.main(parse(
        "--out", out_st, "--serials", "all", "--calib", calib, "--frames", 3,
        "--stream-save", "--matte", "world:1.5,-0.9,1.5", "--workers", 2,
    )) == 0
    ts = Take.load(out_st)
    assert ts.frame_count == 3 and ts.read_mask("cam2", 1).mean() > 0.02

    # 5) Invalid exposure / WB fail cleanly before touching SDK
    assert cz.main(parse("--out", tmp_path / "bad_exp", "--exposure", 150)) == 2
    assert cz.main(parse("--out", tmp_path / "bad_wb", "--whitebalance", 1000)) == 2


def test_fuse_bodies_occlusion_outlier_and_multiperson():
    # Person 0 seen by 3 cameras (3 joints): cam0 has joint 2 occluded (NaN), cam2 has an outlier on joint 0
    cam0 = [{"id": 0, "keypoints": [[0.0, 1.0, 0.0], [0.0, 1.4, 0.0], [np.nan, np.nan, np.nan]],
             "confidence": [90.0, 90.0, 0.0]}]
    cam1 = [{"id": 7, "keypoints": [[0.02, 1.0, 0.0], [0.01, 1.4, 0.0], [0.5, 1.2, 0.1]],
             "confidence": [85.0, 85.0, 80.0]}]
    cam2 = [{"id": 3, "keypoints": [[5.0, 1.0, 0.0], [0.02, 1.4, 0.0], [0.52, 1.2, 0.1]],
             "confidence": [60.0, 80.0, 90.0]}]
    # Person 1 standing 3 m away, seen only by cam1 and cam2
    cam1.append({"id": 9, "keypoints": [[3.0, 1.0, 0.0], [3.0, 1.4, 0.0], [3.1, 1.5, 0.0]],
                 "confidence": [70.0, 70.0, 75.0]})
    cam2.append({"id": 4, "keypoints": [[3.02, 1.0, 0.0], [3.01, 1.4, 0.0], [3.12, 1.5, 0.0]],
                 "confidence": [80.0, 80.0, 85.0]})

    fused = cz.fuse_bodies([cam0, cam1, cam2])
    assert len(fused) == 2
    p0 = next(b for b in fused if b["keypoints"][1][0] < 1.0)
    p1 = next(b for b in fused if b["keypoints"][1][0] > 2.0)
    # Outlier at x=5.0 rejected on joint 0; occluded joint 2 filled from cam1+cam2
    assert abs(p0["keypoints"][0][0] - 0.01) < 0.02
    assert abs(p0["keypoints"][2][0] - 0.51) < 0.02
    assert p0["cameras"] == 3 and p1["cameras"] == 2


def test_4cam_mixed_usb2_fallback_guard(sl, tmp_path, monkeypatch, capsys):
    sl.DEVICES = [501, 502]
    calib = write_calib(tmp_path / "r2.json", sl.DEVICES)
    orig_open = sl.Camera.open

    def cam2_usb2_only(self, init):
        if init._serial == 502 and init.camera_resolution != sl.RESOLUTION.VGA:
            return sl.ERROR_CODE.CAMERA_FAILED_TO_SETUP
        return orig_open(self, init)

    monkeypatch.setattr(sl.Camera, "open", cam2_usb2_only)
    out = tmp_path / "mixed"
    assert cz.main(parse(
        "--out", out, "--serials", "all", "--calib", calib,
        "--resolution", "HD720", "--fps", 30, "--usb2-fallback", "--frames", 2,
    )) == 0
    txt = capsys.readouterr().out
    assert "mismatch" in txt.lower() and "USB 2.0" in txt
    take = Take.load(out)
    assert take.fps == 15.0  # capped to slowest unit instead of blind cam0 30 fps
    assert take.extra["capture"]["mixed_stream_config"] is True
    assert take.extra["capture"]["camera_fps"] == [30.0, 15.0]
    assert take.extra["capture"]["resolution"] == "MIXED"


def test_fuse_bodies_none_keypoints_and_cross_frame_id_stability():
    # None keypoints (canonical JSON format) must not crash (H5)
    c0_f0 = [{"id": 10, "keypoints": [[0.0, 1.0, 0.0], None], "confidence": [90.0, None]},
             {"id": 20, "keypoints": [[3.0, 1.0, 0.0], [3.0, 1.5, 0.0]], "confidence": [85.0, 80.0]}]
    c1_f0 = [{"id": 1, "keypoints": [[0.02, 1.0, 0.0], [0.0, 1.5, 0.0]], "confidence": [80.0, 85.0]},
             {"id": 2, "keypoints": [[3.02, 1.0, 0.0], [3.0, 1.5, 0.0]], "confidence": [90.0, 85.0]}]
    tracks = {}
    f0 = cz.fuse_bodies([c0_f0, c1_f0], prev_tracks=tracks)
    assert len(f0) == 2
    id_a = next(b["id"] for b in f0 if b["keypoints"][0][0] < 1.0)
    id_b = next(b["id"] for b in f0 if b["keypoints"][0][0] > 2.0)
    assert np.isfinite(next(b for b in f0 if b["id"] == id_a)["keypoints"][1]).all()  # filled from c1

    # Frame 1: cam0 loses Person A and only sees Person B; cam1 sees Person B first, Person A second
    c0_f1 = [{"id": 99, "keypoints": [[3.1, 1.0, 0.0], [3.1, 1.5, 0.0]], "confidence": [85.0, 80.0]}]
    c1_f1 = [{"id": 88, "keypoints": [[3.12, 1.0, 0.0], [3.1, 1.5, 0.0]], "confidence": [88.0, 85.0]},
             {"id": 77, "keypoints": [[0.1, 1.0, 0.0], [0.1, 1.5, 0.0]], "confidence": [80.0, 85.0]}]
    f1 = cz.fuse_bodies([c0_f1, c1_f1], prev_tracks=tracks)
    assert len(f1) == 2
    assert next(b["id"] for b in f1 if b["keypoints"][0][0] < 1.0) == id_a
    assert next(b["id"] for b in f1 if b["keypoints"][0][0] > 2.0) == id_b


def test_align_svo_units_preserves_multicam_body_fusion_on_frame0(sl, tmp_path, monkeypatch):
    # Two lagging SVOs with --body BODY_18 --body-cameras all; even if the lagging unit
    # returns [] on its catch-up grab, frame 0 MUST keep the other camera's detected body (H4).
    s0 = write_svo(tmp_path / "c0.svo2", sl, frames=10, serial=601, first_frame=0)
    s1 = write_svo(tmp_path / "c1.svo2", sl, frames=10, serial=602, first_frame=2)
    calib = write_calib(tmp_path / "cal.json", [601, 602])
    orig_rb = cz._Unit.retrieve_bodies

    def empty_on_cam0_catchup(self):
        if self.cam.serial == 601:
            return []  # lagging cam0 sees nobody; cam1 still sees the performer
        return orig_rb(self)

    monkeypatch.setattr(cz._Unit, "retrieve_bodies", empty_on_cam0_catchup)
    out = tmp_path / "svo_body"
    assert cz.main(parse(
        "--out", out, "--svo", "%s,%s" % (s0, s1), "--calib", calib,
        "--body", "BODY_18", "--body-cameras", "all", "--frames", 3,
    )) == 0
    take = Take.load(out)
    b0 = take.read_bodies(0)
    assert b0 is not None and len(b0) == 1  # frame 0 NOT wiped out by cam0's catch-up grab!


def test_skew_guard_drop_persistent_and_arg_validation(sl, tmp_path, monkeypatch):
    # M2 & M3 & Nit 4 CLI argument checks
    for bad_argv in (
        ["--out", str(tmp_path / "x"), "--drop-skewed"],  # missing --max-skew-ms
        ["--out", str(tmp_path / "x"), "--max-skew-ms", "nan"],
        ["--out", str(tmp_path / "x"), "--exposure", "45", "--gain", "-1"],  # mixed manual/auto AEC_AGC
        ["--out", str(tmp_path / "x"), "--matte", "world:inf"],
        ["--out", str(tmp_path / "x"), "--matte", "world:1.5,"],
    ):
        assert cz.main(parse(*bad_argv)) == 2, bad_argv

    # _SkewGuard drops transient spikes, and disables dropping after MAX_CONSECUTIVE_FAILS persistent spikes
    g = cz._SkewGuard(max_skew_ms=10.0, drop_skewed=True, n_units=2)
    t_bad = cz.Tick([], [], [0.0, 50.0])
    t_ok = cz.Tick([], [], [10.0, 12.0])
    assert g.should_drop(t_bad) is True
    assert g.should_drop(t_ok) is False  # resets consecutive drop counter
    assert g.dropped == 1 and g.exceeded == 1
    for _ in range(cz.MAX_CONSECUTIVE_FAILS):
        assert g.should_drop(t_bad) is True
    # Next persistent skewed tick must NOT drop (prevents 30:1 1-fps stall loop)
    assert g.should_drop(t_bad) is False
    assert g.should_drop(t_bad) is False
    assert g.dropped == 1 + cz.MAX_CONSECUTIVE_FAILS

    # M3: SVO playback must not write camera_settings; failed SDK setter must not report applied
    s0 = write_svo(tmp_path / "s0.svo2", sl, frames=5, serial=701)
    out_svo = tmp_path / "svo_no_cfg"
    assert cz.main(parse("--out", out_svo, "--svo", s0, "--exposure", 40, "--frames", 2)) == 0
    assert "camera_settings" not in Take.load(out_svo).extra["capture"]

    # Failed SDK set_camera_settings must NOT populate applied dict
    cam = sl.Camera()
    monkeypatch.setattr(cam, "set_camera_settings", lambda setting, val=-1: sl.ERROR_CODE.FAILURE)
    applied = cz._apply_camera_settings(sl, cam, parse("--out", tmp_path / "z", "--exposure", 40, "--whitebalance", 5000), "cam0")
    assert applied == {}


def test_live_director_expiry_and_exact_peak(sl,tmp_path,capsys):
    calls = iter(range(1,81))
    def poll():
        return {12:"mark 6 ue jump basketball",13:"mark 10 video dunk basketball",
                49:"quit"}.get(next(calls))
    out = tmp_path/"events"
    args = parse("--out",out,"--replay-buffer",.2,"--live-monitor")
    assert cz.run(args,sl,poll=poll)==0
    assert "@expired" in capsys.readouterr().out
    [root] = list(out.glob("take_*"))
    t = Take.load(root)
    capture = t.extra["capture"]
    assert capture["director"]["seq"]==10 and capture["director"]["output"]=="video"
    assert capture["event_frame"]==2 and t.frame_count==33
    assert np.array_equal(t.read_rgb("cam0",2),render(sl,9)[0])
