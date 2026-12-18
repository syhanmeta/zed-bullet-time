"""Tests for bt.export_web (browser viewer export)."""
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bt import geometry as G
from bt.__main__ import main as cli_main
from bt.bundle import Take
import bt.export_web as EW
from bt.export_web import (
    WEB_FORMAT, discover_ai, downsample_depth, export_web, parse_frames, read_depth_raw, viewer_hint, web_size,
)
from bt.mock_capture import SKELETON_BONES, generate


@pytest.fixture(scope="module")
def take1(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("w1") / "take", frames=3, width=96, height=54)


@pytest.fixture(scope="module")
def take2(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("w2") / "take", frames=3, cameras=2, width=96, height=54)


def _load(out):
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ helpers
def test_parse_frames_and_size():
    assert parse_frames(None, 5) == [0, 1, 2, 3, 4]
    assert parse_frames("1:3", 5) == [1, 2]
    assert parse_frames("2:", 5) == [2, 3, 4]
    assert parse_frames("::2", 5) == [0, 2, 4]
    assert parse_frames("4", 5) == [4]
    with pytest.raises(ValueError):
        parse_frames("7:9", 5)
    assert web_size(640, 360, 480) == (480, 270)
    assert web_size(96, 54, 480) == (96, 54)  # never upsamples


def test_downsample_depth_never_mixes_across_edges():
    d = np.full((36, 64), 2.0, np.float32)
    d[:, 31:] = 5.0  # step edge not aligned to the 4:3 footprints
    d[5, 5] = 0.0  # a dropout is ignored, not propagated
    out = downsample_depth(d, 48, 27)
    assert out.shape == (27, 48)
    assert set(np.unique(out).tolist()) <= {2.0, 5.0}
    assert np.all(out > 0)
    holes = np.zeros((8, 8), np.float32)
    assert np.all(downsample_depth(holes, 4, 4) == 0)


# ------------------------------------------------------------------ export
def test_manifest_schema_single_camera(take1):
    m = export_web(take1, max_width=48)
    out = take1.root / "web"
    assert _load(out) == json.loads(json.dumps(m))
    for k in ("format", "name", "fps", "frame_count", "frames", "pivot", "world_up", "depth_scale_m",
              "cameras", "plan", "plan_meta", "bodies", "ai"):
        assert k in m, k
    assert m["format"] == WEB_FORMAT and m["depth_scale_m"] == 0.001
    assert m["frames"] == [0, 1, 2] and m["frame_count"] == 3 and m["fps"] == 30.0
    cam = m["cameras"][0]
    assert (cam["width"], cam["height"]) == (48, 27)
    assert np.asarray(cam["world_from_cam"]).shape == (4, 4)
    for f in m["frames"]:
        png = out / cam["rgb"].format(frame=f)
        dep = out / cam["depth"].format(frame=f)
        assert png.is_file() and dep.is_file()
        with Image.open(png) as im:
            assert im.size == (48, 27) and im.mode == "RGB"
        assert dep.stat().st_size == 48 * 27 * 2
    # default for one camera: +-30 deg sweep, freeze in the middle
    pm = m["plan_meta"]
    assert pm["mode"] == "sweep" and pm["orbit_deg"] == 30.0
    assert pm["reference_camera"] == "cam0" and pm["freeze_frame"] == 1
    assert pm["orbit_frames"] == 90
    freeze = [s for s in m["plan"] if s["phase"] == "freeze"]
    assert len(freeze) == 90 and all(s["capture_frame"] == 1 for s in freeze)
    assert max(s["yaw_deg"] for s in freeze) == pytest.approx(30, abs=0.5)
    assert set(m["plan"][0]) == {"t", "capture_frame", "yaw_deg", "pitch_deg", "phase"}
    # skeleton layer
    b = m["bodies"]
    assert b["format"] == "MOCK_16" and b["bones"] == SKELETON_BONES and len(b["names"]) == 16
    assert sorted(b["frames"]) == ["0", "1", "2"]
    assert len(b["frames"]["1"][0]["keypoints"]) == 16 and b["frames"]["1"][0]["id"] == 0
    assert m["ai"] == []


def test_scaled_intrinsics_reproject_into_full_res(take1):
    m = export_web(take1, max_width=48)
    cam = m["cameras"][0]
    full = take1.cameras[0]
    w, h = cam["width"], cam["height"]
    web = read_depth_raw(take1.root / "web" / cam["depth"].format(frame=1), w, h).astype(np.float64) / 1000.0
    ref = take1.read_depth_m("cam0", 1)
    pose = np.asarray(cam["world_from_cam"])
    vs, us = np.nonzero(web > 0)
    # sky has no depth and, at this tiny size, the edge filter also thins the grazing floor
    assert len(us) > 0.25 * w * h
    z = web[vs, us]
    pc = np.stack([(us - cam["cx"]) * z / cam["fx"], (vs - cam["cy"]) * z / cam["fy"], z], 1)
    pw = G.transform_points(pose, pc)
    u, v, zz = G.project_points(G.transform_points(G.invert_pose(full.pose), pw), full.fx, full.fy, full.cx, full.cy)
    # the web pixel centre maps to (u'+0.5)/s - 0.5 in the full-res image (pixel-centre convention)
    s = w / float(full.width)
    assert np.max(np.abs(u - ((us + 0.5) / s - 0.5))) < 1e-6
    assert np.max(np.abs(v - ((vs + 0.5) / s - 0.5))) < 1e-6
    # 96 -> 48 (factor 2): the point lands in the middle of its 2x2 full-res footprint
    u0 = np.floor(u).astype(int)
    v0 = np.floor(v).astype(int)
    assert np.array_equal(u0, 2 * us) and np.array_equal(v0, 2 * vs)
    foot = np.stack([ref[v0 + dv, u0 + du] for dv in (0, 1) for du in (0, 1)], 1)  # (N, 4)
    valid = foot > 0
    # the web depth is one of the real samples of its footprint (no averaging), 1 mm quantised
    diff = np.where(valid, np.abs(foot - zz[:, None]), np.inf).min(1)
    assert np.all(diff <= 0.0006)
    # on the subject (~3 m, noisy curved spheres) it matches the full-res depth within a few cm
    mask = take1.read_mask("cam0", 1)
    subj = np.stack([mask[v0 + dv, u0 + du] for dv in (0, 1) for du in (0, 1)], 1).all(1)
    assert subj.sum() > 10
    err = np.abs(np.median(foot[subj], 1) - zz[subj])
    assert np.median(err) < 0.03 and err.max() < 0.1


def test_multi_camera_defaults_to_orbit(take2):
    m = export_web(take2, max_width=64)
    assert [c["id"] for c in m["cameras"]] == ["cam0", "cam1"]
    assert m["plan_meta"]["mode"] == "orbit" and m["plan_meta"]["orbit_deg"] == 360.0
    p0 = np.asarray(m["cameras"][0]["world_from_cam"])[:3, 3]
    p1 = np.asarray(m["cameras"][1]["world_from_cam"])[:3, 3]
    assert np.linalg.norm(p0 - p1) > 1.0
    freeze = [s for s in m["plan"] if s["phase"] == "freeze"]
    assert freeze[-1]["yaw_deg"] == pytest.approx(360.0)
    for c in m["cameras"]:
        assert (c["width"], c["height"]) == (64, 36)
        for f in m["frames"]:
            assert (take2.root / "web" / c["depth"].format(frame=f)).stat().st_size == 64 * 36 * 2
    assert m["bodies"] is not None


def test_ai_discovery(take1, tmp_path):
    bullet = take1.root / "bullet"
    (bullet / "inpaint").mkdir(parents=True, exist_ok=True)
    for name in ("v0.png", "v1.png"):
        Image.new("RGB", (8, 8)).save(bullet / "inpaint" / name)
    (bullet / "inpaint" / "index.json").write_text(json.dumps({
        "label": "Inpaint", "kind": "inpaint", "frame": 1,
        "views": [{"file": "v0.png", "yaw_deg": -15, "pitch_deg": 0},
                  {"file": "v1.png", "yaw_deg": 15, "pitch_deg": 5},
                  {"file": "missing.png", "yaw_deg": 30}],
    }), encoding="utf-8")
    (bullet / "empty").mkdir(exist_ok=True)
    (bullet / "empty" / "index.json").write_text(json.dumps({"views": []}), encoding="utf-8")
    (bullet / "broken").mkdir(exist_ok=True)
    (bullet / "broken" / "index.json").write_text("{not json", encoding="utf-8")
    try:
        m = export_web(take1, max_width=48, frames="0:2")
        assert m["frames"] == [0, 1]
        assert len(m["ai"]) == 1
        e = m["ai"][0]
        assert e["label"] == "Inpaint" and e["kind"] == "inpaint" and e["frame"] == 1
        assert e["base"] == "../bullet/inpaint/"
        assert [v["file"] for v in e["views"]] == ["v0.png", "v1.png"]
        assert e["views"][1]["yaw_deg"] == 15.0 and e["views"][1]["pitch_deg"] == 5.0
        # relative base follows a custom output directory
        other = discover_ai(take1.root, take1.root / "exports" / "web2")
        assert other[0]["base"] == "../../bullet/inpaint/"
    finally:
        import shutil
        shutil.rmtree(bullet)


def test_cli_options(take2, capsys):
    rc = cli_main(["export-web", "--take", str(take2.root), "--max-width", "48", "--frames", "1:3",
                   "--mode", "sweep", "--orbit-deg", "20", "--freeze", "2", "--orbit-seconds", "1",
                   "--pitch", "10"])
    assert rc == 0
    m = _load(take2.root / "web")
    assert m["frames"] == [1, 2] and m["frame_count"] == 2
    pm = m["plan_meta"]
    assert pm["mode"] == "sweep" and pm["orbit_deg"] == 20.0 and pm["freeze_frame"] == 2
    assert pm["orbit_frames"] == 30 and pm["pitch_deg"] == 10.0
    freeze = [s for s in m["plan"] if s["phase"] == "freeze"]
    assert all(s["capture_frame"] == 2 for s in freeze)
    assert max(s["pitch_deg"] for s in freeze) == pytest.approx(10, abs=0.1)
    assert [s["capture_frame"] for s in m["plan"] if s["phase"] == "pre"] == [1]
    assert sorted(m["bodies"]["frames"]) == ["1", "2"]
    assert "viewer/index.html?take=" in capsys.readouterr().out


def test_cli_missing_take_is_friendly(tmp_path, capsys):
    rc = cli_main(["export-web", "--take", str(tmp_path / "nope")])
    assert rc != 0
    assert "take.json" in capsys.readouterr().out


def test_take_without_bodies(tmp_path):
    take = generate(tmp_path / "nb", frames=2, width=32, height=18)
    take.extra.pop("body", None)
    take.save_meta()
    m = export_web(Take.load(take.root))
    assert m["bodies"] is None
    assert m["cameras"][0]["width"] == 32  # smaller than max-width: kept as is


# ------------------------------------------------------------------ review additions
def test_btmath_fixture_is_current():
    """tests/js/btmath_expected.json (used by node --test tests/js/) == what bt/geometry.py gives now."""
    here = Path(__file__).resolve().parent / "js"
    spec = importlib.util.spec_from_file_location("btmath_expected", str(here / "btmath_expected.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fresh = json.loads(json.dumps(mod.build()))
    committed = json.loads((here / "btmath_expected.json").read_text(encoding="utf-8"))

    def cmp(a, b, path="$"):
        if isinstance(a, dict):
            assert sorted(a) == sorted(b), path
            for k in a:
                cmp(a[k], b[k], path + "." + k)
        elif isinstance(a, list):
            assert len(a) == len(b), path
            for i, (x, y) in enumerate(zip(a, b)):
                cmp(x, y, "%s[%d]" % (path, i))
        elif isinstance(a, float) or isinstance(b, float):
            assert a == pytest.approx(b, abs=1e-12), path
        else:
            assert a == b, path

    cmp(fresh, committed)


def test_plan_is_real_time_with_frame_step(take1):
    # --frames ::2 exports capture frames 0 and 2; the pre-roll still lasts 2 capture ticks
    m = export_web(take1, max_width=48, frames="::2")
    assert m["frames"] == [0, 2] and m["frame_count"] == 2
    pm = m["plan_meta"]
    assert pm["freeze_frame"] == 2
    pre = [s["capture_frame"] for s in m["plan"] if s["phase"] == "pre"]
    assert pre == [0, 0]  # frame 1 was not exported: frame 0 is held for its duration
    assert all(s["capture_frame"] in m["frames"] for s in m["plan"])
    assert [s["t"] for s in m["plan"]] == list(range(len(m["plan"])))
    m = export_web(take1, max_width=48, frames=[2, 0, 2], freeze=0)  # unsorted / duplicate list
    assert m["frames"] == [0, 2] and m["plan_meta"]["freeze_frame"] == 0
    assert [s["capture_frame"] for s in m["plan"] if s["phase"] == "post"] == [0, 2]


def test_ai_discovery_tolerates_bad_entries(take1, monkeypatch):
    sub = take1.root / "bullet" / "odd"
    sub.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8)).save(sub / "a.png")
    absolute = str((sub / "a.png").resolve())
    (sub / "index.json").write_text(json.dumps({
        "frame": "not-a-number",
        "views": [{"file": "a.png", "yaw_deg": "left"}, {"file": absolute, "yaw_deg": 5},
                  {"file": "a.png", "yaw_deg": 10}],
    }), encoding="utf-8")
    (take1.root / "bullet" / "notlist").mkdir(exist_ok=True)
    (take1.root / "bullet" / "notlist" / "index.json").write_text('{"views": 3}', encoding="utf-8")
    try:
        sets = discover_ai(take1.root, take1.root / "web")
        assert len(sets) == 1
        assert sets[0]["frame"] is None and sets[0]["views"] == [{"file": "a.png", "yaw_deg": 10.0, "pitch_deg": 0.0}]

        def other_drive(target, start):
            raise ValueError("path is on mount 'C:', start on mount 'D:'")

        monkeypatch.setattr(EW, "_rel", other_drive)  # --out on another Windows drive
        assert discover_ai(take1.root, take1.root / "web") == []
    finally:
        import shutil
        shutil.rmtree(take1.root / "bullet")


def test_broken_bodies_file_does_not_sink_export(tmp_path, capsys):
    take = generate(tmp_path / "bb", frames=2, width=32, height=18)
    take.bodies_path(1).write_text("{broken", encoding="utf-8")
    m = export_web(take)
    assert sorted(m["bodies"]["frames"]) == ["0"]
    assert "bodies frame 1 unreadable" in capsys.readouterr().out


def test_cli_take_json_missing_field_is_friendly(tmp_path, capsys):
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "take.json").write_text(json.dumps({"format": "zed-bullet-time/1"}), encoding="utf-8")
    rc = cli_main(["export-web", "--take", str(tmp_path / "t")])
    assert rc == 1
    assert "missing field" in capsys.readouterr().out


def test_viewer_hint_paths(tmp_path, monkeypatch):
    viewer = EW.VIEWER_DIR
    repo = viewer.parent
    lines = viewer_hint(repo / "captures" / "demo" / "web" / "manifest.json")
    assert "--bind 127.0.0.1" in lines[0] and "--directory" not in lines[0]
    assert lines[1].endswith("/viewer/index.html?take=../captures/demo/web/manifest.json")
    # export outside the repo: serve the common folder, take= is relative to viewer/index.html
    vdir = tmp_path / "proj" / "viewer"
    lines = viewer_hint(tmp_path / "exports" / "my take+1" / "web" / "manifest.json", viewer_dir=vdir)
    assert '--directory "%s"' % os.path.abspath(str(tmp_path)) in lines[0]
    assert lines[1].endswith("/proj/viewer/index.html?take=../../exports/my%20take%2B1/web/manifest.json")
    # nothing in common but the drive root: never suggest serving a whole drive
    lone = Path(tmp_path.anchor) / "zz_bt_viewer_that_does_not_exist" / "viewer"
    lines = viewer_hint(tmp_path / "web" / "manifest.json", viewer_dir=lone)
    assert len(lines) == 1 and "--out" in lines[0] and "http.server" not in lines[0]

    def no_common(paths):
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(EW.os.path, "commonpath", no_common)
    lines = viewer_hint(tmp_path / "web" / "manifest.json")
    assert len(lines) == 1 and "different drives" in lines[0]


def test_ai_discovery_preserves_render_and_mask_and_preview_server(take1):
    import threading
    import urllib.request
    from bt.preview import resolve_serve_target, start_server

    bullet = take1.root / "bullet" / "inpaint"
    bullet.mkdir(parents=True, exist_ok=True)
    for name in ("view_000.png", "render_000.png", "mask_000.png"):
        Image.new("RGB", (8, 8)).save(bullet / name)
    (bullet / "index.json").write_text(json.dumps({
        "label": "ComfyUI inpaint (lama)", "kind": "inpaint", "frame": 1,
        "views": [{"file": "view_000.png", "render": "render_000.png",
                   "mask": "mask_000.png", "yaw_deg": -30, "pitch_deg": 0}],
    }), encoding="utf-8")
    try:
        m = export_web(take1, max_width=48)
        v = m["ai"][0]["views"][0]
        assert v["file"] == "view_000.png"
        assert v["render"] == "render_000.png"
        assert v["mask"] == "mask_000.png"

        # Preview server resolves target and serves manifest.json over HTTP
        root, man, url_path = resolve_serve_target(take1.root, viewer_dir=take1.root / "viewer")
        assert man == take1.root / "web" / "manifest.json"
        assert "manifest.json" in url_path
        srv, port = start_server(root, port=0)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/web/manifest.json" % port, timeout=3) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode("utf-8"))
                assert data["ai"][0]["views"][0]["render"] == "render_000.png"
        finally:
            srv.shutdown()
            srv.server_close()
    finally:
        import shutil
        shutil.rmtree(take1.root / "bullet")
