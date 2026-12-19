import json
import numpy as np
import pytest

from bt.__main__ import main
from bt.fusion import integrate, surface
from bt.bundle import CameraInfo
from bt.gltf import accessor_array, read_glb
from bt.mock_capture import generate


def plane(color, z=1.01):
    c = CameraInfo("cam0", 24, 24, 30, 30, 11.5, 11.5, np.eye(4).tolist())
    return c, c.pose, np.full((24,24), z), np.full((24,24,3), color, np.uint8)


def reconstruct(views, n):
    return surface(*integrate(views, n, .04), .04)


def test_duplicate_camera_color_and_orientation():
    black = plane(0)
    single, _ = reconstruct([black], 1)
    merged, generated = reconstruct([black, plane(255)], 2)
    assert generated == 0
    for key in ("positions", "indices"):
        np.testing.assert_array_equal(single[key], merged[key])
    np.testing.assert_allclose(merged["colors"], .21404114, atol=1e-6)
    a, b, c = merged["positions"][merged["indices"]].transpose(1,0,2)
    assert np.all(np.cross(b-a, c-a)[:,2] < 0)
    np.testing.assert_allclose(a[:, 2], 1.01, atol=1e-6)


def test_ai_cannot_replace_observed_surface_or_fill_free_space():
    src = plane(100)
    real, _ = reconstruct([src], 1)
    mixed, generated = reconstruct([src, plane(5,.6), plane(20,1.02)], 1)
    assert generated == 0
    for key in real:
        np.testing.assert_array_equal(real[key], mixed[key])


def test_hole_fill_preserves_all_real_vertices():
    src = plane(100)
    src[2][:, 12:] = 0
    real, _ = reconstruct([src], 1)
    mixed, generated = reconstruct([src, plane(0)], 1)
    assert generated > 0
    assert set(map(tuple, real["positions"])) <= set(map(tuple, mixed["positions"]))


def test_empty():
    with pytest.raises(ValueError, match="no surface"):
        reconstruct([plane(0,0)], 1)


def test_glb_roundtrip(tmp_path):
    generate(tmp_path, frames=2, cameras=4, width=128, height=72)
    args = ["fuse", "--take", str(tmp_path), "--freeze", "1", "--matte-only", "--voxel", ".05"]
    assert main(args) == 0
    path = tmp_path / "fusion/000001.glb"
    doc, binary = read_glb(path)
    prim, = doc["meshes"][0]["primitives"]
    report = json.loads(path.with_suffix(".json").read_text())
    assert report["shared_measured_nodes"] > 0
    assert len(accessor_array(doc,binary,prim["attributes"]["COLOR_0"])) == report["vertices"]
    assert accessor_array(doc,binary,prim["indices"]).max() < report["vertices"]
    with pytest.raises(ValueError):
        main(args + ["--frame", "2"])
