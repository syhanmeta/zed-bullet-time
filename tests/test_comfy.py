"""Tests for the ComfyUI stage: client, workflow builders, inpaint/SV3D pipelines (fake server)."""
import argparse
import io
import json
import os
import socket
import sys

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_comfy_server import INPAINT_COLOR, LINK_TYPES, NODE_SPECS, FakeComfy, is_link, validate_graph  # noqa: E402

from bt import comfy_stage  # noqa: E402
from bt.comfy_client import ComfyClient, ComfyError, format_prompt_error  # noqa: E402
from bt.comfy_workflows import (dump_workflows, flux_fill_workflow, hunyuan3d_mv_workflow,
                                inpaint_workflow, lama_inpaint_workflow, moge_3d_workflow,
                                sv3d_workflow, triposplat_3dgs_workflow)  # noqa: E402
from bt.matte import dilate, erode  # noqa: E402
from bt.mock_capture import generate  # noqa: E402


def run_cli(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    comfy_stage.register(sub)
    args = parser.parse_args(argv)
    return args.func(args)


def load(path, mode="RGB"):
    with Image.open(path) as im:
        return np.asarray(im.convert(mode)).copy()


def png(arr):
    buf = io.BytesIO()
    Image.fromarray(np.asarray(arr, np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def dead_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return "http://127.0.0.1:%d" % port


@pytest.fixture
def take(tmp_path):
    return generate(tmp_path / "t", frames=2, width=96, height=54)


# ------------------------------------------------------------ graph builders
@pytest.mark.parametrize("wf", [inpaint_workflow("x.png"), sv3d_workflow("x.png")], ids=["inpaint", "sv3d"])
def test_graph_integrity(wf):
    assert json.loads(json.dumps(wf)) == wf
    for nid, node in wf.items():
        assert isinstance(nid, str) and node["_meta"]["title"]
        spec = NODE_SPECS[node["class_type"]]
        req = spec["input"]["required"]
        assert set(node["inputs"]) == set(req), node["class_type"]
        for name, v in node["inputs"].items():
            want = req[name][0]
            if is_link(v):
                outs = NODE_SPECS[wf[v[0]]["class_type"]]["output"]  # RETURN_TYPES of the source
                assert 0 <= v[1] < len(outs), (nid, name)
                assert outs[v[1]] == want, (nid, name, outs[v[1]], want)
            else:
                assert not (isinstance(want, str) and want in LINK_TYPES), (nid, name)
    # every node feeds the single SaveImage (no dangling nodes)
    saves = [k for k, n in wf.items() if n["class_type"] == "SaveImage"]
    assert len(saves) == 1
    seen, todo = set(), list(saves)
    while todo:
        k = todo.pop()
        seen.add(k)
        todo += [v[0] for v in wf[k]["inputs"].values() if is_link(v) and v[0] not in seen]
    assert seen == set(wf)
    assert validate_graph(wf, NODE_SPECS) == (None, {})


def test_specific_wiring():
    wf = inpaint_workflow("v.png", seed=7, grow_mask_by=8)
    by = {n["class_type"]: n for n in wf.values() if n["class_type"] != "CLIPTextEncode"}
    load_id = next(k for k, n in wf.items() if n["class_type"] == "LoadImage")
    assert by["VAEEncodeForInpaint"]["inputs"]["mask"] == [load_id, 1]  # MASK = 1 - alpha
    assert by["VAEEncodeForInpaint"]["inputs"]["grow_mask_by"] == 8
    assert by["KSampler"]["inputs"]["denoise"] == 1.0 and by["KSampler"]["inputs"]["seed"] == 7
    sv = sv3d_workflow("o.png")
    by = {n["class_type"]: (k, n) for k, n in sv.items()}
    cond_id = by["SV3D_Conditioning"][0]
    ks = by["KSampler"][1]["inputs"]
    assert ks["positive"] == [cond_id, 0] and ks["negative"] == [cond_id, 1] and ks["latent_image"] == [cond_id, 2]
    # Stability's sv3d reference guider is triangular (min CFG at the input view, max on the far side)
    assert ks["model"] == [by["VideoTriangleCFGGuidance"][0], 0]
    assert by["VideoTriangleCFGGuidance"][1]["inputs"]["min_cfg"] == 1.0 and ks["cfg"] == 2.5
    assert by["SV3D_Conditioning"][1]["inputs"]["video_frames"] == 21
    lin = sv3d_workflow("o.png", guidance="linear")
    assert validate_graph(lin, NODE_SPECS) == (None, {})
    assert "VideoLinearCFGGuidance" in {n["class_type"] for n in lin.values()}
    with pytest.raises(ValueError):
        sv3d_workflow("o.png", guidance="nope")


def test_dump_workflows(tmp_path):
    paths = dump_workflows(tmp_path / "wf")
    assert sorted(p.name for p in paths) == [
        "flux_fill_api.json", "hunyuan3d_mv_api.json", "inpaint_api.json",
        "lama_inpaint_api.json", "moge_3d_api.json", "sv3d_api.json", "triposplat_3dgs_api.json",
    ]
    for p in paths:
        assert validate_graph(json.loads(p.read_text(encoding="utf-8")), NODE_SPECS)[0] is None
    assert run_cli(["comfy", "dump-workflows", "--out", str(tmp_path / "cli")]) == 0
    assert (tmp_path / "cli" / "sv3d_api.json").exists()
    assert (tmp_path / "cli" / "lama_inpaint_api.json").exists()
    assert (tmp_path / "cli" / "flux_fill_api.json").exists()


# -------------------------------------------------------------------- client
def test_upload_multipart(tmp_path):
    data = png(np.dstack([np.full((10, 12, 3), 99, np.uint8), np.zeros((10, 12), np.uint8)]))
    with FakeComfy() as fake:
        c = ComfyClient(fake.url)
        assert c.upload_image(data, "a b.png") == "a b.png"
        assert fake.uploads["a b.png"] == data
        f = fake.upload_fields[-1]
        assert f["overwrite"] == "true" and f["type"] == "input" and f["subfolder"] == ""
        assert f["_image_content_type"] == "image/png" and f["_filename"] == "a b.png"
        p = tmp_path / "x.png"
        p.write_bytes(data)
        assert c.upload_image(p, "x.png", subfolder="bt") == "bt/x.png"
        assert fake.uploads["bt/x.png"] == data
        assert c.upload_image(data, "x.png", overwrite=False, subfolder="bt") == "bt/x (1).png"
        assert c.system_stats()["system"]["os"] == "fake"


def test_run_roundtrip_and_polling():
    with FakeComfy(polls_before_done=2) as fake:
        c = ComfyClient(fake.url, poll_s=0.01)
        name = c.upload_image(png(np.zeros((16, 24, 4), np.uint8)), "in.png")
        out = c.run(inpaint_workflow(name))
        assert len(out) == 1
        img = Image.open(io.BytesIO(out[0]))
        assert img.size == (24, 16) and img.convert("RGB").getpixel((0, 0)) == INPAINT_COLOR
        rec = next(iter(fake.prompts.values()))
        assert rec["polls"] == 3 and rec["client_id"] == c.client_id


def test_prompt_400_node_errors():
    with FakeComfy() as fake:
        c = ComfyClient(fake.url)
        with pytest.raises(ComfyError) as ei:
            c.queue_prompt(inpaint_workflow("never_uploaded.png", ckpt_name="nope.ckpt"))
        msg = str(ei.value)
        assert ei.value.status == 400 and "1" in ei.value.payload["node_errors"]
        assert "Prompt outputs failed validation" in msg
        assert "node 1 (CheckpointLoaderSimple)" in msg and "nope.ckpt" in msg
        assert "node 2 (LoadImage)" in msg and "Invalid image file" in msg
        wf = inpaint_workflow("x.png")
        wf["9"] = {"class_type": "NoSuchNode", "inputs": {}}
        with pytest.raises(ComfyError, match="Node 'NoSuchNode' not found.*Node ID '#9'"):
            c.queue_prompt(wf)


def test_prompt_accepted_with_partial_node_errors():
    # ComfyUI queues a prompt when >= 1 output validates and still lists the dropped outputs in
    # node_errors; the client must not abandon the queued job.
    with FakeComfy(partial_node_errors=True) as fake:
        c = ComfyClient(fake.url, poll_s=0.01)
        name = c.upload_image(png(np.zeros((8, 8, 4), np.uint8)), "in.png")
        out = c.run(inpaint_workflow(name))
        assert len(out) == 1 and len(fake.prompts) == 1


def test_format_prompt_error_plain():
    txt = format_prompt_error({"error": {"type": "x", "message": "boom", "details": "d"},
                               "node_errors": {"10": {"class_type": "K", "errors": [{"message": "m", "details": "dd"}]}}})
    assert txt.splitlines() == ["ComfyUI rejected the workflow: boom (d)", "  node 10 (K): m: dd"]


def test_history_error_status():
    with FakeComfy(exec_error=True) as fake:
        c = ComfyClient(fake.url, poll_s=0.01)
        name = c.upload_image(png(np.zeros((8, 8, 4), np.uint8)), "in.png")
        with pytest.raises(ComfyError) as ei:
            c.run(inpaint_workflow(name))
        assert "CUDA out of memory" in str(ei.value) and "KSampler" in str(ei.value)


def test_wait_timeout():
    with FakeComfy(polls_before_done=10 ** 6) as fake:
        c = ComfyClient(fake.url, poll_s=0.01)
        name = c.upload_image(png(np.zeros((8, 8, 4), np.uint8)), "in.png")
        pid = c.queue_prompt(inpaint_workflow(name))
        with pytest.raises(ComfyError, match="timed out"):
            c.wait(pid, timeout_s=0.05)


def test_connection_refused(take, capsys):
    url = dead_url()
    with pytest.raises(ComfyError, match="not reachable at %s" % url):
        ComfyClient(url, timeout=5).system_stats()
    assert run_cli(["comfy", "inpaint", "--take", str(take.root), "--server", url]) == 2
    err = capsys.readouterr().err
    assert "not reachable" in err and "python main.py --listen" in err and "Traceback" not in err


def test_missing_checkpoint(take, capsys):
    with FakeComfy(ckpts=["other.safetensors", "sub\\sv3d_u.safetensors"]) as fake:
        c = ComfyClient(fake.url)
        with pytest.raises(ComfyError) as ei:
            c.check_model("CheckpointLoaderSimple", "ckpt_name", "sd-v1-5-inpainting.ckpt")
        assert "other.safetensors" in str(ei.value) and "sd-v1-5-inpainting.ckpt" in str(ei.value)
        # bare file name resolves to the unique sub-folder entry
        assert c.check_model("ImageOnlyCheckpointLoader", "ckpt_name", "sv3d_u.safetensors") == "sub\\sv3d_u.safetensors"
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--server", fake.url, "--poll", "0.01"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "not installed" in err and "--ckpt" in err and "Traceback" not in err


def test_missing_nodes(take, capsys):
    with FakeComfy(missing_nodes={"SV3D_Conditioning", "VideoTriangleCFGGuidance"}) as fake:
        with pytest.raises(ComfyError) as ei:
            ComfyClient(fake.url).check_nodes(sv3d_workflow("x.png"))
        assert "SV3D_Conditioning, VideoTriangleCFGGuidance" in str(ei.value) and "Update ComfyUI" in str(ei.value)
        assert run_cli(["comfy", "sv3d", "--take", str(take.root), "--server", fake.url]) == 2
    assert "missing node type" in capsys.readouterr().err


def test_missing_take(tmp_path, capsys):
    assert run_cli(["comfy", "sv3d", "--take", str(tmp_path / "nope"), "--dry-run"]) == 2
    assert "no take at" in capsys.readouterr().err


def test_broken_take_json(tmp_path, capsys):
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "take.json").write_text('{"format": "zed-bullet-time/1"}', encoding="utf-8")  # no cameras
    assert run_cli(["comfy", "inpaint", "--take", str(bad), "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert "incomplete take.json" in err and "Traceback" not in err


def test_non_image_download_is_a_clean_error(take, capsys):
    with FakeComfy(view_garbage=True) as fake:
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--views", "1",
                      "--yaws=30", "--server", fake.url, "--poll", "0.01"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "not an image" in err and "Traceback" not in err


# ------------------------------------------------------------- hole helpers
def test_clean_holes_speckles_vs_disocclusion():
    h, w = 40, 60
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[..., 0] = np.linspace(0, 250, w).astype(np.uint8)[None]
    rgb[..., 1] = 100
    holes = np.zeros((h, w), bool)
    holes[5, 5] = holes[20, 40] = holes[30, 10:12] = True  # point-sparsity speckles
    holes[10:24, 20:34] = True  # a real disocclusion
    rgb[holes] = 0
    base, remaining, mask = comfy_stage.clean_holes(rgb, holes)
    big = np.zeros_like(holes)
    big[10:24, 20:34] = True
    assert np.array_equal(remaining, big)
    assert np.array_equal(mask, dilate(big, 2))
    assert abs(int(base[20, 40, 0]) - int(rgb[20, 39, 0]) // 2 - int(rgb[20, 41, 0]) // 2) <= 3
    assert base[5, 5, 1] == 100 and np.array_equal(base[~holes], rgb[~holes])


def test_composite_and_fill():
    mask = np.zeros((20, 20), bool)
    mask[5:15, 5:15] = True
    wgt = comfy_stage.feather_weights(mask, 2)
    assert (wgt[~mask] == 0).all() and (wgt[erode(mask, 2)] == 1).all() and 0 < wgt[5, 10] < 1
    render = np.full((20, 20, 3), 10, np.uint8)
    out = comfy_stage.composite(render, np.full((20, 20, 3), 200, np.uint8), mask)
    assert (out[~mask] == 10).all() and (out[10, 10] == 200).all()
    filled = comfy_stage.pushpull_fill(np.where(mask[..., None], 0, render).astype(np.uint8), ~mask)
    assert (filled == 10).all()


def test_feather_never_leaks_render_into_holes():
    # mask = dilate(holes, 2) and a 2 px inward feather: every real hole pixel must be pure AI
    rng = np.random.default_rng(0)
    for _ in range(50):
        holes = dilate(rng.random((30, 40)) < rng.uniform(0.01, 0.3), int(rng.integers(0, 3)))
        mask = dilate(holes, 2)
        assert (comfy_stage.feather_weights(mask, 2)[holes] == 1).all()
        out = comfy_stage.composite(np.zeros((30, 40, 3), np.uint8), np.full((30, 40, 3), 77, np.uint8), mask)
        assert (out[holes] == 77).all() and (out[~mask] == 0).all()


def test_view_sampling():
    assert comfy_stage.plan_yaws("sweep", 30, 5) == [-30, -15, 0, 15, 30]
    assert comfy_stage.plan_yaws("orbit", 360, 4) == [0, 90, 180, 270]
    assert comfy_stage.plan_yaws("orbit", 90, 3) == [0, 45, 90]
    assert comfy_stage.parse_yaws("-30, -15,0,15 30") == [-30, -15, 0, 15, 30]


def test_sv3d_frame_to_yaw_mapping():
    # sv3d_u (Stability reference sampler): frame i at 360*(i+1)/N, the LAST frame is the input view
    assert comfy_stage.sv3d_yaws(4, "u") == [90, 180, 270, 0]
    u = comfy_stage.sv3d_yaws(21, "u")
    assert u[-1] == 0 and abs(u[0] - 360 / 21) < 1e-3 and abs(u[10] - 360 * 11 / 21) < 1e-3
    assert comfy_stage.sv3d_input_view(21, "u") == 20
    # sv3d_p in ComfyUI: SV3D_Conditioning azimuth = i*360/(N-1); frame 0 = input view, frame N-1 = 360
    p = comfy_stage.sv3d_yaws(21, "p")
    assert p[0] == 0 and p[1] == 18 and p[10] == 180 and p[-1] == 0
    assert comfy_stage.sv3d_input_view(21, "p") == 0
    assert comfy_stage.sv3d_azimuths(21, "p")[-1] == 360
    assert all(0 <= y < 360 for y in u + p)
    # variant from the checkpoint name (also inside a sub-folder), overridable
    assert comfy_stage.sv3d_variant("sv3d_u.safetensors") == "u"
    assert comfy_stage.sv3d_variant("SV3D\\sv3d_p.safetensors") == "p"
    assert comfy_stage.sv3d_variant("my_model.safetensors") == "u"
    assert comfy_stage.sv3d_variant("sv3d_u.safetensors", "p") == "p"


# ------------------------------------------------------------- end to end
def _check_inpaint_outputs(out, n):
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx["kind"] == "inpaint" and idx["label"] == "ComfyUI inpaint" and len(idx["views"]) == n
    any_mask = False
    for i, v in enumerate(idx["views"]):
        assert v["file"] == "view_%03d.png" % i
        render, view = load(out / ("render_%03d.png" % i)), load(out / v["file"])
        mask = load(out / ("mask_%03d.png" % i), "L") > 127
        assert render.shape == view.shape == (idx["height"], idx["width"], 3)
        assert np.array_equal(view[~mask], render[~mask])  # composite keeps every non-mask pixel
        any_mask |= bool(mask.any())
    assert any_mask
    return idx


def test_inpaint_end_to_end(take):
    with FakeComfy() as fake:
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--views", "3",
                      "--server", fake.url, "--poll", "0.01", "--seed", "42"])
        assert rc == 0
        out = take.root / "bullet" / "inpaint"
        idx = _check_inpaint_outputs(out, 3)
        assert idx["frame"] == 1 and idx["dry_run"] is False and idx["server"] == fake.url
        assert (idx["width"], idx["height"]) == (96, 54)
        assert [v["yaw_deg"] for v in idx["views"]] == [-30, 0, 30]
        assert idx["plan_meta"]["mode"] == "sweep" and idx["source"] == "mock"
        n_ai = sum(v["ai"] for v in idx["views"])
        assert n_ai == len(fake.prompts) == len(fake.uploads) >= 1
        seeds = {[n for n in p["prompt"].values() if n["class_type"] == "KSampler"][0]["inputs"]["seed"]
                 for p in fake.prompts.values()}
        assert seeds == {42}
        for i, v in enumerate(idx["views"]):
            mask = load(out / v["mask"], "L") > 127
            if v["ai"]:  # deep inside the mask the AI result is used as is
                assert (load(out / v["file"])[erode(mask, 2)] == INPAINT_COLOR).all()
                up = Image.open(io.BytesIO(fake.uploads["bt_t_f000001_v%03d.png" % i]))
                assert up.mode == "RGBA" and up.size == (96, 56)  # padded to /8
                alpha = np.asarray(up)[:54, :, 3]
                assert np.array_equal(alpha == 0, mask)


def test_inpaint_dry_run(take):
    rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--yaws=-20,0,20", "--dry-run",
                  "--server", dead_url()])
    assert rc == 0
    out = take.root / "bullet" / "inpaint"
    idx = _check_inpaint_outputs(out, 3)
    assert idx["dry_run"] is True and idx["server"] is None
    assert [v["yaw_deg"] for v in idx["views"]] == [-20, 0, 20] and idx["plan_meta"]["views_from"] == "yaws"
    for i in range(3):
        wf = json.loads((out / ("workflow_%03d.json" % i)).read_text(encoding="utf-8"))
        assert validate_graph(wf, NODE_SPECS)[0] is None
        assert [n for n in wf.values() if n["class_type"] == "LoadImage"][0]["inputs"]["image"] == \
            "bt_t_f000001_v%03d.png" % i
        up = load(out / ("upload_%03d.png" % i), "RGBA")
        mask = load(out / ("mask_%03d.png" % i), "L") > 127
        assert np.array_equal(up[:54, :, 3] == 0, mask)


def test_inpaint_multicamera_defaults_to_orbit(tmp_path):
    t = generate(tmp_path / "ring", frames=1, cameras=2, width=64, height=36)
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--views", "4", "--dry-run", "--width", "48"]) == 0
    idx = json.loads((t.root / "bullet" / "inpaint" / "index.json").read_text(encoding="utf-8"))
    assert idx["plan_meta"]["mode"] == "orbit" and [v["yaw_deg"] for v in idx["views"]] == [0, 90, 180, 270]
    assert (idx["width"], idx["height"]) == (48, 27)


def test_sv3d_end_to_end(take):
    with FakeComfy() as fake:
        rc = run_cli(["comfy", "sv3d", "--take", str(take.root), "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        prompt = next(iter(fake.prompts.values()))["prompt"]
        cond = [n for n in prompt.values() if n["class_type"] == "SV3D_Conditioning"][0]["inputs"]
        assert (cond["video_frames"], cond["width"], cond["height"]) == (21, 576, 576)
        up = Image.open(io.BytesIO(next(iter(fake.uploads.values()))))
        assert up.size == (576, 576)
    out = take.root / "bullet" / "sv3d"
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx["kind"] == "sv3d" and idx["label"] == "ComfyUI SV3D (generative 360)"
    assert len(idx["views"]) == 21 and idx["dry_run"] is False and idx["matte"] == "take"
    assert idx["sv3d_variant"] == "u" and idx["input_view_index"] == 20 and idx["guidance"] == "triangle"
    assert idx["yaw_direction_verified"] is False
    yaws = [v["yaw_deg"] for v in idx["views"]]
    # sv3d_u: frames 0..19 at 360*(i+1)/21 (increasing), frame 20 = the input view (yaw 0)
    assert yaws[-1] == 0 and all(b > a for a, b in zip(yaws[:-1], yaws[1:-1])) and max(yaws) < 360
    assert abs(yaws[0] - 360 / 21) < 1e-3
    assert {v["pitch_deg"] for v in idx["views"]} == {0.0}  # orbit at the input view's elevation
    for v in idx["views"]:
        assert load(out / v["file"]).shape == (576, 576, 3)
    inp = load(out / "input.png")
    assert inp.shape == (576, 576, 3) and (inp[0, 0] == 255).all() and (inp[-1, -1] == 255).all()
    assert not (inp[288, 288] == 255).all()  # the subject is in the middle


def test_sv3d_p_end_to_end(take, capsys):
    ckpts = ["sd-v1-5-inpainting.ckpt", "sv3d\\sv3d_p.safetensors"]
    with FakeComfy(ckpts=ckpts) as fake:
        rc = run_cli(["comfy", "sv3d", "--take", str(take.root), "--server", fake.url, "--poll", "0.01",
                      "--ckpt", "sv3d_p.safetensors", "--elevation", "10", "--guidance", "linear"])
        assert rc == 0
        prompt = next(iter(fake.prompts.values()))["prompt"]
        classes = {n["class_type"]: n for n in prompt.values()}
        assert classes["ImageOnlyCheckpointLoader"]["inputs"]["ckpt_name"] == "sv3d\\sv3d_p.safetensors"
        assert classes["SV3D_Conditioning"]["inputs"]["elevation"] == 10.0
        assert "VideoLinearCFGGuidance" in classes
    assert "ignores --elevation" not in capsys.readouterr().out
    idx = json.loads((take.root / "bullet" / "sv3d" / "index.json").read_text(encoding="utf-8"))
    assert idx["sv3d_variant"] == "p" and idx["input_view_index"] == 0 and idx["elevation_deg"] == 10.0
    yaws = [v["yaw_deg"] for v in idx["views"]]
    assert yaws[0] == 0 and yaws[1] == 18 and yaws[-1] == 0  # 360/(21-1) steps, last frame = 360
    assert idx["views"][-1]["sv3d_azimuth_deg"] == 360


def test_sv3d_u_elevation_note(take, capsys):
    assert run_cli(["comfy", "sv3d", "--take", str(take.root), "--dry-run", "--elevation", "10"]) == 0
    assert "sv3d_u is not camera-conditioned and ignores --elevation" in capsys.readouterr().out


def test_sv3d_dry_run(take):
    assert run_cli(["comfy", "sv3d", "--take", str(take.root), "--dry-run", "--elevation", "10"]) == 0
    out = take.root / "bullet" / "sv3d"
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx["views"] == [] and idx["dry_run"] is True and idx["server"] is None
    wf = json.loads((out / "workflow.json").read_text(encoding="utf-8"))
    assert validate_graph(wf, NODE_SPECS)[0] is None
    cond = [n for n in wf.values() if n["class_type"] == "SV3D_Conditioning"][0]["inputs"]
    assert cond["elevation"] == 10.0
    assert (out / "input.png").exists() and not list(out.glob("view_*.png"))


def test_same_plan_args_as_exports_and_yaw0_render_is_cam0(tmp_path):
    """Integration: comfy inpaint, export-web and export-unreal agree on the plan for the same args,
    and the yaw-0 render reproduces cam0's image (no splat shift) away from holes."""
    from bt.export_unreal import export_unreal
    from bt.export_web import export_web
    t = generate(tmp_path / "p", frames=12, width=192, height=108)
    kw = dict(freeze=4, orbit_deg=20.0, orbit_seconds=1.0, mode="orbit")
    web = export_web(t, mode=kw["mode"], orbit_deg=kw["orbit_deg"], freeze=kw["freeze"],
                     orbit_seconds=kw["orbit_seconds"], pitch_deg=5.0)
    ue = export_unreal(t, mode=kw["mode"], orbit_deg=kw["orbit_deg"], freeze=kw["freeze"],
                       orbit_seconds=kw["orbit_seconds"], pitch=5.0, stride=4, texture_width=64)
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--dry-run", "--views", "3", "--freeze", "4",
                    "--orbit-deg", "20", "--orbit-seconds", "1", "--mode", "orbit", "--pitch", "5"]) == 0
    idx = json.loads((t.root / "bullet" / "inpaint" / "index.json").read_text())
    wp = [(s["t"], s["capture_frame"], s["yaw_deg"], s["pitch_deg"], s["phase"]) for s in web["plan"]]
    up = [(s["t"], s["source_frame"], s["yaw_deg"], s["pitch_deg"], s["phase"]) for s in ue["plan"]]
    assert wp == up
    for k in ("mode", "orbit_deg", "freeze_frame", "pitch_deg"):
        assert web["plan_meta"][k] == ue["plan_meta"][k] == idx["plan_meta"][k]
    assert web["plan_meta"]["orbit_frames"] == idx["plan_meta"]["orbit_frames"] == 30
    assert [v["yaw_deg"] for v in idx["views"]] == [0.0, 10.0, 20.0]

    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--dry-run", "--yaws=0"]) == 0
    idx = json.loads((t.root / "bullet" / "inpaint" / "index.json").read_text())
    render = load(t.root / "bullet" / "inpaint" / "render_000.png").astype(int)
    mask = load(t.root / "bullet" / "inpaint" / "mask_000.png", "L") > 0
    rgb = t.read_rgb("cam0", idx["frame"]).astype(int)
    from bt.geometry import filter_depth_edges
    d = t.read_depth_m("cam0", idx["frame"])
    edges = dilate(filter_depth_edges(d, 0.04) != d, 2)  # foreground splats bleed over these
    same = np.all(render == rgb, axis=2)[~mask & ~edges]
    # plain nearest-wins splatting gives ~5% here (1 px shift on slanted surfaces); what is left
    # are depth drop-outs (a neighbour's splat fills a pixel that had colour but no depth)
    assert same.size > 2000 and same.mean() > 0.98


def test_inpaint_lama_and_flux_fill_backends(tmp_path):
    """Both --backend lama and --backend flux-fill validate, run against FakeComfy, and record metadata."""
    # Workflow graph validity (including grow_mask_by=0 direct-mask path for LaMa)
    assert validate_graph(lama_inpaint_workflow("in.png", grow_mask_by=4), NODE_SPECS)[0] is None
    wf0 = lama_inpaint_workflow("in.png", grow_mask_by=0)
    assert validate_graph(wf0, NODE_SPECS)[0] is None and "3" not in wf0
    assert validate_graph(flux_fill_workflow("in.png", weight_dtype="fp8_e4m3fn"), NODE_SPECS)[0] is None

    take = generate(tmp_path / "t", frames=6, width=160, height=90)
    with FakeComfy() as fake:
        # LaMa backend live run against FakeComfy
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--backend", "lama",
                      "--yaws=-20,0,20", "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        idx = json.loads((take.root / "bullet" / "inpaint" / "index.json").read_text(encoding="utf-8"))
        assert idx["backend"] == "lama" and idx["ckpt"] == "big-lama.pt"
        assert any(v["ai"] for v in idx["views"])

        # FLUX.1 Fill backend live run against FakeComfy
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--backend", "flux-fill",
                      "--yaws=-20", "--steps", "12", "--flux-guidance", "28.0",
                      "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        idx_f = json.loads((take.root / "bullet" / "inpaint" / "index.json").read_text(encoding="utf-8"))
        assert idx_f["backend"] == "flux-fill" and idx_f["ckpt"] == "flux1-fill-dev.safetensors"
        assert idx_f["views"][0]["ai"] is True

    # Dry-run writes exact backend workflow JSON
    rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--backend", "flux-fill",
                  "--yaws=15", "--dry-run"])
    assert rc == 0
    wf_saved = json.loads((take.root / "bullet" / "inpaint" / "workflow_000.json").read_text(encoding="utf-8"))
    assert wf_saved["1"]["class_type"] == "UNETLoader"
    assert wf_saved["6"]["class_type"] == "FluxGuidance" and wf_saved["6"]["inputs"]["guidance"] == 30.0
    assert wf_saved["10"]["inputs"]["cfg"] == 1.0 and wf_saved["10"]["inputs"]["steps"] == 20


def test_clean_holes_absorbs_flying_pixel_islands():
    h, w = 40, 60
    rgb = np.full((h, w, 3), 120, np.uint8)
    holes = np.zeros((h, w), bool)
    holes[8:32, 15:45] = True  # large disocclusion hole
    # 3x3 (single splat=1 flying pixel) and 3x6 streak floating inside the big hole
    holes[17:20, 27:30] = False
    holes[23:26, 21:27] = False
    _, remaining_on, mask_on = comfy_stage.clean_holes(rgb, holes)
    assert remaining_on[17:20, 27:30].all() and remaining_on[23:26, 21:27].all()
    assert mask_on[17:20, 27:30].all() and mask_on[23:26, 21:27].all()
    # disabling island_erosions keeps them unmasked
    _, remaining_off, _ = comfy_stage.clean_holes(rgb, holes, island_erosions=0)
    assert not remaining_off[18, 28]


def test_auto_backend_and_model_dir_hints(tmp_path):
    # LF line endings from dump_workflows even on Windows
    paths = dump_workflows(tmp_path / "lf")
    for p in paths:
        assert b"\r\n" not in p.read_bytes()

    take = generate(tmp_path / "t", frames=4, width=96, height=54)
    # Default FakeComfy has no 48GB GPU stats -> --backend auto picks lama
    with FakeComfy() as fake:
        c = ComfyClient(fake.url)
        with pytest.raises(ComfyError, match="models/inpaint/"):
            c.check_model("INPAINT_LoadInpaintModel", "model_name", "missing.pt")
        with pytest.raises(ComfyError, match="models/diffusion_models/"):
            c.check_model("UNETLoader", "unet_name", "missing.safetensors")
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--backend", "auto",
                      "--yaws=-20,0,20", "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        idx = json.loads((take.root / "bullet" / "inpaint" / "index.json").read_text(encoding="utf-8"))
        assert idx["backend"] == "lama" and idx["ckpt"] == "big-lama.pt"
        # On a >=20 GB GPU, choose_auto_backend prefers flux-fill when installed
        stats_48g = {"devices": [{"vram_total": 48 * 1024 ** 3}]}
        assert comfy_stage.choose_auto_backend(c, stats_48g) == "flux-fill"

    # Without comfyui-inpaint-nodes, --backend auto falls back to sd15
    with FakeComfy(missing_nodes={"INPAINT_LoadInpaintModel", "INPAINT_ExpandMask", "INPAINT_InpaintWithModel"}) as fake:
        rc = run_cli(["comfy", "inpaint", "--take", str(take.root), "--backend", "auto",
                      "--yaws=-20", "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        idx = json.loads((take.root / "bullet" / "inpaint" / "index.json").read_text(encoding="utf-8"))
        assert idx["backend"] == "sd15"


def test_3d_reconstruct_moge2_triposplat_and_hunyuan3d_mv(tmp_path):
    assert validate_graph(moge_3d_workflow("x.png"), NODE_SPECS)[0] is None
    assert validate_graph(triposplat_3dgs_workflow("x.png", use_bg_removal=True), NODE_SPECS)[0] is None
    assert validate_graph(triposplat_3dgs_workflow("x.png", use_bg_removal=False), NODE_SPECS)[0] is None
    assert validate_graph(hunyuan3d_mv_workflow("f.png", "l.png", "b.png", "r.png"), NODE_SPECS)[0] is None

    take4 = generate(tmp_path / "ring4", frames=2, cameras=4, width=96, height=54)
    with FakeComfy() as fake:
        # MoGe-2 -> GLB + depth/normal PNGs
        rc = run_cli(["comfy", "3d", "--take", str(take4.root), "--model", "moge2",
                      "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        moge_dir = take4.root / "bullet" / "3d_moge2"
        assert (moge_dir / "mesh.glb").is_file()
        assert (moge_dir / "depth.png").is_file() and (moge_dir / "normal.png").is_file()

        # TripoSplat -> 3DGS .ply + 360 orbit views + viewer-compatible index.json
        rc = run_cli(["comfy", "3d", "--take", str(take4.root), "--model", "triposplat",
                      "--views", "6", "--render-size", "128", "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        ts_dir = take4.root / "bullet" / "3d_triposplat"
        assert (ts_dir / "splat.ply").is_file()
        ts_idx = json.loads((ts_dir / "index.json").read_text(encoding="utf-8"))
        assert len(ts_idx["views"]) == 6 and (ts_dir / "view_005.png").is_file()

        # Hunyuan3D 2.0 MV -> uploads all 4 ring cameras and writes mesh.glb
        rc = run_cli(["comfy", "3d", "--take", str(take4.root), "--model", "hunyuan3d-mv",
                      "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        hy_dir = take4.root / "bullet" / "3d_hunyuan3d_mv"
        assert (hy_dir / "mesh.glb").is_file()
        for slot in ("front", "left", "back", "right"):
            assert (hy_dir / ("input_%s.png" % slot)).is_file()


def test_shell_region_and_default_shell_depth():
    # Fallback when no valid depth exists
    empty = np.zeros((20, 30), np.float32)
    assert comfy_stage.default_shell_depth(empty) == comfy_stage.SHELL_FALLBACK_M
    # 1.5 x p95 of valid depth
    d = np.full((30, 40), 4.0, np.float32)
    d[:8, :] = 0.0  # sky band touching top border -> kept whole by shell_region
    d[18:20, 15:17] = 0.0  # 2x2 sensor dropout on real surface -> dropped from shell
    d[25, 30] = np.nan  # 1x1 NaN dropout -> dropped from shell
    assert abs(comfy_stage.default_shell_depth(d) - 6.0) < 1e-4
    reg = comfy_stage.shell_region(d)
    assert reg[:8, :].all()  # sky band preserved all the way to border
    assert not reg[18:20, 15:17].any() and not reg[25, 30]  # sensor dropouts excluded


def test_coverage_mask_and_classify_holes(tmp_path):
    from bt.geometry import orbit_from_reference
    t1 = generate(tmp_path / "c1", frames=1, cameras=1, width=96, height=54)
    cam = t1.cameras[0]
    cov0 = comfy_stage.coverage_mask([cam], [12.0], cam.pose, cam.fx, cam.fy, cam.cx, cam.cy, 96, 54)
    assert cov0.all()
    pose30 = orbit_from_reference(cam.pose, t1.pivot, 30.0, 0.0)
    cov30 = comfy_stage.coverage_mask([cam], [12.0], pose30, cam.fx, cam.fy, cam.cx, cam.cy, 96, 54)
    assert 0.3 < cov30.mean() < 0.95  # orbited view leaves an out-of-FOV strip

    # classify_holes: disocclusion inside coverage vs out-of-FOV strip
    h, w = 40, 60
    rgb = np.full((h, w, 3), 140, np.uint8)
    holes = np.zeros((h, w), bool)
    holes[12:26, 22:34] = True  # disocclusion inside coverage
    holes[:, :10] = True  # out-of-FOV strip on left
    rgb[holes] = 0
    cov = np.ones((h, w), bool)
    cov[:, :10] = False

    base_f, mask_f, ai_f, out_f = comfy_stage.classify_holes(rgb, holes, cov, outside="fill")
    assert ai_f[18, 28] and not ai_f[18, 4] and out_f[18, 4]
    assert not mask_f[18, 4] and (base_f[18, 4] > 120).all()  # diffused smoothly, not black

    base_k, mask_k, ai_k, out_k = comfy_stage.classify_holes(rgb, holes, cov, outside="keep")
    assert not mask_k[18, 4] and (base_k[18, 4] == 0).all() and out_k[18, 4]

    _, mask_a, ai_a, out_a = comfy_stage.classify_holes(rgb, holes, cov, outside="ai")
    assert ai_a[18, 28] and ai_a[18, 4] and mask_a[18, 4] and out_a[18, 4]

    with pytest.raises(comfy_stage.UsageError):
        comfy_stage.classify_holes(rgb, holes, cov, outside="bogus")


def test_inpaint_scene_far_shell_halo_fix_and_short_shell_depth(tmp_path):
    from bt.geometry import filter_depth_edges, orbit_from_reference
    t = generate(tmp_path / "sh", frames=2, width=192, height=108)
    cam = t.cameras[0]
    rgb_gt = t.read_rgb("cam0", 1)
    d = t.read_depth_m("cam0", 1)
    edges = dilate(filter_depth_edges(d, 0.04) != d, 2)

    # Default shell at yaw=0: sky drawn with real colour, 1 px halo reclaimed cleanly
    sc = comfy_stage.InpaintScene(t, 1)
    rgb, _, holes, shell_px = sc.render(cam.pose, cam, 192, 108)
    assert shell_px.mean() > 0.12
    same = np.all(rgb == rgb_gt, axis=2)[~holes & ~edges]
    assert same.mean() > 0.99

    # Even with a very short --shell-depth (0.5 m, closer than every real surface), real geometry wins
    sc_short = comfy_stage.InpaintScene(t, 1, shell_depth=0.5, island_erosions=0, edge_jump=0.0)
    rgb_s, _, _, shell_s = sc_short.render(cam.pose, cam, 192, 108)
    valid_inner = (d > 0) & ~edges
    assert not shell_s[valid_inner].any()
    assert np.all(rgb_s == rgb_gt, axis=2)[valid_inner].mean() > 0.99
    # Also on an orbited view where the 0.5 m shell sweeps across real geometry: real still wins
    pose20 = orbit_from_reference(cam.pose, t.pivot, 20.0, 0.0)
    sc_noshell = comfy_stage.InpaintScene(t, 1, draw_shell=False, island_erosions=0, edge_jump=0.0)
    rgb_r, _, holes_r, _ = sc_noshell.render(pose20, cam, 192, 108)
    rgb_s20, _, _, shell_s20 = sc_short.render(pose20, cam, 192, 108)
    real_core20 = erode(~holes_r, 1)
    assert not shell_s20[real_core20].any()
    assert np.array_equal(rgb_s20[real_core20], rgb_r[real_core20])


def test_inpaint_cli_mask_policy_options(tmp_path, capsys):
    t = generate(tmp_path / "pol", frames=2, width=128, height=72)
    out = t.root / "bullet" / "inpaint"

    # Default: shell ON, outside=fill
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--yaws=-30,0,30", "--dry-run"]) == 0
    idx_fill = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx_fill["mask_policy"]["outside"] == "fill" and idx_fill["mask_policy"]["shell"] is True
    assert idx_fill["views"][1]["mask_frac"] < 0.01  # yaw=0 has sky on shell, almost no AI mask
    assert idx_fill["views"][1]["shell_frac"] > 0.1
    assert idx_fill["views"][0]["outside_frac"] > 0.03

    # --outside ai expands mask to include out-of-FOV strips
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--yaws=-30,0,30", "--outside", "ai", "--dry-run"]) == 0
    idx_ai = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx_ai["views"][0]["mask_frac"] > idx_fill["views"][0]["mask_frac"] + 0.02

    # --outside keep leaves outside holes black in render_000.png
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--yaws=-30", "--outside", "keep", "--dry-run"]) == 0
    r_keep = load(out / "render_000.png")
    assert (r_keep.sum(axis=2) == 0).mean() > 0.02

    # --no-shell turns off far shell -> sky becomes holes again
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--yaws=0", "--no-shell", "--dry-run"]) == 0
    idx_noshell = json.loads((out / "index.json").read_text(encoding="utf-8"))
    assert idx_noshell["mask_policy"]["shell"] is False and idx_noshell["views"][0]["shell_frac"] == 0.0
    assert idx_noshell["views"][0]["mask_frac"] > 0.1

    # Invalid --shell-depth fails cleanly
    assert run_cli(["comfy", "inpaint", "--take", str(t.root), "--yaws=0", "--shell-depth", "0", "--dry-run"]) == 2
    assert "--shell-depth must be > 0" in capsys.readouterr().err


def test_triposplat_empty_mask_guard_and_auto_fallback(tmp_path, capsys, monkeypatch):
    # 1. All-zero depth + empty mask with --bg-removal matte -> clean UsageError before server call
    t_empty = generate(tmp_path / "z0", frames=2, width=64, height=36)
    for f in range(2):
        Image.fromarray(np.zeros((36, 64), np.uint16)).save(t_empty.root / "cam0" / ("%06d_depth.png" % f))
        Image.fromarray(np.zeros((36, 64), np.uint8)).save(t_empty.root / "cam0" / ("%06d_mask.png" % f))
    assert run_cli(["comfy", "3d", "--take", str(t_empty.root), "--model", "triposplat",
                    "--bg-removal", "matte", "--dry-run"]) == 2
    assert "subject mask is empty" in capsys.readouterr().err

    # 2. --bg-removal auto retries with take depth matte when BiRefNet yields an empty mask
    t_ok = generate(tmp_path / "ok", frames=2, width=64, height=36)
    orig_run_outputs = ComfyClient.run_outputs
    calls = []

    def fake_run_outputs(self, workflow, timeout_s=1200.0):
        has_bg = any(n.get("class_type") == "RemoveBackground" for n in workflow.values())
        calls.append(has_bg)
        if has_bg:
            raise ComfyError("TripoSplatPreprocessImage: mask is empty (no foreground pixels).")
        return orig_run_outputs(self, workflow, timeout_s=timeout_s)

    monkeypatch.setattr(ComfyClient, "run_outputs", fake_run_outputs)
    with FakeComfy() as fake:
        rc = run_cli(["comfy", "3d", "--take", str(t_ok.root), "--model", "triposplat",
                      "--bg-removal", "auto", "--views", "4", "--render-size", "64",
                      "--server", fake.url, "--poll", "0.01"])
        assert rc == 0
        assert calls == [True, False]  # first BiRefNet, then automatic depth-matte retry
        assert (t_ok.root / "bullet" / "3d_triposplat" / "splat.ply").is_file()
        # Explicit --bg-removal birefnet fails cleanly with actionable hint
        rc2 = run_cli(["comfy", "3d", "--take", str(t_ok.root), "--model", "triposplat",
                       "--bg-removal", "birefnet", "--server", fake.url, "--poll", "0.01"])
        assert rc2 == 2
        assert "--bg-removal matte" in capsys.readouterr().err


def test_hunyuan3d_mv_azimuth_slot_assignment(tmp_path):
    from bt.bundle import CameraInfo
    from bt.geometry import orbit_pose
    pivot = np.array([0.0, 1.0, 0.0])
    # Shuffled physical camera order: cam0=front(0), cam1=back(180), cam2=right(270), cam3=left(90)
    cams = [
        CameraInfo("cam0", 64, 36, 50, 50, 32, 18, orbit_pose(pivot, 3.0, 0.0, 0.0).tolist()),
        CameraInfo("cam1", 64, 36, 50, 50, 32, 18, orbit_pose(pivot, 3.0, 180.0, 0.0).tolist()),
        CameraInfo("cam2", 64, 36, 50, 50, 32, 18, orbit_pose(pivot, 3.0, 270.0, 0.0).tolist()),
        CameraInfo("cam3", 64, 36, 50, 50, 32, 18, orbit_pose(pivot, 3.0, 90.0, 0.0).tolist()),
    ]
    slots = comfy_stage.assign_multiview_slots(cams, pivot)
    assert {k: v.id for k, v in slots.items()} == {
        "front": "cam0", "left": "cam3", "back": "cam1", "right": "cam2",
    }
    # 2 opposing cameras (0 and 180) map to front + back (not front + left!)
    slots2 = comfy_stage.assign_multiview_slots([cams[0], cams[1]], pivot)
    assert {k: v.id for k, v in slots2.items()} == {"front": "cam0", "back": "cam1"}
    # Changing front_cam_id rotates all slots cleanly
    slots_rot = comfy_stage.assign_multiview_slots(cams, pivot, front_cam_id="cam3")
    assert {k: v.id for k, v in slots_rot.items()} == {
        "front": "cam3", "left": "cam1", "back": "cam2", "right": "cam0",
    }
    # CLI dry-run records camera_slots in index.json
    t4 = generate(tmp_path / "r4", frames=2, cameras=4, width=64, height=36)
    assert run_cli(["comfy", "3d", "--take", str(t4.root), "--model", "hunyuan3d-mv", "--dry-run"]) == 0
    idx = json.loads((t4.root / "bullet" / "3d_hunyuan3d_mv" / "index.json").read_text(encoding="utf-8"))
    assert set(idx["camera_slots"]) == {"front", "left", "back", "right"}
    # Explicit invalid --cam raises UsageError instead of silently falling back (M6)
    assert run_cli(["comfy", "3d", "--take", str(t4.root), "--model", "hunyuan3d-mv", "--cam", "cam99", "--dry-run"]) == 2
