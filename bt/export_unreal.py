"""Unreal Engine export: one textured glTF (GLB) per capture frame + a sequence manifest.

    python -m bt export-unreal --take captures/demo [--stride 2] [--every 1]
           [--max-rel-jump 0.05] [--texture-width 1024] [--mode sweep|orbit]
           [--orbit-deg D] [--freeze F] [--orbit-seconds 3] [--pitch 0] [--no-normals]

Writes ``<take>/unreal/frames/frame_%06d.glb`` (world-space depth meshes of every
camera, glTF = world frame: RH, Y up, metres) and ``<take>/unreal/manifest.json``
(bullet-time plan with Unreal camera transforms, CineCamera lens, skeleton). The
editor script ``unreal/import_bullet_time.py`` turns that into a Level Sequence.

The world -> Unreal mapping is defined ONCE here (``world_to_ue`` / ``camera_to_ue``)
and recorded in the manifest; the editor script does no coordinate math.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
from bisect import bisect_left
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from . import geometry as G
from .body_retarget import retarget_frames
from .bundle import Take
from .export_gs import view_angle_overlap_mask
from .gltf import write_glb
from .timeline import MODES, bullet_time_plan, default_mode, default_orbit_deg, freeze_shots

MANIFEST_FORMAT = "zed-bullet-time-unreal/1"
SENSOR_WIDTH_MM = 36.0  # any filmback works as long as focal/sensor reproduce the FOV

# ---------------------------------------------------------------- UE mapping
# Unreal: left-handed, Z up, X forward, centimetres. UE's glTF importer maps every
# vertex position p to 100 * (p.x, p.z, p.y) -- a pure Y<->Z swap (mirror), no rotation.
# verified (UE source): Interchange/Runtime/Source/Parsers/GLTFCore/Private/GLTF/
#   ConversionUtilities.h `ConvertVec3(Vec) { return {Vec.X, Vec.Z, Vec.Y}; }` (identical in
#   5.3, 5.5 and 5.8.4); FPrimitive::GetPositions -> FAccessor::GetCoordArray -> ConvertVec3;
#   InterchangeGltfMesh.cpp GetStaticMeshPayloadDataForPayLoadKey:
#   MeshFactory.SetUniformScale(GltfUnitConversionMultiplier = 100.f); only camera/light
#   nodes get an extra FRotator(0,-90,0) (InterchangeGltfTranslator.cpp), meshes do not;
#   UInterchangeGenericAssetsPipeline ImportOffset{Translation,Rotation,UniformScale}
#   default 0/0/1 (no extra transform, no "force front X axis" for glTF). The legacy
#   Editor/GLTFImporter plugin (UE <= 5.2) uses the same ConvertVec3 and ImportScale=100
#   for automated imports (GLTFImportFactory.cpp). GLB nodes carry no transform.
UE_FROM_GLTF = np.array([[1.0, 0.0, 0.0],
                         [0.0, 0.0, 1.0],
                         [0.0, 1.0, 0.0]])
UE_SCALE = 100.0


def world_to_ue(p) -> np.ndarray:
    """World/glTF point(s) in metres, shape (3,) or (N,3) -> Unreal centimetres."""
    return UE_SCALE * (np.asarray(p, dtype=np.float64) @ UE_FROM_GLTF.T)


def coordinate_mapping() -> Dict[str, Any]:
    return {
        "ue_from_gltf": UE_FROM_GLTF.tolist(),
        "scale": UE_SCALE,
        "note": "UE_cm = scale * ue_from_gltf @ gltf_m, i.e. (X,Y,Z)_UE = 100*(x,z,y)_glTF "
                "(RH Y-up metres -> LH Z-up cm), the same as UE's glTF importer "
                "(GLTFCore GLTF::ConvertVec3 + GltfUnitConversionMultiplier); "
                "GLB vertices are world-space, so frame actors sit at the origin.",
    }


def camera_to_ue(world_from_cam) -> Dict[str, Any]:
    """OpenCV world_from_cam -> UE CineCameraActor location (cm) + FRotator (deg).

    UE cameras look along +X with +Y right and +Z up. Forward = optical axis, right =
    image right, up = -image down, all mapped by ``UE_FROM_GLTF``. The rotator is
    extracted exactly like FMatrix::Rotator() (rows of FRotationMatrix = X, Y, Z axes).
    verified (UE source): Core/Private/Math/UnrealMath.cpp TMatrix::Rotator() and
    Core/Public/Math/RotationTranslationMatrix.h (axis rows used in the tests).
    """
    T = np.asarray(world_from_cam, dtype=np.float64)
    R = T[:3, :3]
    fwd = UE_FROM_GLTF @ R[:, 2]
    right = UE_FROM_GLTF @ R[:, 0]
    up = UE_FROM_GLTF @ -R[:, 1]
    fwd, right, up = (v / np.linalg.norm(v) for v in (fwd, right, up))
    pitch = math.atan2(fwd[2], math.hypot(fwd[0], fwd[1]))
    yaw = math.atan2(fwd[1], fwd[0])
    sy_axis = np.array([-math.sin(yaw), math.cos(yaw), 0.0])  # Y axis of FRotator(pitch, yaw, 0)
    roll = math.atan2(float(up @ sy_axis), float(right @ sy_axis))
    loc = world_to_ue(T[:3, 3])
    return {
        "location": [round(float(v), 4) for v in loc],
        "rotation": {"pitch": round(math.degrees(pitch), 5), "yaw": round(math.degrees(yaw), 5),
                     "roll": round(math.degrees(roll), 5)},
    }


def _unwrap(prev: float, cur: float) -> float:
    """cur + k*360 closest to prev, so Sequencer interpolation never spins the long way."""
    return cur + 360.0 * round((prev - cur) / 360.0)


def cine_camera(cam) -> Dict[str, Any]:
    """CineCamera filmback/lens reproducing the capture camera's FOV and principal point.

    verified (UE 5.8.4 MinimalViewInfo.calculate_projection_matrix):
      CameraFilmbackSettings.sensor_horizontal_offset / sensor_vertical_offset (UE 5.4+) shift
      the projection matrix z_plane by (-2*h_off/sw, -2*v_off/sh). In pixel-centre OpenCV
      coordinates the optical axis lands at NDC (2*(cx+0.5)/W - 1, 1 - 2*(cy+0.5)/H), so:
        sensor_horizontal_offset_mm = -sensor_width_mm  * ((cx + 0.5) / W - 0.5)
        sensor_vertical_offset_mm   = +sensor_height_mm * ((cy + 0.5) / H - 0.5)
    """
    focal = cam.fx * SENSOR_WIDTH_MM / cam.width
    sensor_h = cam.height * focal / cam.fy
    h_off = -SENSOR_WIDTH_MM * ((cam.cx + 0.5) / float(cam.width) - 0.5)
    v_off = sensor_h * ((cam.cy + 0.5) / float(cam.height) - 0.5)
    return {
        "horizontal_fov_deg": round(math.degrees(2 * math.atan(cam.width / (2.0 * cam.fx))), 5),
        "vertical_fov_deg": round(math.degrees(2 * math.atan(cam.height / (2.0 * cam.fy))), 5),
        "sensor_width_mm": SENSOR_WIDTH_MM,
        "sensor_height_mm": round(sensor_h, 6),
        "sensor_horizontal_offset_mm": round(h_off, 6),
        "sensor_vertical_offset_mm": round(v_off, 6),
        "principal_point_px": [round(float(cam.cx), 4), round(float(cam.cy), 4)],
        "focal_length_mm": round(focal, 6),
        "aspect": round(cam.width / float(cam.height), 6),
        "resolution": [int(cam.width), int(cam.height)],
    }


# ------------------------------------------------------------------- export
def take_id(take: Take) -> str:
    """Asset-safe take identifier (folder name: demo takes share take.name 'mock')."""
    raw = Path(take.root).resolve().name or take.name
    return re.sub(r"[^A-Za-z0-9_]", "_", raw) or "take"


def select_frames(plan, every: int = 1) -> Tuple[List[int], Dict[int, int]]:
    """Capture frames to export and plan-frame -> exported-frame mapping (nearest, ties lower)."""
    freeze = freeze_shots(plan)[0].capture_frame
    referenced = sorted({s.capture_frame for s in plan})
    every = max(1, int(every))
    exported = sorted({f for f in referenced if (f - freeze) % every == 0} | {freeze})
    mapping = {}
    for f in referenced:
        i = bisect_left(exported, f)
        cands = exported[max(0, i - 1):i + 1]
        mapping[f] = min(cands, key=lambda e: (abs(e - f), e))
    return exported, mapping


def texture_png(rgb: np.ndarray, max_width: int) -> bytes:
    im = Image.fromarray(rgb, "RGB")
    if 0 < max_width < im.width:
        im = im.resize((int(max_width), max(1, int(round(im.height * max_width / float(im.width))))),
                       Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def vertex_normals(positions: np.ndarray, faces: np.ndarray, toward=None) -> np.ndarray:
    """Area-weighted unit vertex normals of a CCW (glTF front-face) triangle mesh.

    Vertices without a usable normal point at ``toward`` (e.g. the capturing camera)
    or world +Y. Smooth normals let UE weld shared vertices (see gltf.py).
    """
    p = np.asarray(positions, dtype=np.float64).reshape(-1, 3)
    f = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    n = np.zeros_like(p)
    if len(f) and len(p):
        fn = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])  # |fn| = 2*area
        for c in range(3):
            n[:, c] = sum(np.bincount(f[:, k], weights=fn[:, c], minlength=len(p)) for k in range(3))
    length = np.linalg.norm(n, axis=1)
    bad = ~(length > 1e-18)
    if bad.any():
        if toward is not None:
            n[bad] = np.asarray(toward, dtype=np.float64) - p[bad]
        n[bad & ~(np.linalg.norm(n, axis=1) > 1e-18)] = (0.0, 1.0, 0.0)
        length = np.linalg.norm(n, axis=1)
    return (n / length[:, None]).astype(np.float32)


def frame_primitives(take: Take, frame: int, stride: int = 2, max_rel_jump: float = 0.05,
                     texture_width: int = 1024, normals: bool = True,
                     dedup_overlap: bool = False, overlap_tol: float = 0.06) -> List[Dict[str, Any]]:
    """World-space depth mesh (+ normals) + texture of every camera at ``frame``."""
    if not math.isfinite(float(overlap_tol)) or float(overlap_tol) < 0.0:
        raise ValueError("overlap_tol must be finite and >= 0, got %r" % (overlap_tol,))
    filtered_depths = [
        G.filter_depth_edges(take.read_depth_m(cam.id, frame), max_rel_jump)
        for cam in take.cameras
    ]
    prims = []
    for ci, (cam, depth) in enumerate(zip(take.cameras, filtered_depths)):
        verts, uvs, faces = G.mesh_from_depth(depth, cam.fx, cam.fy, cam.cx, cam.cy, stride, max_rel_jump)
        world = G.transform_points(cam.pose, verts)  # world == glTF
        vnorm = vertex_normals(world, faces, toward=cam.position) if (normals or dedup_overlap) else None
        if dedup_overlap and len(take.cameras) > 1 and len(faces) > 0:
            keep_v = view_angle_overlap_mask(
                ci, world, vnorm, take.cameras, filtered_depths, overlap_tol=overlap_tol
            )
            # Keep triangles where a majority of vertices (>=2/3) belong to this camera
            keep_f = keep_v[faces].sum(axis=1) >= 2
            faces = faces[keep_f]
            if len(faces):
                used = np.zeros(len(world), dtype=bool)
                used[faces.ravel()] = True
                remap = -np.ones(len(world), dtype=np.int64)
                remap[used] = np.arange(int(used.sum()))
                world = world[used]
                uvs = uvs[used]
                if vnorm is not None:
                    vnorm = vnorm[used]
                faces = remap[faces].astype(np.uint32)
            else:
                world = np.zeros((0, 3), dtype=np.float32)
                uvs = np.zeros((0, 2), dtype=np.float32)
                vnorm = np.zeros((0, 3), dtype=np.float32) if vnorm is not None else None
        prims.append({
            "name": cam.id,
            "positions": world.astype(np.float32),
            "normals": vnorm if normals else None,
            "indices": faces,
            "uvs": uvs,
            "texture_png": texture_png(take.read_rgb(cam.id, frame), texture_width),
        })
    return prims


def _bodies(take: Take, frames: List[int]) -> Optional[Dict[str, Any]]:
    info = take.body_info
    if not info:
        return None
    bones = [b for b in (info.get("bones") or []) if len(b) >= 2]
    n = len(info.get("names") or []) or (1 + max([max(b) for b in bones] or [-1]))
    per_frame_raw: Dict[int, List[Dict[str, Any]]] = {}
    id_order: List[int] = []
    seen_ids = set()
    for f in frames:
        blist = take.read_bodies(f) or []
        per_frame_raw[f] = blist
        for idx, b in enumerate(blist):
            raw_id = b.get("id")
            pid = int(idx if raw_id is None else raw_id)
            if pid not in seen_ids:
                seen_ids.add(pid)
                id_order.append(pid)
    if not id_order:
        return None

    fmt = info.get("format")
    names = info.get("names")
    people: List[Dict[str, Any]] = []
    for pid in id_order:
        p_frames: Dict[str, Any] = {}
        for f in frames:
            match = next(
                (b for idx, b in enumerate(per_frame_raw[f])
                 if int(idx if b.get("id") is None else b.get("id")) == pid),
                None,
            )
            if match is not None:
                kps = match.get("keypoints", [])
                p_frames[str(f)] = [None if kp is None else [round(float(v), 3) for v in world_to_ue(kp)] for kp in kps]
            else:
                p_frames[str(f)] = [None] * n
        people.append({
            "id": pid,
            "frames": p_frames,
            "retarget": retarget_frames(p_frames, fmt, names=names, in_ue_cm=True),
        })

    # Keep top-level frames & retarget for person 0 (full backward compatibility) + multi-person list
    return {
        "format": fmt,
        "bones": info.get("bones"),
        "names": names,
        "frames": people[0]["frames"],
        "retarget": people[0]["retarget"],
        "people": people,
    }


def export_unreal(take, out=None, stride: int = 2, max_rel_jump: float = 0.05, every: int = 1,
                  texture_width: int = 1024, mode: Optional[str] = None, orbit_deg: Optional[float] = None,
                  freeze: Optional[int] = None, orbit_seconds: float = 3.0, pitch: float = 0.0,
                  progress: bool = False, normals: bool = True,
                  dedup_overlap: bool = False, overlap_tol: float = 0.06) -> Dict[str, Any]:
    """Export GLB frames + manifest. ``take`` is a Take or a take directory. Returns the manifest."""
    if not isinstance(take, Take):
        take = Take.load(take)
    if take.frame_count <= 0 or not take.cameras:
        raise ValueError("take %s has no frames/cameras" % take.root)
    if not math.isfinite(float(overlap_tol)) or float(overlap_tol) < 0.0:
        raise ValueError("overlap_tol must be finite and >= 0, got %r" % (overlap_tol,))
    stride = max(1, int(stride))
    out_dir = Path(out) if out else Path(take.root) / "unreal"
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = default_mode(len(take.cameras))
    if orbit_deg is None:
        orbit_deg = default_orbit_deg(mode)

    plan = bullet_time_plan(take.frame_count, freeze, mode=mode, orbit_deg=orbit_deg, fps=take.fps,
                            orbit_seconds=orbit_seconds, pitch_deg=pitch)
    exported, mapping = select_frames(plan, every)
    freeze_frame = freeze_shots(plan)[0].capture_frame

    # GLB per exported capture frame (stale frames from a previous export are removed)
    keep = {"frame_%06d.glb" % f for f in exported}
    for old in frames_dir.glob("frame_*.glb"):
        if old.name not in keep:
            old.unlink()
    frames, total = [], 0
    for k, f in enumerate(exported):
        name = "frame_%06d" % f
        total += write_glb(frames_dir / (name + ".glb"),
                           frame_primitives(take, f, stride, max_rel_jump, texture_width, normals,
                                            dedup_overlap=dedup_overlap, overlap_tol=overlap_tol),
                           mesh_name=name)
        frames.append({"capture_frame": int(f), "file": "frames/%s.glb" % name})
        if progress and (k % 10 == 0 or k == len(exported) - 1):
            print("  frame %d/%d (capture %d)" % (k + 1, len(exported), f), flush=True)

    # plan with UE camera transforms (rotations unwrapped for smooth interpolation)
    ref = take.cameras[0].pose
    entries, prev = [], None
    for s in plan:
        cam = camera_to_ue(G.orbit_from_reference(ref, take.pivot, s.yaw_deg, s.pitch_deg))
        rot = cam["rotation"]
        if prev is not None:
            rot["yaw"] = round(_unwrap(prev["yaw"], rot["yaw"]), 5)
            rot["roll"] = round(_unwrap(prev["roll"], rot["roll"]), 5)
        prev = rot
        entries.append({"t": s.t, "capture_frame": mapping[s.capture_frame], "source_frame": s.capture_frame,
                        "phase": s.phase, "yaw_deg": round(s.yaw_deg, 4), "pitch_deg": round(s.pitch_deg, 4),
                        "camera": cam})

    tid = take_id(take)
    manifest = {
        "format": MANIFEST_FORMAT,
        "take": tid,
        "take_name": take.name,
        "fps": float(take.fps),
        "units": "cm",
        "frames": frames,
        "plan": entries,
        "plan_meta": {"mode": mode, "orbit_deg": float(orbit_deg), "freeze_frame": int(freeze_frame),
                      "pitch_deg": float(pitch), "orbit_seconds": float(orbit_seconds), "every": int(every),
                      "stride": int(stride), "max_rel_jump": float(max_rel_jump), "normals": bool(normals),
                      "dedup_overlap": bool(dedup_overlap), "overlap_tol": float(overlap_tol),
                      "cameras": [c.id for c in take.cameras]},
        "camera": cine_camera(take.cameras[0]),
        "pivot_ue": [round(float(v), 4) for v in world_to_ue(take.pivot)],
        "bodies": _bodies(take, exported),
        "coordinate_mapping": coordinate_mapping(),
        "content_path": "/Game/BulletTime/%s" % tid,
        "sequence_name": "LS_BulletTime_%s" % tid,
        "actor_prefix": "BT_%s_" % tid,
        "total_glb_bytes": int(total),
    }
    tmp = out_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    tmp.replace(out_dir / "manifest.json")
    return manifest


# --------------------------------------------------------------------- CLI
def register(subparsers) -> None:
    p = subparsers.add_parser("export-unreal", help="take -> glTF frames + Level Sequence manifest for Unreal")
    p.add_argument("--take", required=True, help="take directory (contains take.json)")
    p.add_argument("--out", default=None, help="output directory (default <take>/unreal)")
    p.add_argument("--stride", type=int, default=2, help="depth pixel stride of the mesh grid")
    p.add_argument("--max-rel-jump", type=float, default=0.05, help="relative depth jump that breaks the mesh")
    p.add_argument("--every", type=int, default=1, help="export every N-th pre/post playback frame")
    p.add_argument("--texture-width", type=int, default=1024, help="max texture width (px, never upscaled)")
    p.add_argument("--mode", choices=MODES, default=None, help="default: sweep (1 camera) / orbit (multi)")
    p.add_argument("--orbit-deg", type=float, default=None, help="sweep amplitude / orbit angle (deg)")
    p.add_argument("--freeze", type=int, default=None, help="capture frame to freeze on (default middle)")
    p.add_argument("--orbit-seconds", type=float, default=3.0)
    p.add_argument("--pitch", type=float, default=0.0, help="extra elevation during the freeze (deg)")
    p.add_argument("--no-normals", action="store_true",
                   help="omit vertex normals (~20%% smaller GLBs; UE then derives flat normals and welds fewer vertices)")
    p.add_argument("--dedup-overlap", action="store_true",
                   help="multi-camera: cull redundant interior triangles on overlapping surfaces using view angle")
    p.add_argument("--overlap-tol", type=float, default=0.06,
                   help="relative depth tolerance for multi-camera overlap culling (default 0.06)")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    try:
        take = Take.load(args.take)
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write("error: cannot load take %r (expected a folder with take.json): %s\n" % (args.take, exc))
        return 2
    try:
        m = export_unreal(take, out=args.out, stride=max(1, args.stride), max_rel_jump=args.max_rel_jump,
                          every=args.every, texture_width=args.texture_width, mode=args.mode,
                          orbit_deg=args.orbit_deg, freeze=args.freeze, orbit_seconds=args.orbit_seconds,
                          pitch=args.pitch, progress=True, normals=not args.no_normals,
                          dedup_overlap=getattr(args, "dedup_overlap", False),
                          overlap_tol=getattr(args, "overlap_tol", 0.06))
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write("error: export failed: %s\n" % exc)
        return 1
    out_dir = Path(args.out) if args.out else Path(take.root) / "unreal"
    script = Path(__file__).resolve().parent.parent / "unreal" / "import_bullet_time.py"
    print("wrote %d GLB frames (%.1f MB) + manifest (%d plan frames, %s) to %s"
          % (len(m["frames"]), m["total_glb_bytes"] / 1e6, len(m["plan"]), m["plan_meta"]["mode"], out_dir))
    print("in Unreal (Output Log, Cmd):  py \"%s\" \"%s\""
          % (script.as_posix(), (out_dir / "manifest.json").resolve().as_posix()))
    return 0
