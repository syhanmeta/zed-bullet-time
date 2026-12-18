"""Tests for bt.export_video (bullet-time MP4/GIF/WebP exporter)."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bt.__main__ import main as cli_main
from bt.export_video import (
    VideoExportError,
    apply_boomerang,
    export_frames_dir_video,
    export_take_video,
    write_video,
)
from bt.mock_capture import generate


@pytest.fixture(scope="module")
def sample_take(tmp_path_factory):
    root = tmp_path_factory.mktemp("vid") / "t"
    t = generate(root, frames=6, width=96, height=54)
    # Seed fake bullet/inpaint views so --source inpaint, --compare, and --use-ai can be tested
    inp = root / "bullet" / "inpaint"
    inp.mkdir(parents=True, exist_ok=True)
    views = []
    for i, yaw in enumerate((-30.0, 0.0, 30.0)):
        raw = np.full((54, 96, 3), 40 + i * 30, dtype=np.uint8)
        ai = np.full((54, 96, 3), 120 + i * 40, dtype=np.uint8)
        Image.fromarray(raw, "RGB").save(inp / ("render_%03d.png" % i))
        Image.fromarray(ai, "RGB").save(inp / ("view_%03d.png" % i))
        views.append({"file": "view_%03d.png" % i, "render": "render_%03d.png" % i,
                      "yaw_deg": yaw, "pitch_deg": 0.0})
    (inp / "index.json").write_text(json.dumps({"kind": "inpaint", "frame": 3, "views": views}), encoding="utf-8")
    return t


def test_apply_boomerang():
    seq = [np.full((4, 4, 3), i, np.uint8) for i in range(4)]
    loop = apply_boomerang(seq)
    assert [int(a[0, 0, 0]) for a in loop] == [0, 1, 2, 3, 2, 1]
    assert len(apply_boomerang(seq[:2])) == 2


def test_pointcloud_and_use_ai_gif(sample_take, tmp_path):
    out_pc = tmp_path / "pc.gif"
    res = export_take_video(sample_take, out_pc, source="pointcloud", width=64, orbit_seconds=0.4, fps=10)
    assert res["format"] == "gif" and res["width"] == 64 and res["frame_count"] >= 6
    with Image.open(out_pc) as im:
        assert im.format == "GIF" and im.n_frames == res["frame_count"] and im.size == (64, 36)

    out_ai = tmp_path / "ai.webp"
    res_ai = export_take_video(sample_take, out_ai, source="pointcloud", use_ai=True,
                               width=64, orbit_seconds=0.4, fps=10)
    assert res_ai["format"] == "webp" and res_ai["bytes"] > 100
    with Image.open(out_ai) as im:
        assert im.n_frames == res_ai["frame_count"]


def test_inpaint_compare_boomerang_gif(sample_take, tmp_path):
    out = tmp_path / "cmp.gif"
    rc = cli_main(["export-video", "--take", str(sample_take.root), "--source", "inpaint",
                   "--boomerang", "--compare", "--fps", "6", "--out", str(out)])
    assert rc == 0 and out.is_file()
    with Image.open(out) as im:
        # 3 views boomerang -> 4 frames; side-by-side 96 + 2px divider + 96 = 194 px wide
        assert im.n_frames == 4
        assert im.size == (194, 54)


def test_frames_dir_natural_order_and_errors(tmp_path, capsys):
    seq_dir = tmp_path / "mrq"
    seq_dir.mkdir()
    for idx in (1, 2, 10):
        Image.fromarray(np.full((24, 32, 3), idx * 20, np.uint8), "RGB").save(seq_dir / ("f.%d.png" % idx))
    out = tmp_path / "mrq.gif"
    res = export_frames_dir_video(seq_dir, out, fps=10, boomerang=False)
    assert res["frame_count"] == 3 and out.is_file()

    # Missing ffmpeg gives a clean actionable error instead of a traceback
    with pytest.raises(VideoExportError, match="ffmpeg is not on PATH"):
        write_video([np.zeros((16, 16, 3), np.uint8)], tmp_path / "no_ff.mp4", ffmpeg_bin="")

    # CLI missing --out for --frames-dir returns exit code 2 cleanly
    assert cli_main(["export-video", "--frames-dir", str(seq_dir)]) == 2
    assert "--out is required" in capsys.readouterr().err


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed on PATH")
def test_mp4_encoding_with_real_ffmpeg(sample_take, tmp_path):
    # Odd width (95 -> padded to 96) verifies even-dimension H.264 padding
    out = tmp_path / "odd.mp4"
    res = export_take_video(sample_take, out, source="inpaint", width=95, boomerang=True, fps=8)
    assert res["format"] == "mp4" and res["width"] == 96 and res["height"] % 2 == 0
    assert res["bytes"] > 1000
    assert out.read_bytes()[4:8] == b"ftyp"
