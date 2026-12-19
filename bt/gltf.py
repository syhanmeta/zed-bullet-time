"""Minimal binary glTF 2.0 (GLB) writer/reader for textured, unlit triangle meshes.

One GLB = one scene -> one node -> one mesh with one primitive per camera. Each
primitive gets its own unlit material (KHR_materials_unlit, with a PBR
baseColorTexture fallback) whose texture is an embedded PNG.

glTF is right-handed, +Y up, metres, counter-clockwise front faces -- the same as
this project's world frame, so world-space vertices go in unchanged.

Optional per-vertex NORMALs: without them glTF clients MUST derive flat normals
(spec 3.7.2.1); UE's GLTFMeshFactory does exactly that (GenerateFlatNormals), which
stops the static-mesh build from welding shared vertices (~3x render vertices).

Spec: https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

GLB_MAGIC = 0x46546C67  # b"glTF"
GLB_VERSION = 2
CHUNK_JSON = 0x4E4F534A  # b"JSON"
CHUNK_BIN = 0x004E4942  # b"BIN\0"

FLOAT = 5126
UNSIGNED_INT = 5125
ARRAY_BUFFER = 34962  # vertex attributes
ELEMENT_ARRAY_BUFFER = 34963  # indices
LINEAR = 9729
CLAMP_TO_EDGE = 33071
TRIANGLES = 4
UNLIT = "KHR_materials_unlit"

COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _pad(data: bytearray, fill: bytes) -> None:
    while len(data) % 4:
        data += fill


def glb_bytes(primitives: Sequence[Dict[str, Any]], generator: str = "zed-bullet-time",
              mesh_name: str = "mesh") -> bytes:
    """Serialise primitives (see ``write_glb``) to GLB bytes."""
    binbuf = bytearray()
    doc: Dict[str, Any] = {"asset": {"version": "2.0", "generator": generator}, "scene": 0}
    views: List[Dict[str, Any]] = []
    accessors: List[Dict[str, Any]] = []
    images: List[Dict[str, Any]] = []
    textures: List[Dict[str, Any]] = []
    materials: List[Dict[str, Any]] = []
    prims: List[Dict[str, Any]] = []

    def add_view(data: bytes, target: Optional[int]) -> int:
        _pad(binbuf, b"\x00")  # every bufferView starts 4-byte aligned
        view = {"buffer": 0, "byteOffset": len(binbuf), "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        binbuf.extend(data)
        views.append(view)
        return len(views) - 1

    def add_accessor(arr: np.ndarray, ctype: int, atype: str, target: int, minmax: bool = False) -> int:
        acc = {"bufferView": add_view(arr.tobytes(), target), "byteOffset": 0, "componentType": ctype,
               "count": int(arr.shape[0]) if atype != "SCALAR" else int(arr.size), "type": atype}
        if minmax:
            acc["min"] = [float(v) for v in arr.min(axis=0)]
            acc["max"] = [float(v) for v in arr.max(axis=0)]
        accessors.append(acc)
        return len(accessors) - 1

    for i, p in enumerate(primitives):
        pos = np.ascontiguousarray(p["positions"], dtype="<f4").reshape(-1, 3)
        idx = np.ascontiguousarray(p["indices"], dtype="<u4").reshape(-1)
        if len(pos) == 0 or len(idx) == 0:
            continue  # glTF accessors must have count >= 1
        if idx.max() >= len(pos):
            raise ValueError("primitive %d: index out of range" % i)
        name = str(p.get("name") or "prim%d" % i)
        attrs = {"POSITION": add_accessor(pos, FLOAT, "VEC3", ARRAY_BUFFER, minmax=True)}
        if "colors" in p:
            colors = np.ascontiguousarray(p["colors"], dtype="<f4").reshape(-1, 3)
            if len(colors) != len(pos) or not ((colors >= 0) & (colors <= 1)).all():
                raise ValueError("invalid linear vertex colors")
            attrs["COLOR_0"] = add_accessor(colors, FLOAT, "VEC3", ARRAY_BUFFER)
        normals = p.get("normals")
        if normals is not None:
            nrm = np.ascontiguousarray(normals, dtype="<f4").reshape(-1, 3)
            if len(nrm) != len(pos):
                raise ValueError("primitive %d: normals/positions length mismatch" % i)
            attrs["NORMAL"] = add_accessor(nrm, FLOAT, "VEC3", ARRAY_BUFFER)
        uvs = p.get("uvs")
        if uvs is not None:
            uv = np.ascontiguousarray(uvs, dtype="<f4").reshape(-1, 2)
            if len(uv) != len(pos):
                raise ValueError("primitive %d: uvs/positions length mismatch" % i)
            attrs["TEXCOORD_0"] = add_accessor(uv, FLOAT, "VEC2", ARRAY_BUFFER)
        pbr: Dict[str, Any] = {"metallicFactor": 0.0, "roughnessFactor": 1.0}
        png = p.get("texture_png")
        if png is not None:
            if uvs is None:
                raise ValueError("primitive %d: texture without uvs" % i)
            # distinct names: UE creates one asset per material/texture in the same folder
            images.append({"name": "T_" + name, "bufferView": add_view(bytes(png), None), "mimeType": "image/png"})
            textures.append({"sampler": 0, "source": len(images) - 1})
            pbr["baseColorTexture"] = {"index": len(textures) - 1, "texCoord": 0}
        materials.append({"name": "M_" + name, "pbrMetallicRoughness": pbr, "doubleSided": False,
                          "extensions": {UNLIT: {}}})
        prims.append({"attributes": attrs,
                      "indices": add_accessor(idx, UNSIGNED_INT, "SCALAR", ELEMENT_ARRAY_BUFFER),
                      "material": len(materials) - 1, "mode": TRIANGLES})

    if prims:
        _pad(binbuf, b"\x00")
        doc.update({
            "scenes": [{"nodes": [0]}],
            "nodes": [{"name": mesh_name, "mesh": 0}],
            "meshes": [{"name": mesh_name, "primitives": prims}],
            "materials": materials,
            "accessors": accessors,
            "bufferViews": views,
            "buffers": [{"byteLength": len(binbuf)}],
            "extensionsUsed": [UNLIT],  # optional: viewers without it fall back to PBR
        })
        if images:
            doc["images"] = images
            doc["textures"] = textures
            doc["samplers"] = [{"magFilter": LINEAR, "minFilter": LINEAR,
                                "wrapS": CLAMP_TO_EDGE, "wrapT": CLAMP_TO_EDGE}]
    else:
        doc["scenes"] = [{}]  # valid but empty file (no geometry this frame)

    js = bytearray(json.dumps(doc, separators=(",", ":")).encode("utf-8"))
    _pad(js, b" ")
    chunks = struct.pack("<II", len(js), CHUNK_JSON) + bytes(js)
    if binbuf:
        chunks += struct.pack("<II", len(binbuf), CHUNK_BIN) + bytes(binbuf)
    return struct.pack("<III", GLB_MAGIC, GLB_VERSION, 12 + len(chunks)) + chunks


def write_glb(path, primitives: Sequence[Dict[str, Any]], generator: str = "zed-bullet-time",
              mesh_name: Optional[str] = None) -> int:
    """Write a GLB file. Returns its size in bytes.

    ``primitives``: list of dict(name, positions (N,3) float32, indices (M,3) uint32,
    uvs (N,2) float32 or None, texture_png bytes or None, optional normals (N,3) unit
    float32). Empty primitives are skipped.
    """
    path = Path(path)
    data = glb_bytes(primitives, generator, mesh_name or path.stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return len(data)


def read_glb(path) -> Tuple[Dict[str, Any], bytes]:
    """Parse a GLB file -> (json dict, BIN chunk bytes). Validates the container."""
    data = Path(path).read_bytes()
    if len(data) < 20:
        raise ValueError("file too short for GLB")
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != GLB_VERSION:
        raise ValueError("not a glTF 2.0 binary file")
    if length != len(data):
        raise ValueError("GLB header length %d != file size %d" % (length, len(data)))
    jlen, jtype = struct.unpack_from("<II", data, 12)
    if jtype != CHUNK_JSON:
        raise ValueError("first chunk is not JSON")
    if 20 + jlen > length:
        raise ValueError("JSON chunk runs past the end of the file")
    doc = json.loads(data[20:20 + jlen].decode("utf-8"))
    off = 20 + jlen
    binary = b""
    if off < length:
        if off + 8 > length:
            raise ValueError("truncated BIN chunk header")
        blen, btype = struct.unpack_from("<II", data, off)
        if btype != CHUNK_BIN:
            raise ValueError("second chunk is not BIN")
        if off + 8 + blen > length:
            raise ValueError("BIN chunk runs past the end of the file")
        binary = data[off + 8:off + 8 + blen]
    return doc, binary


def accessor_array(doc: Dict[str, Any], binary: bytes, index: int) -> np.ndarray:
    """Decode a (tightly packed) accessor into a numpy array (helper for tests/tools)."""
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    dtype = {FLOAT: "<f4", UNSIGNED_INT: "<u4"}[acc["componentType"]]
    n = TYPE_COUNT[acc["type"]]
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    arr = np.frombuffer(binary, dtype=dtype, count=acc["count"] * n, offset=start)
    return arr.reshape(acc["count"], n) if n > 1 else arr
