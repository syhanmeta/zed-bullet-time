"""Produce a replay from a saved event. Keep the original available if a stage fails."""
import json
import os
from pathlib import Path
import subprocess

from PIL import Image, ImageOps

from .bundle import Take


def register(subparsers):
    p = subparsers.add_parser("highlight",help="Render a saved Director event")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--freeze",type=int)
    p.add_argument("--mode",choices=("video","ue","rig","orbit","pose","hybrid","dual-ue"),default="video")
    p.add_argument("--project",type=Path,default=Path(os.environ.get("BT_UE_PROJECT",
        "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject")))
    p.set_defaults(func=main)


def measured_surface(take,frame,path):
    """One depth view already gives connectivity. Avoid sparse voxel crossings."""
    from .geometry import mesh_from_depth,transform_points
    from .rig_quality import linear,write_mesh
    cam = take.cameras[0]
    depth = take.read_depth_m(cam.id,frame)
    rgb = take.read_rgb(cam.id,frame)
    stride = max(1,(cam.width+959)//960)
    xyz,uv,faces = mesh_from_depth(depth,cam.fx,cam.fy,cam.cx,cam.cy,
                                  stride=stride,max_rel_jump=.045)
    if not len(faces):
        raise ValueError("No valid depth surface at highlight frame")
    x,y = (uv*[cam.width,cam.height]).astype(int).T
    mesh = dict(positions=transform_points(cam.pose,xyz).astype("float32"),
                colors=linear(rgb[y,x]).astype("float32"),indices=faces)
    write_mesh(path,mesh,dict(frame=frame,cameras=1,source="measured_depth_grid",stride=stride))


def add_backdrop(take,frame,source):
    """Bridge sparse far-field lattice gaps with measured depth triangles away from the action."""
    import numpy as np
    from .geometry import mesh_from_depth, transform_points
    from .object_layers import join, subset
    from .rig_quality import linear, write_mesh
    from .virtual_rig import read_source
    parts = [read_source(source)]
    for cam in take.cameras:
        depth = take.read_depth_m(cam.id,frame)
        rgb = take.read_rgb(cam.id,frame)
        xyz,uv,faces = mesh_from_depth(depth,cam.fx,cam.fy,cam.cx,cam.cy,
                                      stride=max(2,cam.width//400),max_rel_jump=.045)
        if not len(faces):
            continue
        world = transform_points(cam.pose,xyz)
        far = np.linalg.norm(world-np.asarray(take.pivot),axis=1)>2.0
        keep = far[faces].all(axis=1)
        if not keep.any():
            continue
        x,y = (uv*[cam.width,cam.height]).astype(int).T
        parts.append(subset(dict(positions=world,colors=linear(rgb[y,x]),indices=faces),keep))
    if len(parts)==1:
        return source
    info = json.loads(source.with_suffix(".json").read_text(encoding="utf8"))
    info["backdrop_triangles"] = sum(len(a["indices"]) for a in parts[1:])
    path = source.with_name("arena.glb")
    write_mesh(path,join(parts),info)
    return path


def compose(take,index,directory,out):
    fps = take.fps
    files = sorted((directory/"png").glob("Fusion.*.png"))
    if not files:
        raise ValueError("no rendered frames")
    # Input and output share the capture rate. Slow the approach and landing around the cut.
    cmd = ["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pixel_format","rgb24",
           "-video_size","1280x720","-framerate",str(fps),"-i","-","-an","-c:v","libx264",
           "-pix_fmt","yuv420p","-crf","17","-movflags","+faststart",str(out)]
    from .highlight_time import plan,write
    from .take_review import metadata
    report = plan(take,index,metadata(take),False,len(files))
    def raw(i):
        rgb = take.read_rgb(take.cameras[0].id,i)
        return ImageOps.fit(Image.fromarray(rgb),(1280,720)).tobytes()
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        write(proc.stdin,report,files,raw)
    if proc.returncode:
        raise RuntimeError("highlight encoding failed")
    return report


def main(args):
    from .__main__ import main as stage
    take = Take.load(args.take)
    frame = args.freeze
    if frame is None:
        frame = take.extra.get("capture",{}).get("event_frame",take.frame_count//2)
    if not 0 <= frame < take.frame_count:
        raise ValueError("invalid highlight frame")
    if args.mode=="orbit" and len(take.cameras)<2:
        raise ValueError("360 requires a calibrated multi-camera take")
    if args.mode=="rig" and len(take.cameras)!=1:
        raise ValueError("AI rig requires one camera")
    out = args.out.resolve()
    if out.exists():
        raise ValueError("select a new output directory")
    out.mkdir(parents=True)
    base = ["--take",str(args.take.resolve())]
    freeze = ["--freeze",str(frame)]
    temp = out/"pending.mp4"

    def run(name,*options):
        print("DIRECTOR",name,flush=True)
        if stage([name]+base+list(options)):
            raise RuntimeError(name+" failed")

    cut_list = None
    if args.mode=="hybrid":
        from .dual_replay import render as dual_render
        cut_list = dual_render(take,frame,temp)
    elif args.mode=="video":
        run("export-video",*freeze,"--out",str(temp),"--width","960")
    else:
        mesh = out/"scene.glb"
        options = []
        if args.mode=="orbit":
            # Keep far surfaces connected when samples are farther apart than the default lattice.
            import numpy as np
            spacing = []
            for cam in take.cameras:
                depth = take.read_depth_m(cam.id,frame)
                if (depth>0).any():
                    spacing.append(np.percentile(depth[depth>0],80)/cam.fx)
            if len(spacing)<2:
                raise ValueError("360 requires depth from multiple cameras")
            voxel = float(np.clip(np.median(spacing)*1.35,.015,.055))
            options = ["--voxel",str(voxel)]
        if args.mode=="pose":
            from .pose_replay import pose_mesh
            pose_mesh(take,frame,mesh)
        elif args.mode in ("ue","dual-ue") and len(take.cameras)==1:
            measured_surface(take,frame,mesh)
        else:
            run("fuse",*freeze,"--out",str(mesh),*options)
        project = ["--project",str(args.project)]
        if args.mode=="orbit":
            mesh = add_backdrop(take,frame,mesh)
        if args.mode=="rig":
            run("virtual-rig",*project,"--mesh",str(mesh),"--out",str(out/"rig"))
            from .rig_quality import rejection
            qa = json.loads((out/"rig/rig_qa.json").read_text(encoding="utf8"))
            reason = rejection(qa)
            if reason:
                raise ValueError("AI rig rejected: "+reason)
            mesh = out/"rig/rig.glb"
        render = out/"render"
        degrees = {"ue":"18","orbit":"360","rig":"30","pose":"360","dual-ue":"18"}[args.mode]
        run("render-fusion",*project,"--mesh",str(mesh),"--out",str(render),
            "--seconds","3","--degrees",degrees)
        if args.mode=="dual-ue":
            from .dual_replay import render as dual_render
            cut_list = dual_render(take,frame,temp,render)
        else:
            cut_list = compose(take,frame,render,temp)
    if not temp.is_file() or temp.stat().st_size<100:
        raise RuntimeError("missing highlight video")
    if cut_list:
        (out/"timing.json").write_text(json.dumps(cut_list,indent=2),encoding="utf8")
    (out/"highlight.json").write_text(json.dumps(dict(frame=frame,mode=args.mode,
        source=str(args.take.resolve()),director=take.extra.get("capture",{}).get("director"))),encoding="utf8")
    temp.rename(out/"Highlight.mp4")
    print(out/"Highlight.mp4",flush=True)
    return 0
