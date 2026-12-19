import json
from pathlib import Path
import pytest
from PIL import Image

from bt.__main__ import main
from bt.gltf import read_glb
from bt.mock_capture import generate
from bt.render_fusion import prepare, validate_frames


@pytest.mark.parametrize("cams,mode", [(1,"sweep"), (4,"orbit")])
def test_fused_manifest(tmp_path, cams, mode):
    generate(tmp_path, frames=3, fps=15, cameras=cams, width=128, height=72)
    assert main(["fuse","--take",str(tmp_path),"--voxel",".05","--matte-only"]) == 0
    mesh = tmp_path / "fusion/000001.glb"
    out = tmp_path / "renders"
    m = prepare(tmp_path, mesh, out)
    assert len(m["frames"]) == 1
    assert len(m["plan"]) == 45
    assert m["plan_meta"]["mode"] == mode
    assert all(s["phase"] == "freeze" and s["capture_frame"] == 1 for s in m["plan"])
    assert m["plan"][-1]["yaw_deg"] == (360 if cams > 1 else 0)
    doc, _ = read_glb(out / "Fused.glb")
    assert {"NORMAL","COLOR_0"} <= set(doc["meshes"][0]["primitives"][0]["attributes"])
    with pytest.raises(FileExistsError):
        prepare(tmp_path, mesh, out)
    report = mesh.with_suffix(".json")
    report.write_text(json.dumps(dict(json.loads(report.read_text()), cameras=99)))
    with pytest.raises(ValueError, match="match"):
        prepare(tmp_path, mesh, tmp_path / "other")


def test_mrq_integrity(tmp_path):
    (tmp_path / "png").mkdir()
    with pytest.raises(RuntimeError, match="incomplete"):
        validate_frames(tmp_path, 1)
    im = Image.new("RGB", (1280,720))
    path = tmp_path / "png/Fusion.0000.png"
    im.save(path)
    with pytest.raises(RuntimeError, match="blank"):
        validate_frames(tmp_path, 1)
    im.putpixel((20,20),(240,50,80))
    im.save(path)
    assert validate_frames(tmp_path, 1) == [path]
