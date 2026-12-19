"""Experimental fixed-camera Unreal rig and masked novel view reconstruction."""
import json
from pathlib import Path
import numpy as np
from PIL import Image

from . import render_fusion
from .bundle import Take
from .export_unreal import camera_to_ue
from .geometry import orbit_from_reference


def rig_plan(take, frame, arc):
    if not 0 < arc <= 60:
        raise ValueError("rig half-angle must be in (0,60]")
    plan = []
    for i, step in enumerate(list(range(-6,0)) + list(range(1,7))):
        yaw = step * arc / 6
        pose = orbit_from_reference(take.cameras[0].pose, take.pivot, yaw, 0)
        plan.append(dict(t=i, capture_frame=frame, phase="freeze", yaw_deg=yaw, pitch_deg=0,
                         world_from_cam=pose.tolist(), camera=camera_to_ue(pose)))
    return plan


def render(args, mesh, out, angles=None):
    m = render_fusion.prepare(args.take, mesh, out)
    m["plan"] = rig_plan(Take.load(args.take), m["fusion"]["frame"], args.arc)
    if angles is not None:
        take = Take.load(args.take)
        template = m["plan"][0]
        m["plan"] = []
        for i, yaw in enumerate(angles):
            pose = orbit_from_reference(take.cameras[0].pose, take.pivot, yaw, 0)
            m["plan"].append(dict(template, t=i, yaw_deg=yaw, world_from_cam=pose.tolist(),
                                  camera=camera_to_ue(pose)))
    m["virtual_rig"] = True
    m["plan_meta"].update(mode="rig", orbit_deg=args.arc)
    (out/"manifest.json").write_text(json.dumps(m,indent=2), encoding="utf8")
    render_fusion.launch(args,out,m)
    return m


def register(subparsers):
    p = subparsers.add_parser("virtual-rig", help="Experimental 12-camera reconstruction")
    p.add_argument("--take", type=Path, required=True)
    p.add_argument("--mesh", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--editor", type=Path, default=Path.home() /
                   "Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe")
    p.add_argument("--arc", type=float, default=30)
    p.add_argument("--expand-to", type=float, help="repeat using the first rig mesh at a wider half-angle")
    p.add_argument("--quality-passes", type=int, choices=range(4), default=0,
                   help="adaptive correction passes on the final rig only")
    p.add_argument("--sweep", action="store_true", help="also render matched four-second sweeps")
    p.set_defaults(func=main)


def main(args):
    from .comfy_client import ComfyClient
    from .comfy_workflows import lama_inpaint_workflow, moge_3d_workflow
    args.out = args.out.resolve()
    take = Take.load(args.take)
    if len(take.cameras) != 1:
        raise ValueError("experimental rig expects a single camera take")
    if not args.editor.is_file() or not args.project.is_file():
        raise ValueError("check --editor and --project")
    if json.loads(args.project.read_text(encoding="utf-8-sig"))["EngineAssociation"] != "5.8":
        raise ValueError("expected a UE 5.8 project")
    if args.out.exists():
        raise ValueError("choose a new --out directory")
    if not 0 < args.arc <= 60 or (args.expand_to is not None and not args.arc < args.expand_to <= 60):
        raise ValueError("require 0 < arc < expand-to <= 60 degrees")
    client = ComfyClient("http://127.0.0.1:8188")
    client.check_nodes(lama_inpaint_workflow("probe.png"))
    client.check_nodes(moge_3d_workflow("probe.png"))
    if args.expand_to is None:
        run_round(args)
    else:
        expand(args)
    return 0


def expand(args):
    from copy import copy
    first = copy(args)
    first.out = args.out/"inner"
    first.sweep = False
    first.quality_passes = 0
    first.expand_to = None
    second = copy(args)
    second.mesh = run_round(first)
    second.arc = args.expand_to
    second.expand_to = None
    run_round(second)
    if args.sweep:
        baseline = copy(args)
        baseline.out = args.out/"sweep_original"
        baseline.seconds, baseline.degrees = 4, args.expand_to
        render_fusion.main(baseline)
        compare(args.out, "sweep_original", "sweep_after", "overall")
        expansion_report(args.out)


def expansion_report(root):
    """Audit the three sweeps, including intermediate angles outside the inner rig."""
    stages = ("sweep_original", "sweep_before", "sweep_after")
    manifests = [json.loads((root/d/"manifest.json").read_text(encoding="utf8")) for d in stages]
    plan = manifests[0]["plan"]
    if any(m["plan"] != plan or m["camera"] != manifests[0]["camera"] for m in manifests):
        raise ValueError("sweeps must use identical cameras")
    source = read_source(root/stages[0]/"Fused.glb")
    for stage in stages[1:]:
        current = read_source(root/stage/"Fused.glb")
        for key, array in source.items():
            if not np.array_equal(array, current[key][:len(array)]):
                raise ValueError("source mesh changed: " + key)
    yaw = np.array([f["yaw_deg"] for f in plan])
    limit = manifests[-1]["plan_meta"]["orbit_deg"]
    zones = {"all":np.ones(len(yaw),bool), "left_outer":yaw < -limit*2/3,
             "right_outer":yaw > limit*2/3}
    rows = {}
    for stage in stages:
        values = []
        for frame in plan:
            with Image.open(root/stage/"png"/("Fusion.%04d.png" % frame["t"])) as im:
                values.append(float(np.mean(np.asarray(im.getchannel("A")) > 127)))
        a = np.array(values)
        rows[stage] = {k:float(a[v].mean()) for k,v in zones.items() if v.any()}
        rows[stage]["minimum"] = float(a.min())
    result = dict(original_geometry_preserved=True, outer_threshold_deg=limit*2/3, coverage=rows)
    (root/"expansion.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    return result


def run_round(args):
    from argparse import Namespace
    take = Take.load(args.take)
    m = render(args,args.mesh,args.out/"before")
    generate_views(args.out,m,take.cameras[0])
    mesh = reconstruct(args,m)
    render(args,mesh,args.out/"after")
    compare(args.out, "before", "after", "rig_qa")
    if getattr(args, "quality_passes", 0):
        from .rig_quality import refine
        mesh = refine(args,args.out,args.out/"quality",args.quality_passes)
    if args.sweep:
        jobs = [("sweep_before",args.mesh),("sweep_after",mesh)]
        quality = getattr(args,"quality_passes",0)
        if quality:
            jobs.append(("sweep_unrefined",args.out/"rig.glb"))
        for name, file in jobs:
            options = Namespace(**vars(args))
            options.mesh, options.out = file, args.out/name
            options.seconds, options.degrees = 4, args.arc
            render_fusion.main(options)
        if quality:
            from .rig_quality import validate_sweep
            folder = args.out/"quality"
            before, after = (args.out/"sweep_unrefined").resolve(), (args.out/"sweep_after").resolve()
            report = compare(folder,before,after,"sweep")
            if validate_sweep(args.out,folder,before,after,report):
                after.rename(args.out/"sweep_rejected")
                before.rename(after)
        compare(args.out, "sweep_before", "sweep_after", "sweep_qa")
    return mesh


def generate_views(root, manifest, cam):
    from .comfy_client import ComfyClient
    from .comfy_stage import upload_rgba, png_bytes, decode_rgb, fit_result
    from .comfy_workflows import lama_inpaint_workflow, moge_3d_workflow
    client = ComfyClient("http://127.0.0.1:8188")
    size = (cam.width, cam.height)
    for stage in ("fill","depth"):
        for item in manifest["plan"]:
            i = item["t"]
            folder = root / ("view_%02d" % i)
            folder.mkdir(exist_ok=True)
            tag = "bt_%s_%02d" % (manifest["take"],i)
            out = folder/"filled.png"
            if stage == "fill":
                if out.exists():
                    continue
                with Image.open(root/"before/png"/("Fusion.%04d.png" % i)) as source:
                    if "A" not in source.getbands():
                        raise ValueError("MRQ alpha required")
                    rgba = np.asarray(source.resize(size,Image.BILINEAR))
                mask = rgba[:,:,3] < 128
                rgb = rgba[:,:,:3]
                if mask.mean() > .60:
                    raise ValueError("too little source coverage for a reliable fill")
                Image.fromarray(rgb).save(folder/"rgb.png")
                Image.fromarray(mask.astype(np.uint8)*255).save(folder/"mask.png")
                composite = rgb.copy()
                if mask.any():
                    upload = upload_rgba(rgb,mask)
                    name = client.upload_image(png_bytes(upload), tag+"_mask.png")
                    wf = lama_inpaint_workflow(name, filename_prefix=tag+"_fill")
                    data = client.run(wf)[0]
                    result = fit_result(decode_rgb(data),upload.shape[:2],(cam.height,cam.width))
                    composite[mask] = result[mask]
                Image.fromarray(composite).save(out)
            else:
                if (folder/"estimate.glb").exists():
                    continue
                name = client.upload_image(out.read_bytes(), tag+"_filled.png")
                wf = moge_3d_workflow(name, fov_x_degrees=manifest["camera"]["horizontal_fov_deg"],
                                      filename_prefix=tag+"_moge")
                res = client.run_outputs(wf)
                for key,part in zip(("estimate.png","normal_ai.png"), res["images"]):
                    (folder/key).write_bytes(part["bytes"])
                (folder/"estimate.glb").write_bytes(res["3d"][0]["bytes"])
            print(stage, i, item["yaw_deg"], flush=True)


def read_source(path):
    from .gltf import read_glb, accessor_array
    doc, data = read_glb(path)
    prim, = doc["meshes"][0]["primitives"]
    attrs = prim["attributes"]
    return dict(positions=accessor_array(doc,data,attrs["POSITION"]),
                colors=accessor_array(doc,data,attrs["COLOR_0"]),
                indices=accessor_array(doc,data,prim["indices"]).reshape(-1,3))


def geometry_pass(mesh, pose, cam, face_ids=False):
    """Rasterize GLB front faces with perspective-correct optical Z and world normals."""
    from .geometry import transform_points, invert_pose
    xyz = transform_points(invert_pose(pose), mesh["positions"])
    width, height = cam.width, cam.height
    pixels = xyz[:,:2] / xyz[:,2:3].clip(.01) * [cam.fx,cam.fy] + [cam.cx,cam.cy]
    faces = mesh["indices"]
    depth = np.full(height*width, np.inf)
    normal = np.zeros((height*width,3),np.float32)
    if face_ids:
        owner = np.full(height*width,-1,np.int32)
    start, batch = 0, 8192
    while start < len(faces):
        f = faces[start:start+batch]
        tri = pixels[f]
        lo = np.maximum(np.ceil(tri.min(1)), 0).astype(int)
        hi = np.minimum(np.floor(tri.max(1)), [width-1,height-1]).astype(int)
        dims = hi-lo+1
        a,b,c = tri.transpose(1,0,2)
        bx,by = (b-a).T
        cx,cy = (c-a).T
        det = bx*cy-by*cx
        good = (det < -1e-9) & (xyz[f,2].min(1)>.01) & (dims.min(1)>0)
        sizes = np.where(good,dims[:,0]*dims[:,1],0)
        if sizes.sum() > 1000000 and batch > 1:
            batch //= 2
            continue
        start += len(f)
        batch = min(8192,batch*2)
        ids = np.repeat(np.arange(len(f)),sizes)
        if not len(ids):
            continue
        offset = np.arange(len(ids)) - (np.cumsum(sizes)-sizes)[ids]
        x = lo[ids,0] + offset%dims[ids,0]
        y = lo[ids,1] + offset//dims[ids,0]
        dx,dy = x-a[ids,0],y-a[ids,1]
        u = (dx*cy[ids]-dy*cx[ids])/det[ids]
        v = (dy*bx[ids]-dx*by[ids])/det[ids]
        ok = (u>=-1e-8)&(v>=-1e-8)&(u+v<=1+1e-8)
        t = ids[ok]
        z = 1 / ((np.column_stack((1-u[ok]-v[ok],u[ok],v[ok])) / xyz[f[t],2]).sum(1))
        pixel = y[ok]*width+x[ok]
        np.minimum.at(depth,pixel,z)
        visible = z == depth[pixel]
        if face_ids:
            owner[pixel[visible]] = start-len(f)+t[visible]
        p,q,r = mesh["positions"][f[t[visible]]].transpose(1,0,2)
        n = np.cross(q-p,r-p)
        normal[pixel[visible]] = n / np.linalg.norm(n,axis=1,keepdims=True).clip(1e-12)
    depth[~np.isfinite(depth)] = 0
    if face_ids:
        return depth.reshape(height,width).astype(np.float32), owner.reshape(height,width)
    return depth.reshape(height,width).astype(np.float32), normal.reshape(height,width,3)


def estimate_views(root, m, cam, mesh):
    from .fusion import moge_grid
    from .depth_completion import guided_resize, calibrate
    from .bundle import save_u16_png, encode_depth
    views = []
    for entry in m["plan"]:
        folder = root / ("view_%02d" % entry["t"])
        pose = np.array(entry["world_from_cam"])
        rgb = np.asarray(Image.open(folder/"filled.png").convert("RGB"))
        mask = np.asarray(Image.open(folder/"mask.png"))>0
        ref, normal = geometry_pass(mesh, pose, cam)
        save_u16_png(folder/"source_mm.png", encode_depth(ref))
        Image.fromarray(((normal+1)*127.5).astype(np.uint8)).save(folder/"normal_world.png")
        pred = guided_resize(moge_grid(folder/"estimate.glb"),rgb)
        try:
            depth, info = calibrate(pred,np.where(mask,0,ref))
        except ValueError as exc:
            depth = np.zeros_like(ref)
            info = dict(rejected=str(exc))
        info["yaw"] = entry["yaw_deg"]
        info["mask_agreement"] = float(np.mean((ref==0)==mask))
        if info["mask_agreement"] < .95:
            raise ValueError("UE camera and projection disagree")
        print("calibrated",entry["t"],info.get("rejected","ok"), flush=True)
        save_u16_png(folder/"estimate_mm.png", encode_depth(depth))
        views.append(dict(pose=pose, rgb=rgb, mask=mask, ref=ref, depth=depth, stats=info))
    return views


def project(points, pose, cam):
    from .geometry import invert_pose, transform_points
    x,y,z = transform_points(invert_pose(pose),points).T
    u = np.rint(cam.fx*x/z.clip(.01)+cam.cx).astype(int)
    v = np.rint(cam.fy*y/z.clip(.01)+cam.cy).astype(int)
    ok = (z>.01)&(u>=0)&(v>=0)&(u<cam.width)&(v<cam.height)
    return ok, v.clip(0,cam.height-1), u.clip(0,cam.width-1), z


def consensus(views, i, cam, base):
    from .geometry import transform_points, unproject_depth
    view = views[i]
    depth = np.where(view["mask"] & (view["ref"]==0),view["depth"],0)
    xyz, valid = unproject_depth(depth,cam.fx,cam.fy,cam.cx,cam.cy)
    pts = transform_points(view["pose"],xyz)
    support = np.zeros(len(pts),np.int32)
    conflict = np.zeros(len(pts),bool)
    colors = view["rgb"][valid].astype(float)
    source = colors.copy()
    for other in views + [base]:
        if other is view:
            continue
        ok,y,x,z = project(pts,other["pose"],cam)
        ref = other["ref"][y,x]
        # Do not add anything in front of a known surface.
        conflict |= ok & (ref>0) & (z<ref+.003)
        if other is base:
            continue
        match = ok & (ref==0) & other["mask"][y,x]
        match &= abs(other["depth"][y,x]-z) < .05*z
        other_color = other["rgb"][y,x].astype(float)
        match &= np.max(abs(other_color-source),axis=1)<40
        support += match
        colors[match] += other_color[match]
    keep = ~conflict & (support>=1)
    depth[valid] *= keep
    rgb = view["rgb"].copy()
    rgb[valid] = np.rint(colors/(1+support[:,None])).astype(np.uint8)
    return depth,rgb


def extend(mesh, views, cam, base, root):
    from .depth_completion import add_front_layer
    from .geometry import render_points
    # Inner views first. Reproject accepted patches into later cameras to
    # suppress duplicate sheets rather than stacking twelve independent meshes.
    added = []
    original = len(mesh["positions"])
    for i in sorted(range(len(views)),key=lambda i:abs(views[i]["stats"]["yaw"])):
        view = views[i]
        depth, rgb = consensus(views,i,cam,base)
        stats = view["stats"]
        stats["supported"] = int((depth>0).sum())
        if added and stats["supported"]:
            pts = np.concatenate(added)
            existing = render_points(pts,np.zeros((len(pts),3),np.uint8),view["pose"],
                                     cam.fx,cam.fy,cam.cx,cam.cy,cam.width,cam.height,splat=1)[1]
            depth[existing>0] = 0
        # Keep generated colours on their own vertices, leaving original faces intact.
        n = add_front_layer(mesh,(cam,view["pose"],depth,rgb))
        if n:
            idx = np.unique(mesh["indices"][-n:])
            added.append(mesh["positions"][idx])
        stats["new_faces"] = n
        Image.fromarray((depth>0).astype(np.uint8)*255).save(root/("view_%02d"%i)/"accepted.png")
    if len(mesh["positions"]) == original:
        raise ValueError("no mutually supported additions")


def reconstruct(args,m):
    from .gltf import write_glb
    take = Take.load(args.take)
    cam = take.cameras[0]
    mesh = read_source(args.out/"before/Fused.glb")
    views = estimate_views(args.out,m,cam,mesh)
    ref,_ = geometry_pass(mesh,cam.pose,cam)
    measured = take.read_depth_m(cam.id,m["fusion"]["frame"])
    base = dict(pose=cam.pose,ref=np.where(measured>0,measured,ref))
    extend(mesh,views,cam,base,args.out)
    report = dict(m["fusion"], vertices=len(mesh["positions"]), triangles=len(mesh["indices"]),
                  original_triangles=m["fusion"]["triangles"], rig_views=[v["stats"] for v in views])
    output = args.out/"rig.glb"
    write_glb(output,[mesh])
    output.with_suffix(".json").write_text(json.dumps(report,indent=2),encoding="utf8")
    print("triangles",report["original_triangles"],"->", report["triangles"],flush=True)
    return output


def compare(root, before, after, name):
    """Compare matching UE alpha coverage and changes to previously visible RGB."""
    import shutil
    import subprocess
    dirs = [root/before, root/after]
    manifests = [json.loads((d/"manifest.json").read_text(encoding="utf8")) for d in dirs]
    m = manifests[0]
    if any(m[k] != manifests[1][k] for k in ("camera","plan","fps")):
        raise ValueError("mismatched UE camera plans")
    rows = []
    for item in m["plan"]:
        filename = "Fusion.%04d.png" % item["t"]
        a,b = [np.asarray(Image.open(d/"png"/filename)) for d in dirs]
        valid, filled = a[:,:,3]>127, b[:,:,3]>127
        diff = abs(a[:,:,:3].astype(np.int16)-b[:,:,:3]).mean(axis=2)
        rows.append(dict(yaw=item["yaw_deg"],before=float(valid.mean()),after=float(filled.mean()),
                         lost=float((valid & ~filled).mean()),rgb_mae=float(diff[valid].mean())))
    report = {key:float(np.mean([r[key] for r in rows])) for key in ("before","after","lost","rgb_mae")}
    print(name,report,flush=True)
    report["frames"] = rows
    (root/(name+".json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    if shutil.which("ffmpeg") and all((d/"Fusion.mp4").exists() for d in dirs):
        subprocess.run(["ffmpeg","-v","error","-n","-i",str(dirs[0]/"Fusion.mp4"),
                        "-i",str(dirs[1]/"Fusion.mp4"),"-filter_complex","[0:v][1:v]hstack=inputs=2,scale=1920:540",
                        "-c:v","libx264","-crf","16","-pix_fmt","yuv420p","-movflags","+faststart",
                        str(root/(name+".mp4"))],check=True)
    return report
