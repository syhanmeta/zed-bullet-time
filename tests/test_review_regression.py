import pytest
from types import SimpleNamespace
from bt import capture_zed, comfy_stage, export_video
from bt.mock_capture import generate


def test_failed_reconstruction_preserves_previous_output(tmp_path, monkeypatch):
    take = generate(tmp_path / "take", frames=1, width=64, height=32)
    dst = take.root / "bullet" / "3d_moge2"
    dst.mkdir(parents=True)
    for name in ("mesh.glb", "index.json"):
        (dst / name).write_bytes(b"previous")
    def offline(args):
        raise OSError("offline")
    monkeypatch.setattr(comfy_stage, "_connect", offline)
    with pytest.raises(OSError):
        comfy_stage.run_reconstruct(SimpleNamespace(take=take.root, model="moge2", frame=0, dry_run=False))
    assert [f.read_bytes() for f in dst.iterdir()] == [b"previous"] * 2


def test_mixed_svo_timestamps_stay_aligned(monkeypatch):
    units = [SimpleNamespace(is_svo=True, fps=fps, n=0, svo_left=None) for fps in (30, 15)]
    sl = SimpleNamespace(ERROR_CODE=SimpleNamespace(END_OF_SVOFILE_REACHED=object()))
    def grab(sl, unit, runtime, eof):
        ts = 1000 + round(1000 * unit.n / unit.fps)
        unit.n += 1
        return "ok", (None, None, ts, None)
    monkeypatch.setattr(capture_zed, "_grab_unit", grab)
    for _ in range(16):
        status, tick = capture_zed.grab_tick(sl, units, None)
        assert status == "ok" and max(tick.ts_ms) == min(tick.ts_ms)


def test_zero_confidence_has_zero_weight():
    def detection(x, confidence):
        return [{"keypoints": [[x, 0, 0]], "confidence": [confidence]}]
    inputs = [detection(0, 100), detection(0.3, 0)]
    assert capture_zed.fuse_bodies(inputs)[0]["keypoints"][0][0] == 0


def test_partial_orbit_resumes_after_freeze(tmp_path, monkeypatch):
    take = generate(tmp_path / "take", frames=9, width=96, height=64, noise=False)
    monkeypatch.setattr(export_video, "write_video", lambda frames, *a, **kw: list(frames))
    frames = export_video.export_take_video(take, mode="orbit", orbit_deg=90, freeze=3, orbit_seconds=.1)
    assert len(set(f.tobytes() for f in frames[-5:])) == 5

def test_ue_screenshot_sequence_requests_four_distinct_frames():
    import ast
    from pathlib import Path
    from unittest.mock import Mock
    script = Path(__file__).resolve().parents[1] / "tools" / "ue_smoke.py"
    source = ast.parse(script.read_text(encoding="utf-8"))
    funcs = [node for node in source.body if getattr(node, "name", "") in ("step", "tick")]
    import json
    import traceback
    ue = Mock()
    timer = Mock()
    state = dict(tick=0, t0=0, done=False, cam=object(), shots=list(zip("abcd", range(4))))
    report = {"steps": [], "errors": []}
    ns = dict(state=state, report=report, unreal=ue, time=timer, json=json, save=Mock(), traceback=traceback)
    exec(compile(ast.Module(body=funcs, type_ignores=[]), str(script), "exec"), ns)
    for i in range(4):
        timer.time.return_value = 24 + i * 12
        ns["tick"](0)
    assert report["errors"] == [] and [s["frame"] for s in report["steps"]] == list(range(4))
    assert ue.AutomationLibrary.take_high_res_screenshot.call_count == 4
