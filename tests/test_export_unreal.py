"""Tests for the Unreal path: GLB writer, world->UE mapping, export, editor script (faked)."""
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import py_compile
import runpy
import struct
import sys

import numpy as np
import pytest
from PIL import Image

from bt import geometry as G
from bt import gltf
from bt.export_unreal import (UE_FROM_GLTF, camera_to_ue, export_unreal, select_frames, vertex_normals,
                              world_to_ue)
from bt.mock_capture import SKELETON_NAMES, generate
from bt.timeline import bullet_time_plan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "unreal", "import_bullet_time.py")


# ------------------------------------------------------------ GLB checks
COMPONENT_DTYPES = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
MAG_FILTERS = {9728, 9729}
MIN_FILTERS = {9728, 9729, 9984, 9985, 9986, 9987}
WRAPS = {33071, 33648, 10497}
ATTRIBUTE_SPEC = {"POSITION": ({5126}, "VEC3"), "NORMAL": ({5126}, "VEC3"), "TEXCOORD_0": ({5126, 5121, 5123}, "VEC2")}


def _idx(doc, key, i):
    assert isinstance(i, int) and 0 <= i < len(doc.get(key, [])), "%s[%r] out of range" % (key, i)
    return doc[key][i]


def validate_glb(path):
    """Strict glTF 2.0 / GLB validation (spec 4.4 GLB, 3.6 buffers, 3.7 meshes, 3.9 materials).

    Checks container framing and padding, every index reference, accessor alignment and
    bounds, exact POSITION min/max, unit NORMALs, index range / restart values, sampler
    enums, embedded PNG images, extension declarations, and that nothing is left unused.
    Returns (doc, bin).
    """
    raw = Path(path).read_bytes()
    assert len(raw) >= 20 and len(raw) % 4 == 0
    magic, version, length = struct.unpack_from("<III", raw, 0)
    assert magic == 0x46546C67 and version == 2 and length == len(raw)
    jlen, jtype = struct.unpack_from("<II", raw, 12)
    assert jtype == 0x4E4F534A and jlen % 4 == 0 and 20 + jlen <= length
    jbytes = raw[20:20 + jlen]
    assert not jbytes.startswith(b"\xef\xbb\xbf")  # no BOM
    stripped = jbytes.rstrip(b" ")
    assert set(jbytes[len(stripped):]) <= {0x20} and len(jbytes) - len(stripped) < 4  # space padding
    doc = json.loads(stripped.decode("utf-8"))
    binary = b""
    off = 20 + jlen
    if off < length:
        blen, btype = struct.unpack_from("<II", raw, off)
        assert btype == 0x004E4942 and blen % 4 == 0 and off + 8 + blen == length  # exactly 2 chunks
        binary = raw[off + 8:off + 8 + blen]
    rdoc, rbin = gltf.read_glb(path)
    assert rdoc == doc and rbin == binary

    assert doc["asset"]["version"] == "2.0"
    used = set(doc.get("extensionsUsed", []))
    assert set(doc.get("extensionsRequired", [])) <= used
    bufs = doc.get("buffers", [])
    assert len(bufs) == (1 if binary else 0)
    if bufs:
        assert "uri" not in bufs[0] and 0 <= len(binary) - bufs[0]["byteLength"] < 4
        assert set(binary[bufs[0]["byteLength"]:]) <= {0}  # zero padding
    scene = _idx(doc, "scenes", doc.get("scene", 0))
    for ni in scene.get("nodes", []):
        node = _idx(doc, "nodes", ni)
        assert not any(k in node for k in ("matrix", "translation", "rotation", "scale"))  # world-space data
        if "mesh" in node:
            _idx(doc, "meshes", node["mesh"])

    seen = {k: set() for k in ("accessors", "bufferViews", "materials", "textures", "images", "samplers")}

    def view_of(acc_or_img, purpose):
        vi = acc_or_img["bufferView"]
        view = _idx(doc, "bufferViews", vi)
        seen["bufferViews"].add(vi)
        assert view["buffer"] == 0 and view["byteLength"] >= 1 and "byteStride" not in view
        vo = view.get("byteOffset", 0)
        assert vo % 4 == 0 and vo + view["byteLength"] <= bufs[0]["byteLength"]
        want_target = {"vertex": 34962, "index": 34963, "image": None}[purpose]
        assert view.get("target") == want_target, (purpose, view)
        return view

    def accessor(ai, purpose, ctypes, atype):
        acc = _idx(doc, "accessors", ai)
        seen["accessors"].add(ai)
        assert acc["componentType"] in ctypes and acc["type"] == atype and acc["count"] >= 1
        view = view_of(acc, purpose)
        csize = gltf.COMPONENT_SIZE[acc["componentType"]]
        ncomp = gltf.TYPE_COUNT[atype]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        assert acc.get("byteOffset", 0) % csize == 0 and start % csize == 0
        assert acc.get("byteOffset", 0) + acc["count"] * ncomp * csize <= view["byteLength"]
        data = np.frombuffer(binary, COMPONENT_DTYPES[acc["componentType"]], acc["count"] * ncomp, start)
        data = data.reshape(acc["count"], ncomp)
        assert np.all(np.isfinite(data.astype(np.float64)))
        for key in ("min", "max"):
            if key in acc:
                assert len(acc[key]) == ncomp
        if "min" in acc or "max" in acc:  # must be exact (validator: ACCESSOR_MIN/MAX_MISMATCH)
            assert acc["min"] == [float(v) for v in data.min(0)] and acc["max"] == [float(v) for v in data.max(0)]
        return acc, data

    for mesh in doc.get("meshes", []):
        assert mesh["primitives"]
        for prim in mesh["primitives"]:
            assert prim.get("mode", 4) == 4
            attrs = prim["attributes"]
            assert set(attrs) <= set(ATTRIBUTE_SPEC) and "POSITION" in attrs
            counts = set()
            arrays = {}
            for name, ai in attrs.items():
                ctypes, atype = ATTRIBUTE_SPEC[name]
                acc, data = accessor(ai, "vertex", ctypes, atype)
                counts.add(acc["count"])
                arrays[name] = data
                if name == "POSITION":
                    assert "min" in acc and "max" in acc  # mandatory for POSITION
                if name == "NORMAL":
                    assert np.allclose(np.linalg.norm(data.astype(np.float64), axis=1), 1.0, atol=1e-3)
            assert len(counts) == 1
            nverts = counts.pop()
            acc, idx = accessor(prim["indices"], "index", {5121, 5123, 5125}, "SCALAR")
            assert acc["count"] % 3 == 0
            restart = {5121: 0xFF, 5123: 0xFFFF, 5125: 0xFFFFFFFF}[acc["componentType"]]
            assert int(idx.max()) < nverts and not np.any(idx == restart)
            mi = prim["material"]
            mat = _idx(doc, "materials", mi)
            seen["materials"].add(mi)
            assert set(mat.get("extensions", {})) <= used
            assert mat.get("doubleSided", False) is False and "KHR_materials_unlit" in mat["extensions"]
            pbr = mat["pbrMetallicRoughness"]
            assert 0 <= pbr.get("metallicFactor", 1) <= 1 and 0 <= pbr.get("roughnessFactor", 1) <= 1
            assert pbr["metallicFactor"] == 0 and pbr["roughnessFactor"] == 1
            if "baseColorTexture" in pbr:
                info = pbr["baseColorTexture"]
                assert "TEXCOORD_%d" % info.get("texCoord", 0) in attrs
                uv = arrays["TEXCOORD_0"]
                assert np.all((uv >= 0) & (uv <= 1))  # whole image, CLAMP_TO_EDGE
                ti = info["index"]
                tex = _idx(doc, "textures", ti)
                seen["textures"].add(ti)
                si = tex["sampler"]
                smp = _idx(doc, "samplers", si)
                seen["samplers"].add(si)
                assert smp.get("magFilter", 9729) in MAG_FILTERS and smp.get("minFilter", 9729) in MIN_FILTERS
                assert smp.get("wrapS", 10497) in WRAPS and smp.get("wrapT", 10497) in WRAPS
                assert smp == {"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071}
                ii = tex["source"]
                img = _idx(doc, "images", ii)
                seen["images"].add(ii)
                assert img["mimeType"] == "image/png" and "uri" not in img
                iv = view_of(img, "image")
                png = binary[iv.get("byteOffset", 0):iv.get("byteOffset", 0) + iv["byteLength"]]
                assert png[:8] == b"\x89PNG\r\n\x1a\n"
                with Image.open(io.BytesIO(png)) as im:
                    im.load()
                    assert im.mode == "RGB" and im.width > 0
    for key, ids in seen.items():  # nothing dangling / unused
        assert ids == set(range(len(doc.get(key, [])))), key
    if "meshes" in doc:
        assert "KHR_materials_unlit" in used and "KHR_materials_unlit" not in doc.get("extensionsRequired", [])
        assert doc["scenes"][doc["scene"]]["nodes"] == [0] and doc["nodes"][0]["mesh"] == 0
        for key in ("materials", "images"):  # UE creates one asset per name in the same folder
            names = [x["name"] for x in doc.get(key, [])]
            assert len(names) == len(set(names)), key
    return doc, binary


def _png(w=8, h=4):
    buf = io.BytesIO()
    Image.fromarray(np.random.default_rng(0).integers(0, 255, (h, w, 3), dtype=np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def _prims(rng):
    pos = rng.normal(size=(7, 3)).astype(np.float32)
    nrm = rng.normal(size=(7, 3))
    nrm = (nrm / np.linalg.norm(nrm, axis=1, keepdims=True)).astype(np.float32)
    return pos, nrm, [
        {"name": "cam0", "positions": pos, "indices": np.array([[0, 1, 2], [2, 3, 4], [4, 5, 6]], np.uint32),
         "uvs": rng.random((7, 2)).astype(np.float32), "texture_png": _png(), "normals": nrm},
        {"name": "cam1", "positions": pos[:3] + 1, "indices": np.array([[0, 1, 2]], np.uint32),
         "uvs": None, "texture_png": None},
        {"name": "empty", "positions": np.zeros((0, 3), np.float32), "indices": np.zeros((0, 3), np.uint32),
         "uvs": None, "texture_png": None},
    ]


def test_write_glb_structure(tmp_path):
    pos, nrm, prims = _prims(np.random.default_rng(3))
    size = gltf.write_glb(tmp_path / "a.glb", prims)
    assert size == os.path.getsize(tmp_path / "a.glb")
    doc, binary = validate_glb(tmp_path / "a.glb")
    assert len(doc["meshes"][0]["primitives"]) == 2 and len(doc["materials"]) == 2
    p0 = doc["meshes"][0]["primitives"][0]["attributes"]
    assert np.array_equal(gltf.accessor_array(doc, binary, p0["POSITION"]), pos)
    assert np.array_equal(gltf.accessor_array(doc, binary, p0["NORMAL"]), nrm)
    assert "NORMAL" not in doc["meshes"][0]["primitives"][1]["attributes"]
    with pytest.raises(ValueError):
        gltf.write_glb(tmp_path / "b.glb", [{"positions": pos, "indices": np.array([[0, 1, 9]]), "uvs": None,
                                             "texture_png": None}])
    with pytest.raises(ValueError):  # normals must match the vertex count
        gltf.write_glb(tmp_path / "c.glb", [{"positions": pos, "indices": np.array([[0, 1, 2]]), "uvs": None,
                                             "texture_png": None, "normals": nrm[:3]}])


def test_write_glb_empty(tmp_path):
    gltf.write_glb(tmp_path / "e.glb", [])
    doc, binary = validate_glb(tmp_path / "e.glb")
    assert doc["scenes"] == [{}] and binary == b""


def _glb(doc, binary):
    """Correctly framed GLB bytes for a (possibly broken) doc + BIN payload."""
    js = bytearray(json.dumps(doc).encode("utf-8"))
    while len(js) % 4:
        js += b" "
    chunks = struct.pack("<II", len(js), gltf.CHUNK_JSON) + bytes(js)
    if binary:
        chunks += struct.pack("<II", len(binary), gltf.CHUNK_BIN) + bytes(binary)
    return struct.pack("<III", gltf.GLB_MAGIC, 2, 12 + len(chunks)) + chunks


def test_validator_is_strict(tmp_path):
    """The validator must reject typical spec violations (so passing it means something)."""
    _, _, prims = _prims(np.random.default_rng(4))
    good = tmp_path / "good.glb"
    gltf.write_glb(good, prims)
    validate_glb(good)
    reframed = tmp_path / "reframed.glb"
    reframed.write_bytes(_glb(*gltf.read_glb(good)))
    validate_glb(reframed)  # the re-framing helper itself produces valid files

    def prim0(d):
        return d["meshes"][0]["primitives"][0]

    def bump_min(d, b):
        d["accessors"][prim0(d)["attributes"]["POSITION"]]["min"][0] -= 0.5
        return _glb(d, b)

    def misalign(d, b):
        d["bufferViews"][0]["byteOffset"] += 2
        return _glb(d, b)

    def drop_index_target(d, b):
        d["bufferViews"][d["accessors"][prim0(d)["indices"]]["bufferView"]].pop("target")
        return _glb(d, b)

    def unlit_required(d, b):
        d["extensionsRequired"] = ["KHR_materials_unlit"]
        return _glb(d, b)

    def non_unit_normal(d, b):
        acc = d["accessors"][prim0(d)["attributes"]["NORMAL"]]
        off = d["bufferViews"][acc["bufferView"]]["byteOffset"]
        b[off:off + 4] = struct.pack("<f", 3.0)
        return _glb(d, b)

    def index_out_of_range(d, b):
        acc = d["accessors"][prim0(d)["indices"]]
        off = d["bufferViews"][acc["bufferView"]]["byteOffset"]
        b[off:off + 4] = struct.pack("<I", 7)
        return _glb(d, b)

    def null_padded_json(d, b):
        raw = bytearray(_glb(d, b))
        jlen = struct.unpack_from("<I", raw, 12)[0]
        raw[20 + jlen - 1] = 0  # JSON chunk must be padded with spaces
        return raw

    def bad_length(d, b):
        return _glb(d, b) + b"\x00\x00\x00\x00"  # header length != file size

    def unused_sampler(d, b):
        d["samplers"].append({})
        return _glb(d, b)

    edits = (bump_min, misalign, drop_index_target, unlit_required, non_unit_normal, index_out_of_range,
             null_padded_json, bad_length, unused_sampler)
    for edit in edits:
        doc, binary = gltf.read_glb(good)
        bad = tmp_path / (edit.__name__ + ".glb")
        bad.write_bytes(bytes(edit(doc, bytearray(binary))))
        try:
            validate_glb(bad)
        except (AssertionError, ValueError):
            continue
        pytest.fail("validator accepted a GLB with %s" % edit.__name__)


# ------------------------------------------------------------ UE mapping
def frotation_axes(rot):
    """UE FRotationMatrix rows (X forward, Y right, Z up) for an FRotator in degrees."""
    p, y, r = (math.radians(rot[k]) for k in ("pitch", "yaw", "roll"))
    SP, CP, SY, CY, SR, CR = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    X = np.array([CP * CY, CP * SY, SP])
    Y = np.array([SR * SP * CY - CR * SY, SR * SP * SY + CR * CY, -SR * CP])
    Z = np.array([-(CR * SP * CY + SR * SY), CY * SR - CR * SP * SY, CR * CP])
    return X, Y, Z


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def test_world_to_ue_handedness_and_scale():
    assert np.linalg.det(UE_FROM_GLTF) < 0  # RH -> LH
    assert np.allclose(UE_FROM_GLTF @ UE_FROM_GLTF.T, np.eye(3))
    assert np.allclose(world_to_ue([1.0, 2.0, 3.0]), [100.0, 300.0, 200.0])
    assert np.allclose(world_to_ue([0.0, 1.0, 0.0]), [0, 0, 100])  # world up -> UE +Z
    assert world_to_ue(np.zeros((5, 3))).shape == (5, 3)


def _test_poses():
    pivot = np.array([0.3, 0.1, -3.0])
    poses = []
    for az in (0, 37, 90, 145, 180, 225, 300):
        for el in (-40, 0, 25, 70):
            poses.append(G.look_at(G.orbit_eye(pivot, 2.5, az, el), pivot))
    for ang in (15, -60, 120, 179):  # rolled cameras (rotation about the optical axis)
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        T = poses[5].copy()
        T[:3, :3] = T[:3, :3] @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        poses.append(T)
    return poses


def test_camera_to_ue_axes_match_rotator():
    for T in _test_poses():
        ue = camera_to_ue(T)
        X, Y, Z = frotation_axes(ue["rotation"])
        assert np.allclose(X, _unit(world_to_ue(T[:3, 2])), atol=1e-6)  # forward = optical axis
        assert np.allclose(Z, _unit(world_to_ue(-T[:3, 1])), atol=1e-6)  # up = -image down
        assert np.allclose(Y, _unit(world_to_ue(T[:3, 0])), atol=1e-6)  # right = image right
        assert np.allclose(ue["location"], world_to_ue(T[:3, 3]), atol=1e-3)
    # cam0 (world_from_cam = CV_TO_GL) looks down world -Z == UE -Y: yaw -90, level, no roll
    r0 = camera_to_ue(G.CV_TO_GL)["rotation"]
    assert (r0["yaw"], r0["pitch"], r0["roll"]) == (pytest.approx(-90.0), pytest.approx(0.0), pytest.approx(0.0))


def _ue_project(p_ue, cam, fx, fy, cx, cy):
    X, Y, Z = frotation_axes(cam["rotation"])
    d = np.asarray(p_ue, float) - np.asarray(cam["location"], float)
    xf, xr, xu = d @ X, d @ Y, d @ Z
    return cx + fx * xr / xf, cy - fy * xu / xf


def test_ue_camera_sees_unmirrored_image():
    rng = np.random.default_rng(1)
    for T in _test_poses():
        pc = np.column_stack([rng.uniform(-1, 1, 20), rng.uniform(-1, 1, 20), rng.uniform(1, 5, 20)])
        pw = G.transform_points(T, pc)
        u, v, _ = G.project_points(pc, 300.0, 300.0, 160.0, 90.0)
        u2, v2 = _ue_project(world_to_ue(pw), camera_to_ue(T), 300.0, 300.0, 160.0, 90.0)
        assert np.allclose(u, u2, atol=1e-3) and np.allclose(v, v2, atol=1e-3)


# ---------------------------------------------------------------- export
@pytest.fixture(scope="module")
def mock_export(tmp_path_factory):
    root = tmp_path_factory.mktemp("ue") / "m"
    take = generate(root, frames=4, width=96, height=54)
    manifest = export_unreal(take, stride=2)
    return take, manifest, root / "unreal"


def test_export_manifest_and_glbs(mock_export):
    take, m, out = mock_export
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == m
    assert m["format"] == "zed-bullet-time-unreal/1" and m["take"] == "m"
    assert m["content_path"] == "/Game/BulletTime/m" and m["fps"] == 30.0
    plan = bullet_time_plan(4, None, "sweep", 30.0, fps=30.0, orbit_seconds=3.0)
    assert len(m["plan"]) == len(plan) and [p["t"] for p in m["plan"]] == list(range(len(plan)))
    assert [f["capture_frame"] for f in m["frames"]] == [0, 1, 2, 3]
    assert {p["capture_frame"] for p in m["plan"]} <= {f["capture_frame"] for f in m["frames"]}
    assert len(list((out / "frames").glob("*.glb"))) == 4
    for f in m["frames"]:
        doc, _ = validate_glb(out / f["file"])
        assert [p_["name"] for p_ in doc["materials"]] == ["M_cam0"]
    # lens reproduces the capture FOV
    cam0 = take.cameras[0]
    c = m["camera"]
    assert c["horizontal_fov_deg"] == pytest.approx(math.degrees(2 * math.atan(96 / (2 * cam0.fx))), abs=1e-4)
    assert 2 * math.degrees(math.atan(c["sensor_width_mm"] / (2 * c["focal_length_mm"]))) == \
        pytest.approx(c["horizontal_fov_deg"], abs=1e-4)
    assert c["sensor_width_mm"] / c["sensor_height_mm"] == pytest.approx(96 / 54.0, rel=1e-5)
    # cam0 sits at the world origin; pivot maps to UE
    assert np.allclose(m["plan"][0]["camera"]["location"], [0, 0, 0], atol=1e-6)
    assert np.allclose(m["pivot_ue"], world_to_ue(take.pivot))
    assert m["coordinate_mapping"]["scale"] == 100 and m["coordinate_mapping"]["ue_from_gltf"] == UE_FROM_GLTF.tolist()
    # sweep: yaw continuous, symmetric around the freeze
    yaws = [p["camera"]["rotation"]["yaw"] for p in m["plan"]]
    assert max(abs(a - b) for a, b in zip(yaws, yaws[1:])) < 5.0
    assert m["bodies"]["format"] == "MOCK_16" and len(m["bodies"]["frames"]["2"]) == len(SKELETON_NAMES)
    kp = take.read_bodies(2)[0]["keypoints"][0]
    assert np.allclose(m["bodies"]["frames"]["2"][0], world_to_ue(kp), atol=0.01)


def test_export_meshes_line_up_with_ue_camera(mock_export):
    """GLB vertices (via world_to_ue) project through the manifest's UE camera onto their own UVs."""
    take, m, out = mock_export
    entry = m["plan"][0]
    doc, binary = gltf.read_glb(out / ("frames/frame_%06d.glb" % entry["capture_frame"]))
    prim = doc["meshes"][0]["primitives"][0]
    pos = gltf.accessor_array(doc, binary, prim["attributes"]["POSITION"]).astype(np.float64)
    uv = gltf.accessor_array(doc, binary, prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
    c = m["camera"]
    W, H = c["resolution"]
    fx = c["focal_length_mm"] / c["sensor_width_mm"] * W
    fy = c["focal_length_mm"] / c["sensor_height_mm"] * H
    u, v = _ue_project(world_to_ue(pos), entry["camera"], fx, fy, (W - 1) / 2.0, (H - 1) / 2.0)
    assert np.allclose(u, uv[:, 0] * W - 0.5, atol=0.02)
    assert np.allclose(v, uv[:, 1] * H - 0.5, atol=0.02)


def test_export_normals_face_capture_camera_in_ue(mock_export):
    """Exported NORMALs face the capturing camera and agree with the normals UE itself derives.

    UE's GLTFMeshFactory::GenerateFlatNormals computes, after ConvertVec3, N = (C-A) x (B-A)
    for each glTF triangle (A, B, C); our normals mapped by the same Y<->Z swap must agree.
    """
    take, m, out = mock_export
    doc, binary = gltf.read_glb(out / "frames/frame_000002.glb")
    prim = doc["meshes"][0]["primitives"][0]
    pos = gltf.accessor_array(doc, binary, prim["attributes"]["POSITION"]).astype(np.float64)
    nrm = gltf.accessor_array(doc, binary, prim["attributes"]["NORMAL"]).astype(np.float64)
    tri = gltf.accessor_array(doc, binary, prim["indices"]).reshape(-1, 3)
    cam = take.cameras[0].position
    assert np.mean(np.sum(nrm * (cam - pos), axis=1) > 0) > 0.99
    a, b, c = (world_to_ue(pos[tri[:, k]]) for k in range(3))
    ue_flat = np.cross(c - a, b - a)
    ue_ours = world_to_ue(nrm[tri].sum(axis=1))
    assert np.mean(np.sum(ue_flat * ue_ours, axis=1) > 0) > 0.99
    cam_ue = world_to_ue(cam)
    assert np.mean(np.sum(ue_flat * (cam_ue - (a + b + c) / 3.0), axis=1) > 0) > 0.99  # front faces seen by camera


def test_vertex_normals_plane_and_fallback():
    # 2x2 grid on the plane z = -2 facing +Z (towards a camera at the origin), CCW from +Z
    p = np.array([[0, 0, -2], [1, 0, -2], [0, 1, -2], [1, 1, -2], [5, 5, 5]], float)
    f = np.array([[0, 1, 2], [1, 3, 2]])
    n = vertex_normals(p, f, toward=[0, 0, 10])
    assert np.allclose(n[:4], [0, 0, 1]) and n.dtype == np.float32
    assert np.allclose(n[4], _unit(np.array([0, 0, 10]) - p[4]))  # unused vertex -> faces the camera
    assert np.allclose(vertex_normals(p[:1], np.zeros((0, 3), int)), [[0, 1, 0]])  # no faces, no camera


def test_bodies_without_names_or_bones(tmp_path):
    take = generate(tmp_path / "b", frames=3, width=48, height=27)
    take.extra["body"] = {"format": "X", "bones": [], "names": None}
    take.save_meta()
    for f in range(3):
        if f != 1:
            take.bodies_path(f).unlink()
    m = export_unreal(take, stride=4)
    assert m["bodies"]["frames"]["0"] == [] and len(m["bodies"]["frames"]["1"]) == len(SKELETON_NAMES)


def test_select_frames_every_keeps_freeze():
    plan = bullet_time_plan(10, 5, "sweep", orbit_frames=4)
    exported, mapping = select_frames(plan, every=3)
    assert exported == [2, 5, 8]
    assert mapping[5] == 5 and mapping[3] == 2 and mapping[4] == 5 and mapping[0] == 2 and mapping[9] == 8
    exported, mapping = select_frames(plan, every=2)
    assert 5 in exported and mapping[4] == 3  # tie -> earlier frame


def test_export_every_and_cli(tmp_path, capsys):
    from bt.__main__ import main
    take = generate(tmp_path / "t", frames=4, width=128, height=72, cameras=2, noise=False)
    assert main(["export-unreal", "--take", str(take.root), "--stride", "2", "--every", "2",
                 "--texture-width", "32", "--no-normals"]) == 0
    assert "GLB frames" in capsys.readouterr().out
    m = json.loads((take.root / "unreal" / "manifest.json").read_text(encoding="utf-8"))
    assert [f["capture_frame"] for f in m["frames"]] == [0, 2]
    assert m["plan_meta"]["mode"] == "orbit" and m["plan_meta"]["freeze_frame"] == 2
    assert m["plan_meta"]["normals"] is False
    doc, binary = validate_glb(take.root / "unreal" / "frames" / "frame_000002.glb")
    assert [mt["name"] for mt in doc["materials"]] == ["M_cam0", "M_cam1"]
    assert all("NORMAL" not in p_["attributes"] for p_ in doc["meshes"][0]["primitives"])
    img = doc["images"][0]
    iv = doc["bufferViews"][img["bufferView"]]
    with Image.open(io.BytesIO(binary[iv["byteOffset"]:iv["byteOffset"] + iv["byteLength"]])) as im:
        assert im.size == (32, 18)
    # orbit: rotations unwrapped -> no 360 jumps between consecutive plan frames
    yaws = [p["camera"]["rotation"]["yaw"] for p in m["plan"]]
    assert max(abs(a - b) for a, b in zip(yaws, yaws[1:])) < 20.0
    assert abs(yaws[-1] - yaws[0]) < 1e-6 or abs(abs(yaws[-1] - yaws[0]) - 360) < 1e-6
    capsys.readouterr()
    assert main(["export-unreal", "--take", str(tmp_path / "nope")]) == 2
    err = capsys.readouterr().err
    assert "cannot load take" in err and "take.json" in err and "Traceback" not in err


# --------------------------------------------------------- editor script
def test_unreal_script_compiles(tmp_path):
    py_compile.compile(SCRIPT, cfile=str(tmp_path / "s.pyc"), doraise=True)
    assert "import unreal" in Path(SCRIPT).read_text(encoding="utf-8")


def _load_fake():
    spec = importlib.util.spec_from_file_location("unreal", os.path.join(ROOT, "tests", "fake_unreal.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _binding_of(seq, actor):
    found = [b for b in seq.bindings if b.object is actor]
    assert len(found) == 1
    return found[0]


@pytest.mark.parametrize("legacy", [False, True])
def test_unreal_script_against_fake(mock_export, monkeypatch, legacy):
    _, m, out = mock_export
    fake = _load_fake()
    if legacy:
        fake.make_legacy(fake)
    else:  # UE 5.5+ surface: the script must not touch removed names
        assert not hasattr(fake, "SequenceTimeUnit") and not hasattr(fake.LevelSequence, "add_master_track")
    monkeypatch.setitem(sys.modules, "unreal", fake)
    monkeypatch.setattr(sys, "argv", [SCRIPT, str(out / "manifest.json")])
    seqs = []
    for _ in range(2):  # second run must replace, not duplicate
        runpy.run_path(SCRIPT, run_name="__main__")
        seqs.append(fake.STATE.opened)
    S, n, plan = fake.STATE, len(m["plan"]), m["plan"]
    warnings = [msg for kind, msg in S.logs if kind != "log"]
    assert all("untitled" in w for w in warnings), warnings
    seq = S.opened
    assert isinstance(seq, fake.LevelSequence) and S.assets["/Game/BulletTime/m/LS_BulletTime_m"] is seq
    assert seqs[0] is seqs[1]  # the asset is reused (and emptied), not deleted + recreated
    assert len(seq.bindings) == len(m["frames"]) + 1 + len(SKELETON_NAMES) and len(seq.tracks) == 1
    assert (seq.display_rate.numerator, seq.display_rate.denominator) == (30, 1) and seq.playback == [0, n]
    assert seq in S.saved

    frames = {int(a.label.rsplit("_", 1)[1]): a for a in S.actors if a.label.startswith("BT_m_Frame_")}
    assert sorted(frames) == [f["capture_frame"] for f in m["frames"]]
    assert len([a for a in S.actors if a.label.startswith("BT_m_")]) == len(frames) + 1 + len(SKELETON_NAMES)
    freeze = m["plan_meta"]["freeze_frame"]
    channels = {}
    for cf, a in frames.items():
        assert a.folder == "BulletTime/m" and isinstance(a.static_mesh, fake.StaticMesh)
        assert a.static_mesh._props["_source"].replace("\\", "/").endswith("frame_%06d.glb" % cf)
        assert a.hidden_in_game == a.hidden_in_editor == (cf != freeze)  # without Sequencer: freeze frame only
        (track,) = _binding_of(seq, a).tracks
        assert isinstance(track, fake.MovieSceneVisibilityTrack)
        assert track.property == ("bHidden", "bHidden")  # AActor::bHidden drives the visibility track
        (sec,) = track.sections
        assert sec.range == (0, n)
        channels[cf] = sec.channels[0]
    for t in range(n):
        visible = [cf for cf, ch in channels.items() if ch.evaluate(t)]
        assert visible == [plan[t]["capture_frame"]], t

    (cam,) = [a for a in S.actors if a.label == "BT_m_Camera"]
    comp = cam.get_cine_camera_component()
    assert comp.get_editor_property("filmback").sensor_width == m["camera"]["sensor_width_mm"]
    assert comp.get_editor_property("filmback").sensor_height == m["camera"]["sensor_height_mm"]
    assert comp.get_editor_property("current_focal_length") == m["camera"]["focal_length_mm"]
    assert comp.get_editor_property("focus_settings").focus_method == fake.CameraFocusMethod.DISABLE
    cam_b = _binding_of(seq, cam)
    (tr,) = cam_b.tracks
    ch = {c.channel_name: c for c in tr.sections[0].channels}
    for name, getter in (("Location.X", lambda c: c["location"][0]), ("Location.Z", lambda c: c["location"][2]),
                         ("Rotation.X", lambda c: c["rotation"]["roll"]),
                         ("Rotation.Y", lambda c: c["rotation"]["pitch"]),
                         ("Rotation.Z", lambda c: c["rotation"]["yaw"])):
        assert [k[0] for k in ch[name].keys] == list(range(n))
        assert [k[1] for k in ch[name].keys] == [getter(p["camera"]) for p in plan]
    assert not ch["Scale.X"].keys
    (cut_track,) = [t for t in seq.tracks if isinstance(t, fake.MovieSceneCameraCutTrack)]
    (cut,) = cut_track.sections
    assert cut.range == (0, n) and cut.get_editor_property("camera_binding_id").get_editor_property("guid") == cam_b.guid

    joints = sorted((a for a in S.actors if a.label.startswith("BT_m_Joint_")), key=lambda a: a.label)
    assert len(joints) == len(SKELETON_NAMES) and joints[3].label == "BT_m_Joint_03_head"
    jb = _binding_of(seq, joints[3])
    jch = {c.channel_name: c for c in jb.tracks[0].sections[0].channels}
    for t in range(n):
        want = m["bodies"]["frames"][str(plan[t]["capture_frame"])][3]
        assert jch["Location.Z"].evaluate(t) == float(want[2])
        assert jch["Scale.X"].evaluate(t) == pytest.approx(0.06)
    assert joints[0].folder == "BulletTime/m/Skeleton"


def _script_ns(monkeypatch, fake=None):
    fake = fake or _load_fake()
    monkeypatch.setitem(sys.modules, "unreal", fake)
    return fake, runpy.run_path(SCRIPT, run_name="bt_unreal_script")  # not __main__: nothing runs


def test_unreal_script_helpers(monkeypatch, tmp_path):
    fake, ns = _script_ns(monkeypatch)
    fr = ns["frame_rate_fraction"]
    assert fr(30) == (30, 1) and fr(60.0) == (60, 1) and fr(29.97) == (30000, 1001)
    assert fr(59.94) == (60000, 1001) and fr(23.976) == (24000, 1001) and fr(12.5) == (25, 2)
    assert fr(29.98) == (1499, 50)
    with pytest.raises(ValueError):
        fr(0)
    rate = ns["frame_rate"](29.97)
    assert (rate.numerator, rate.denominator) == (30000, 1001)

    def boom():
        raise TypeError("real problem")

    def legacy():
        raise AttributeError("no legacy name")

    with pytest.raises(RuntimeError) as err:  # the first (real) error is not hidden by the fallback's
        ns["_first"](boom, legacy)
    assert "real problem" in str(err.value) and "no legacy name" in str(err.value)
    assert ns["_first"](legacy, lambda: 7) == 7

    # transform channels by position when names are unavailable (bool channels listed first by UE)
    class Nameless(fake.MovieSceneScriptingDoubleChannel):
        def get_editor_property(self, name):
            raise AttributeError(name)

    class Section(object):
        def get_all_channels(self):
            return [fake.MovieSceneScriptingBoolChannel("x", "bool")] + [Nameless(str(i), "double") for i in range(9)]

    chans = ns["transform_channels"](Section())
    assert [chans[k].channel_name for k in ns["TRANSFORM_CHANNELS"]] == [str(i) for i in range(9)]

    # user errors -> one clear log line, no traceback
    monkeypatch.setattr(sys, "argv", [SCRIPT, str(tmp_path / "missing" / "manifest.json")])
    assert ns["main"]() is None
    (kind, msg), = [e for e in fake.STATE.logs if e[0] == "error"]
    assert "manifest not found" in msg and "export-unreal" in msg
    bad = tmp_path / "bad.json"
    bad.write_text('{"format": "something-else"}', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [SCRIPT, str(bad)])
    assert ns["main"]() is None and "not a zed-bullet-time Unreal manifest" in fake.STATE.logs[-1][1]


def test_unreal_script_refuses_foreign_asset(mock_export, monkeypatch):
    _, m, out = mock_export
    fake, ns = _script_ns(monkeypatch)
    fake.STATE.assets["/Game/BulletTime/m/LS_BulletTime_m"] = fake.StaticMesh(_path="/Game/BulletTime/m/LS_BulletTime_m")
    with pytest.raises(RuntimeError, match="not a LevelSequence"):
        ns["build"](str(out / "manifest.json"))


# -------------------------------------------- mannequin retarget & MRQ tests
RENDER_SCRIPT = os.path.join(ROOT, "unreal", "render_bullet_time.py")


def test_export_manifest_includes_retarget_and_keeps_frames(mock_export):
    take, m, _ = mock_export
    bodies = m["bodies"]
    assert "frames" in bodies and "retarget" in bodies
    rt = bodies["retarget"]
    assert rt["format"] == "MOCK_16"
    assert rt["skeleton_target"] == "UE5_Mannequin"
    assert "pelvis" in rt["bones"] and "upperarm_l" in rt["bones"] and "foot_r" in rt["bones"]
    assert set(rt["frames"].keys()) == set(bodies["frames"].keys())
    rf2 = rt["frames"]["2"]
    assert np.allclose(rf2["pelvis_ue"], bodies["frames"]["2"][0], atol=0.05)
    assert len(rf2["pelvis_rot_ue"]) == 4
    assert len(rf2["torso_fwd_ue"]) == 3 and len(rf2["torso_up_ue"]) == 3
    assert "upperarm_l" in rf2["bone_dirs"] and "thigh_r" in rf2["bone_dirs"]


def test_unreal_script_mannequin_anim_sequence_bake(mock_export, monkeypatch):
    _, m, out = mock_export
    fake, ns = _script_ns(monkeypatch)
    mesh = fake.register_mannequin("/ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SKM_Manny_Simple")

    # Run twice: second run must reuse AnimSequence and replace SkeletalMeshActor without duplicates
    summaries = []
    for _ in range(2):
        summaries.append(ns["build"](str(out / "manifest.json")))

    s = summaries[-1]
    n = len(m["plan"])
    assert s["mannequin"] == "BT_m_Mannequin"
    assert s["anim_sequence"] == "/Game/BulletTime/m/AS_BulletTime_m"

    anim = fake.STATE.assets["/Game/BulletTime/m/AS_BulletTime_m"]
    assert isinstance(anim, fake.AnimSequence)
    assert anim in fake.STATE.saved
    assert anim._num_frames == n
    assert (anim._frame_rate.numerator, anim._frame_rate.denominator) == (30, 1)
    assert "pelvis" in anim._tracks and "upperarm_l" in anim._tracks and "calf_r" in anim._tracks
    assert len(anim._tracks["pelvis"]["pos"]) == n + 1
    assert len(anim._tracks["pelvis"]["rot"]) == n + 1
    assert anim.controller._bracket_depth == 0

    mq_actors = [a for a in fake.STATE.actors if a.label == "BT_m_Mannequin"]
    assert len(mq_actors) == 1
    mq = mq_actors[0]
    assert isinstance(mq, fake.SkeletalMeshActor)
    assert mq.skeletal_mesh_component.get_skeletal_mesh_asset() is mesh

    seq = fake.STATE.opened
    mb = _binding_of(seq, mq)
    (atrack,) = mb.tracks
    assert isinstance(atrack, fake.MovieSceneSkeletalAnimationTrack)
    (asec,) = atrack.sections
    assert asec.range == (0, n)
    assert asec.get_editor_property("params").get_editor_property("animation") is anim

    # BT_MANNEQUIN=none disables mannequin cleanly while preserving joint spheres
    monkeypatch.setenv("BT_MANNEQUIN", "none")
    s_none = ns["build"](str(out / "manifest.json"))
    assert s_none["mannequin"] is None and s_none["anim_sequence"] is None
    assert s_none["joints"] == len(SKELETON_NAMES)
    assert not [a for a in fake.STATE.actors if a.label == "BT_m_Mannequin"]


def test_render_script_compiles_and_configures_mrq(mock_export, monkeypatch, tmp_path):
    py_compile.compile(RENDER_SCRIPT, cfile=str(tmp_path / "r.pyc"), doraise=True)
    _, m, out = mock_export
    fake = _load_fake()
    monkeypatch.setitem(sys.modules, "unreal", fake)
    # Pre-create the LevelSequence asset that import_bullet_time.py would have saved
    fake.STATE.assets["/Game/BulletTime/m/LS_BulletTime_m"] = fake.LevelSequence(
        _path="/Game/BulletTime/m/LS_BulletTime_m.LS_BulletTime_m"
    )
    ns = runpy.run_path(RENDER_SCRIPT, run_name="bt_render_script")

    # Helper parsing checks
    assert ns["parse_resolution"]("1920x1080") == (1920, 1080)
    assert ns["parse_resolution"](None, default=(640, 360)) == (640, 360)
    assert ns["parse_frame_range"]("0:5") == (0, 5)
    assert ns["parse_frame_range"]("") is None
    with pytest.raises(ValueError):
        ns["parse_resolution"]("bad")
    with pytest.raises(ValueError):
        ns["parse_frame_range"]("10:5")

    # Test PIE mode via env vars (PNG, 1280x720, 0:5, quit on finish + JSON report)
    render_out = tmp_path / "renders_png"
    report_file = tmp_path / "report.json"
    env = {
        "BT_MANIFEST": str(out / "manifest.json"),
        "BT_RENDER_OUT": str(render_out),
        "BT_RENDER_RES": "1280x720",
        "BT_RENDER_FORMAT": "png",
        "BT_RENDER_FRAMES": "0:5",
        "BT_RENDER_LEVEL": "/Game/Maps/Main",
        "BT_RENDER_SPATIAL_SAMPLES": "2",
        "BT_RENDER_WARMUP": "4",
        "BT_RENDER_QUIT": "1",
        "BT_RENDER_REPORT": str(report_file),
    }
    state = ns["main"](argv=[], env=env)
    assert state is not None and state["mode"] == "pie"
    sub = fake.get_editor_subsystem(fake.MoviePipelineQueueSubsystem)
    assert len(sub.executed) == 1
    executor, jobs = sub.executed[0]
    assert len(jobs) == 1
    job = jobs[0]
    assert job.sequence.path == "/Game/BulletTime/m/LS_BulletTime_m.LS_BulletTime_m"
    assert job.map.path == "/Game/Maps/Main.Main"
    cfg = job.get_configuration()
    assert cfg.transient_initialized is True
    assert cfg.find_setting_by_class(fake.MoviePipelineDeferredPassBase) is not None
    assert cfg.find_setting_by_class(fake.MoviePipelineImageSequenceOutput_PNG) is not None
    out_set = cfg.find_setting_by_class(fake.MoviePipelineOutputSetting)
    assert out_set.get_editor_property("output_resolution").x == 1280
    assert out_set.get_editor_property("output_resolution").y == 720
    assert out_set.get_editor_property("use_custom_playback_range") is True
    assert out_set.get_editor_property("custom_start_frame") == 0
    assert out_set.get_editor_property("custom_end_frame") == 5
    aa = cfg.find_setting_by_class(fake.MoviePipelineAntiAliasingSetting)
    assert aa.get_editor_property("spatial_sample_count") == 2
    assert aa.get_editor_property("render_warm_up_count") == 4

    # Trigger async finished callback -> writes report and calls quit_editor
    executor.on_executor_finished_delegate.broadcast(executor, True)
    assert fake.STATE.quit_called is True
    rep = json.loads(report_file.read_text(encoding="utf-8"))
    assert rep["success"] is True and rep["format"] == "png" and rep["frame_range"] == [0, 5]

    # Test EXR + save_queue mode (including second run reusing existing MoviePipelineQueue asset)
    env_exr = dict(env, BT_RENDER_FORMAT="exr", BT_RENDER_MODE="save_queue", BT_RENDER_OUT=str(tmp_path / "renders_exr"))
    state_exr = ns["main"](argv=[], env=env_exr)
    assert state_exr["success"] is True
    assert state_exr["queue_asset"] == "/Game/BulletTime/m/MRQ_BulletTime_m.MRQ_BulletTime_m"
    saved_q = fake.STATE.assets["/Game/BulletTime/m/MRQ_BulletTime_m"]
    assert isinstance(saved_q, fake.MoviePipelineQueue)
    assert sub.get_queue().get_jobs() == [job]
    exr_cfg = saved_q.get_jobs()[0].get_configuration()
    assert exr_cfg.find_setting_by_class(fake.MoviePipelineImageSequenceOutput_EXR) is not None

    env_png2 = dict(env, BT_RENDER_FORMAT="png", BT_RENDER_MODE="save_queue", BT_RENDER_FRAMES="50:53")
    state_png2 = ns["main"](argv=[], env=env_png2)
    assert state_png2["success"] is True
    assert fake.STATE.assets["/Game/BulletTime/m/MRQ_BulletTime_m"] is saved_q
    png2_out = saved_q.get_jobs()[0].get_configuration().find_setting_by_class(fake.MoviePipelineOutputSetting)
    assert png2_out.get_editor_property("custom_start_frame") == 50
    assert png2_out.get_editor_property("custom_end_frame") == 53


    # A private PIE queue must execute only the new job.
    private_jobs = []
    monkeypatch.setattr(fake.MoviePipelinePIEExecutor, "execute",
                        lambda self, q: private_jobs.extend(q.get_jobs()), raising=False)
    ns["main"](argv=[], env=env)
    assert len(private_jobs) == 1 and private_jobs[0] is not job
    assert sub.get_queue().get_jobs() == [job]


def test_cine_camera_principal_point_offset_and_import(tmp_path, monkeypatch):
    """Off-centre OpenCV (cx, cy) maps to UE 5.4+ filmback sensor offsets with exact sign convention."""
    from bt.bundle import CameraInfo
    from bt.export_unreal import cine_camera

    # Centred pixel-centre camera -> zero offset
    cam_center = CameraInfo("cam0", 640, 360, 500.0, 500.0, 319.5, 179.5)
    cc = cine_camera(cam_center)
    assert abs(cc["sensor_horizontal_offset_mm"]) < 1e-6
    assert abs(cc["sensor_vertical_offset_mm"]) < 1e-6

    # Shifted principal point: +32 px right (+5% W), +18 px down (+5% H)
    cam_shift = CameraInfo("cam0", 640, 360, 500.0, 500.0, 351.5, 197.5)
    cs = cine_camera(cam_shift)
    # In UE projection matrix: NDC_X_axis = -2 * h_off / sw, NDC_Y_axis = -2 * v_off / sh
    ndc_x = -2.0 * cs["sensor_horizontal_offset_mm"] / cs["sensor_width_mm"]
    ndc_y = -2.0 * cs["sensor_vertical_offset_mm"] / cs["sensor_height_mm"]
    u_proj = ((ndc_x + 1.0) / 2.0) * cam_shift.width - 0.5
    v_proj = ((1.0 - ndc_y) / 2.0) * cam_shift.height - 0.5
    assert abs(u_proj - cam_shift.cx) < 1e-4
    assert abs(v_proj - cam_shift.cy) < 1e-4
    assert cs["principal_point_px"] == [351.5, 197.5]

    # Verify import_bullet_time applies offsets to CineCameraComponent.filmback
    t = generate(tmp_path / "pp", frames=4, width=160, height=90)
    t.cameras[0].cx = 95.5
    t.cameras[0].cy = 53.5
    t.save_meta()
    manifest = export_unreal(t, stride=4, every=2, texture_width=64)
    fake, ns = _script_ns(monkeypatch)
    ns["build"](str(tmp_path / "pp" / "unreal" / "manifest.json"))
    cam_actors = [a for a in fake.STATE.actors if isinstance(a, fake.CineCameraActor)]
    assert len(cam_actors) == 1
    fb = cam_actors[0].get_cine_camera_component().get_editor_property("filmback")
    assert abs(fb.sensor_horizontal_offset - manifest["camera"]["sensor_horizontal_offset_mm"]) < 1e-6
    assert abs(fb.sensor_vertical_offset - manifest["camera"]["sensor_vertical_offset_mm"]) < 1e-6


def test_4cam_overlap_dedup_and_multiperson_mannequins(tmp_path, monkeypatch):
    t4 = generate(tmp_path / "r4_ue", frames=4, cameras=4, width=96, height=54)
    # Inject a second performer (id=1 shifted +1.5 m in X) on every frame
    for f in range(4):
        b = t4.read_bodies(f)
        p1 = {
            "id": 1,
            "keypoints": [[kp[0] + 1.5, kp[1], kp[2]] for kp in b[0]["keypoints"]],
            "confidence": list(b[0]["confidence"]),
        }
        t4.write_bodies(f, [b[0], p1])

    from bt.export_unreal import frame_primitives
    pr_raw = frame_primitives(t4, 2, stride=2, texture_width=64, dedup_overlap=False)
    pr_ded = frame_primitives(t4, 2, stride=2, texture_width=64, dedup_overlap=True)
    tris_raw = sum(len(p["indices"]) for p in pr_raw)
    tris_ded = sum(len(p["indices"]) for p in pr_ded)
    assert 0.30 * tris_raw < tris_ded < 0.92 * tris_raw

    out_raw = tmp_path / "ue_raw"
    out_dedup = tmp_path / "ue_dedup"
    m_raw = export_unreal(t4, out=out_raw, stride=2, every=2, texture_width=64, dedup_overlap=False)
    m_dedup = export_unreal(t4, out=out_dedup, stride=2, every=2, texture_width=64, dedup_overlap=True)
    # Dedup cuts overlapping multi-cam GLB geometry & byte size while keeping valid glTF
    assert m_dedup["plan_meta"]["dedup_overlap"] is True
    assert m_dedup["total_glb_bytes"] < m_raw["total_glb_bytes"]
    # Multi-person retarget preserves backward-compatible top-level person 0 + adds people=[p0, p1]
    assert len(m_dedup["bodies"]["people"]) == 2
    assert [p["id"] for p in m_dedup["bodies"]["people"]] == [0, 1]

    # Unreal import script bakes BOTH mannequins and binds both to the Level Sequence
    fake, ns = _script_ns(monkeypatch)
    fake.register_mannequin("/ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SKM_Manny_Simple")
    summary = ns["build"](str(out_dedup / "manifest.json"))
    assert len(summary["mannequins"]) == 2
    assert summary["mannequin"] == "BT_r4_ue_Mannequin"
    labels = [m_info["actor"] for m_info in summary["mannequins"]]
    anims = [m_info["anim_sequence"] for m_info in summary["mannequins"]]
    assert labels == ["BT_r4_ue_Mannequin", "BT_r4_ue_Mannequin_P1"]
    assert anims == ["/Game/BulletTime/r4_ue/AS_BulletTime_r4_ue", "/Game/BulletTime/r4_ue/AS_BulletTime_r4_ue_P1"]
    skel_actors = [a for a in fake.STATE.actors if isinstance(a, fake.SkeletalMeshActor)]
    assert len(skel_actors) == 2
    # Multi-person skeleton spheres are ALSO spawned for BOTH people (2x joints vs 1 person!)
    assert summary["joints"] == 2 * len(SKELETON_NAMES)
    # Re-running build() must cleanly replace ALL old actors (including Person 1+ joints & mannequins)
    n_actors_first = len(fake.STATE.actors)
    summary2 = ns["build"](str(out_dedup / "manifest.json"))
    assert summary2["removed_actors"] == n_actors_first
    assert len(fake.STATE.actors) == n_actors_first


def test_unreal_overlap_tol_validation_and_negative_or_null_body_ids(tmp_path, monkeypatch):
    t = generate(tmp_path / "neg_id", frames=3, cameras=2, width=48, height=27)
    for bad in (-0.05, float("nan")):
        with pytest.raises(ValueError):
            export_unreal(t, out=tmp_path / "bad_ue", stride=4, overlap_tol=bad)

    # Write bodies with id=None and id=-1 (untracked ZED body) -> must export cleanly & produce valid UE asset names
    for f in range(3):
        b = t.read_bodies(f)
        p_null = {"id": None, "keypoints": b[0]["keypoints"], "confidence": b[0]["confidence"]}
        p_neg = {
            "id": -1,
            "keypoints": [[kp[0] + 1.2, kp[1], kp[2]] for kp in b[0]["keypoints"]],
            "confidence": b[0]["confidence"],
        }
        t.bodies_path(f).write_text(json.dumps([p_null, p_neg]), encoding="utf-8")

    out_dir = tmp_path / "ue_neg"
    m = export_unreal(t, out=out_dir, stride=4, every=2, texture_width=64)
    assert [p["id"] for p in m["bodies"]["people"]] == [0, -1]
    fake, ns = _script_ns(monkeypatch)
    fake.register_mannequin("/ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SKM_Manny_Simple")
    summary = ns["build"](str(out_dir / "manifest.json"))
    assert len(summary["mannequins"]) == 2
    anim1 = summary["mannequins"][1]["anim_sequence"]
    assert "-" not in anim1 and anim1.endswith("_Pneg1")
