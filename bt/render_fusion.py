"""Launch a dedicated UE editor for a fused still and render its camera move."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import uuid

from .bundle import Take
from .export_unreal import (MANIFEST_FORMAT, camera_to_ue, cine_camera, vertex_normals, _unwrap)
from .geometry import orbit_from_reference
from .gltf import accessor_array, read_glb, write_glb
from .timeline import bullet_time_plan


def prepare(root, mesh, out, seconds=3, degrees=None):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds must be positive")
    if degrees is not None and not 0 < degrees <= 360:
        raise ValueError("degrees must be in (0, 360]")
    take = Take.load(root)
    info = json.loads(mesh.with_suffix(".json").read_text(encoding="utf8"))
    frame = info["frame"]
    if info["cameras"] != len(take.cameras) or not 0 <= frame < take.frame_count:
        raise ValueError("fusion report does not match take")
    doc, data = read_glb(mesh)
    primitive, = doc["meshes"][0]["primitives"]
    attrs = primitive["attributes"]
    xyz = accessor_array(doc, data, attrs["POSITION"])
    colors = accessor_array(doc, data, attrs["COLOR_0"])
    faces = accessor_array(doc, data, primitive["indices"]).reshape(-1, 3)
    if (len(xyz), len(faces)) != (info["vertices"], info["triangles"]):
        raise ValueError("fusion geometry and report disagree")
    mode = "sweep" if len(take.cameras) == 1 and not info.get("pose_replay") else "orbit"
    rear_offset = None
    if info.get("rear_camera") and degrees is None:
        from .geometry import orbit_params
        from .bundle import CameraInfo
        rear_cam = CameraInfo(**info["rear_camera"])
        r,az,el = orbit_params(take.cameras[0].position,take.pivot)
        rr,ra,re = orbit_params(rear_cam.position,take.pivot)
        signed = (ra-az+180)%360-180
        if min(r,rr)<.1 or abs(signed)<1:
            raise ValueError("invalid camera baseline for an orbit")
        mode,degrees = "orbit",abs(signed)
        rear_offset = (signed/degrees,re-el,rr/r)
    if degrees is None:
        degrees = 18 if mode == "sweep" else 360
    cam = take.cameras[0]
    plan = []
    for shot in bullet_time_plan(take.frame_count, frame, mode=mode, orbit_deg=degrees,
                                 fps=take.fps, orbit_seconds=seconds,
                                 include_pre=False, include_post=False):
        if rear_offset:
            from dataclasses import replace
            sign,elevation,ratio = rear_offset
            fraction = shot.yaw_deg/degrees
            shot = replace(shot,yaw_deg=shot.yaw_deg*sign,pitch_deg=fraction*elevation)
            pose = orbit_from_reference(cam.pose,take.pivot,shot.yaw_deg,shot.pitch_deg,1+fraction*(ratio-1))
        else:
            pose = orbit_from_reference(cam.pose, info.get("pose_pivot",take.pivot), shot.yaw_deg, shot.pitch_deg)
        key = camera_to_ue(pose)
        if plan:
            for axis in ("yaw", "roll"):
                key["rotation"][axis] = _unwrap(plan[-1]["camera"]["rotation"][axis],
                                                key["rotation"][axis])
        plan.append(dict(shot.to_json(), camera=key))
    tag = "Fusion_" + uuid.uuid4().hex[:10]
    manifest = dict(format=MANIFEST_FORMAT, take=tag, fps=take.fps, camera=cine_camera(cam),
                    plan=plan, plan_meta=dict(freeze_frame=frame, mode=mode, orbit_deg=degrees),
                    frames=[dict(capture_frame=frame, file="Fused.glb")],
                    content_path="/Game/BulletTime/" + tag, sequence_name="LS_" + tag,
                    source_mesh=str(mesh.resolve()), fusion=info)
    out.mkdir(parents=True, exist_ok=False)
    write_glb(out / "Fused.glb", [dict(positions=xyz, colors=colors, indices=faces,
              normals=vertex_normals(xyz, faces))], mesh_name="Fused")
    if (mesh.name=="combined.glb" and info.get("rear_camera")) or (mesh.name=="scene.glb" and info.get("objects")):
        import numpy as np
        import re
        from .virtual_rig import read_source
        from .object_layers import join
        names = (["front","rear"] if mesh.name=="combined.glb" else
                 ["background"] + [r["name"] for r in info["objects"]])
        if mesh.name!="combined.glb" and (len(set(names)) != len(names) or any(
                not re.fullmatch(r"[0-9]+_(plane|surface)", n) for n in names[1:])):
            raise ValueError("invalid object names")
        parts = [read_source(mesh.with_name(n+".glb")) for n in names]
        merged = join(parts)
        if not all(np.array_equal(merged[k], a) for k,a in
                   (("positions",xyz), ("colors",colors), ("indices",faces))):
            raise ValueError("object layers disagree with scene")
        manifest["object_layers"] = []
        for i,(name,part) in enumerate(zip(names,parts)):
            part["normals"] = vertex_normals(part["positions"], part["indices"])
            file = "Layer_"+name+".glb"
            write_glb(out/file, [part], mesh_name="Layer_"+name)
            manifest["object_layers"].append(dict(capture_frame=i,file=file,name=name))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    return manifest


def default_editor():
    from .ue58 import roots
    choices = [root/"Engine/Binaries/Win64/UnrealEditor.exe" for root in roots()]
    return next((p for p in choices if p.is_file()),choices[0])


def register(subparsers):
    p = subparsers.add_parser("render-fusion", help="Render a fused GLB via Unreal 5.8 MRQ")
    p.add_argument("--take", type=Path, required=True)
    p.add_argument("--mesh", type=Path, required=True)
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--editor", type=Path, default=default_editor())
    p.add_argument("--seconds", type=float, default=3)
    p.add_argument("--degrees", type=float)
    p.add_argument("--out", type=Path)
    p.set_defaults(func=main)


def validate_frames(out, count):
    from PIL import Image
    frames = sorted((out / "png").glob("*.png"))
    if len(frames) != count:
        raise RuntimeError("incomplete MRQ output")
    for i, frame in enumerate(frames):
        if frame.name != "Fusion.%04d.png" % i:
            raise RuntimeError("non-contiguous MRQ output")
        with Image.open(frame) as image:
            if image.size != (1280, 720) or all(lo == hi for lo, hi in image.convert("RGB").getextrema()):
                raise RuntimeError("blank or wrong size: " + str(frame))
    return frames


def main(args):
    if not args.editor.is_file() or not args.project.is_file():
        raise ValueError("check --editor and --project")
    if json.loads(args.project.read_text(encoding="utf-8-sig"))["EngineAssociation"] != "5.8":
        raise ValueError("expected a UE 5.8 project")
    out = (args.out or args.mesh.parent / ("UE_" + uuid.uuid4().hex[:8])).resolve()
    m = prepare(args.take, args.mesh, out, args.seconds, args.degrees)
    return launch(args, out, m)


def launch(args, out, m):
    print(out, flush=True)
    scripts = Path(__file__).resolve().parents[1] / "unreal"
    for name in ("render_fusion", "import_bullet_time", "render_bullet_time", "highlight_library"):
        shutil.copyfile(scripts / (name + ".py"), out / (name + ".py"))
    env = dict(os.environ, BT_FUSION_DIR=str(out))
    env.pop("PYTHONPATH", None)
    cmd = [str(args.editor.resolve()), str(args.project.resolve()),
           "-ExecCmds=py __import__('runpy').run_path(__import__('os').environ['BT_FUSION_DIR']+'/render_fusion.py')",
           "-unattended", "-nosplash", "-nop4", "-NoSound", "-windowed",
           "-abslog=" + str(out / "editor.log")]
    if env.get("BT_DIRECTOR_POOL"):
        from .editor_pool import submit
        submit(env["BT_DIRECTOR_POOL"], out, cmd, env)
        result = subprocess.CompletedProcess(cmd,0)
    else:
        result = subprocess.run(cmd, env=env, timeout=1800)
    report = out / "render.json"
    if result.returncode or not report.exists():
        raise RuntimeError("UE failed; inspect " + str(out / "editor.log"))
    status = json.loads(report.read_text(encoding="utf8"))
    frames = validate_frames(out, len(m["plan"]))
    if not status["success"]:
        raise RuntimeError("incomplete MRQ output: " + str(report))
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-framerate", str(m["fps"]),
                        "-i", str(out / "png" / "Fusion.%04d.png"), "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-crf", "16", "-movflags", "+faststart",
                        str(out / "Fusion.mp4")], check=True)
    print("Rendered", len(frames), "frames to", out)
    return 0
