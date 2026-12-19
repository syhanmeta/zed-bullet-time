"""Prompted object layers, local planar completion and independent GLB exports."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from .bundle import Take
from .geometry import mesh_from_depth, transform_points
from .matte import dilate, erode
from .rig_quality import linear, load, save, write_mesh
from .virtual_rig import geometry_pass, project, read_source

MODEL = Path.home()/"BulletTime/models/SlimSAM-77"
WORKER = Path(__file__).resolve().parents[1]/"tools/slimsam_boxes.py"


def sam_masks(rgb, boxes, folder, python, model):
    if not boxes:
        return []
    h,w = rgb.shape[:2]
    if any(not (0<=x<x2<w and 0<=y<y2<h) for x,y,x2,y2 in boxes):
        raise ValueError("boxes must be inside the reference RGB frame")
    if not python.is_file() or not (model/"model.safetensors").is_file():
        raise ValueError("check --sam-python and --sam-model or supply PNG masks")
    if model == MODEL:
        digest = hashlib.sha256((model/"model.safetensors").read_bytes()).hexdigest()
        if digest != "b0ee221e3d33935807a820c157fec81a537b3b9979edc88b148a8dae8bbdd5d2":
            raise ValueError("unexpected SlimSAM checkpoint")
    env = dict(os.environ,HF_HUB_OFFLINE="1")
    env.pop("PYTHONPATH",None)
    Image.fromarray(rgb).save(folder/"source.png")
    subprocess.run([str(python),str(WORKER),str(model),str(folder/"source.png"),
                    json.dumps(boxes),str(folder)],env=env,check=True,timeout=240)
    scores = load(folder/"sam_scores.json")
    result = []
    for i,(x,y,x2,y2) in enumerate(boxes):
        m = np.asarray(Image.open(folder/("sam_%02d_%d.png"%(i,np.argmax(scores[i])))))>0
        if m[y:y2+1,x:x2+1].sum()<.85*m.sum():
            raise ValueError("mask extends outside box; supply a corrected PNG")
        result.append(m)
    return result


def rays(cam):
    y,x = np.indices((cam.height,cam.width))
    return np.stack(((x-cam.cx)/cam.fx,(y-cam.cy)/cam.fy,np.ones_like(x)),axis=2)


def fit_plane(grid, z, mask, threshold=.025):
    """RANSAC inverse camera Z = a*x + b*y + c. Fit in metres."""
    valid = mask & np.isfinite(z) & (z>.05)
    pts = grid[valid]
    depth = z[valid]
    if len(pts)<60:
        raise ValueError("too few samples for a plane")
    rng = np.random.default_rng(42)
    subset = rng.choice(len(pts),min(4000,len(pts)),replace=False)
    a,b = pts[subset], depth[subset]
    best = 0
    model = None
    for _ in range(160):
        idx = rng.choice(len(a),3,replace=False)
        try:
            beta = np.linalg.solve(a[idx],1/b[idx])
        except np.linalg.LinAlgError:
            continue
        votes = np.count_nonzero(abs((a@beta)*b-1)<threshold)
        if votes>best:
            best,model = votes,beta
    if model is None:
        raise ValueError("degenerate plane")
    for _ in range(3):
        inliers = abs((pts@model)*depth-1)<threshold
        if inliers.sum()<max(40,len(pts)*.45):
            raise ValueError("no reliable planar surface; use surface mode")
        model = np.linalg.lstsq(pts[inliers],1/depth[inliers],rcond=None)[0]
    plane = 1/(grid@model).clip(.01)
    return plane,dict(samples=len(pts),inliers=int(inliers.sum()),
                      median_inlier_mm=float(np.median(abs(plane[valid][inliers]-depth[inliers]))*1000),
                      inverse_z=model.tolist())


def layer(cam, z, rgb, mask):
    xyz,uv,faces = mesh_from_depth(np.where(mask,z,0),cam.fx,cam.fy,cam.cx,cam.cy,
                                    stride=1,max_rel_jump=.05)
    if not len(faces):
        raise ValueError("empty object mesh")
    x,y = (uv*[cam.width,cam.height]).astype(int).T
    return dict(positions=transform_points(cam.pose,xyz),indices=faces,colors=linear(rgb[y,x]))


def subset(mesh, keep):
    ids,faces = np.unique(mesh["indices"][keep].ravel(),return_inverse=True)
    return dict(positions=mesh["positions"][ids],colors=mesh["colors"][ids],
                indices=faces.reshape(-1,3))


def panel_shell(mesh, thickness):
    """Extrude along the plane normal. Boundary edges get a separate dark bevel strip."""
    v = mesh["positions"]
    faces = mesh["indices"].astype(np.int64)
    a,b,c = v[faces].transpose(1,0,2)
    normal = np.cross(b-a,c-a).sum(axis=0)
    norm = np.linalg.norm(normal)
    if norm < 1e-10 or not 0 < thickness <= .10:
        raise ValueError("invalid panel normal or thickness (0..100 mm)")
    back = v - thickness*normal/norm
    edges = faces[:,[0,1,1,2,2,0]].reshape(-1,2)
    _, first, counts = np.unique(np.sort(edges,axis=1),axis=0,return_index=True,return_counts=True)
    boundary = edges[first[counts==1]]
    ids,pairs = np.unique(boundary.ravel(),return_inverse=True)
    i,j = pairs.reshape(-1,2).T+2*len(v)
    walls = np.vstack((np.column_stack((j,i,i+len(ids))),np.column_stack((j,i+len(ids),j+len(ids)))))
    casing = np.tile(linear(np.array([32,35,39])),(len(v)+2*len(ids),1))
    return dict(positions=np.vstack((v,back,v[ids],back[ids])),
                colors=np.vstack((mesh["colors"],casing)),
                indices=np.vstack((faces,faces[:,::-1]+len(v),walls)))


def join(parts):
    lengths = [len(part["positions"]) for part in parts]
    mesh = {k:np.vstack([a[k] for a in parts]) for k in ("positions","colors")}
    mesh["indices"] = np.vstack([a["indices"].astype(np.int64)+int(offset)
                                 for a,offset in zip(parts,np.cumsum([0]+lengths[:-1]))])
    return mesh


def fill_background(image, mask, dest, local):
    from .comfy_stage import pushpull_fill,upload_rgba,png_bytes,decode_rgb,fit_result
    if local:
        filled = pushpull_fill(image,~mask)
    else:
        from .comfy_client import ComfyClient
        from .comfy_workflows import lama_inpaint_workflow
        client = ComfyClient("http://127.0.0.1:8188")
        upload = upload_rgba(image,mask)
        tag = "bt_layers_"+hashlib.sha256(upload.tobytes()).hexdigest()[:16]
        name = client.upload_image(png_bytes(upload),tag+".png")
        data = client.run(lama_inpaint_workflow(name,filename_prefix=tag))[0]
        filled = fit_result(decode_rgb(data),upload.shape[:2],image.shape[:2])
    final = np.where(mask[:,:,None],filled,image)
    Image.fromarray(final).save(dest/"background.png")
    return final


def protect_depth(part, cam, measured):
    """Remove synthetic faces occluding valid reference depths, including shell edges."""
    part = dict(part,positions=part["positions"].astype(np.float32))
    dropped = 0
    for _ in range(12):
        z, ids = geometry_pass(part,cam.pose,cam,face_ids=True)
        bad = (ids>=0)&(measured>0)&(z<measured-.015)
        if not bad.any():
            return part,dropped
        keep = np.ones(len(part["indices"]),bool)
        keep[ids[bad]] = False
        dropped += int((~keep).sum())
        if not keep.any():
            break
        part = subset(part,keep)
    raise ValueError("depth conflict; revise mask or omit panel thickness")


def depth_stats(depth, measured):
    valid = (measured>0) & (depth>0)
    return dict(matched=int(valid.sum()), missing=int(((measured>0)&~valid).sum()),
                nearer_15mm=int((valid & (depth<measured-.015)).sum()),
                farther_15mm=int((valid & (depth>measured+.015)).sum()))


def reconstruct(args):
    take = Take.load(args.take)
    cam = take.cameras[0]
    meta = load(args.mesh.with_suffix(".json"))
    frame = meta["frame"]
    if len(take.cameras)!=1 or meta["cameras"]!=1 or not 0<=frame<take.frame_count:
        raise ValueError("select a matching single-camera take and fusion mesh")
    rgb = take.read_rgb(cam.id,frame)
    measured = take.read_depth_m(cam.id,frame)
    mesh = read_source(args.mesh)
    if len(mesh["positions"])!=meta["vertices"] or len(mesh["indices"])!=meta["triangles"]:
        raise ValueError("GLB and fusion metadata disagree")
    z,_ = geometry_pass(mesh,cam.pose,cam)
    grid = rays(cam)
    out = args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    boxes = args.plane + args.surface
    masks = sam_masks(rgb,boxes,out,args.sam_python,args.sam_model)
    modes = ["plane"]*len(args.plane)+["surface"]*len(args.surface)
    for mode,path in args.mask:
        if mode not in ("plane","surface"):
            raise ValueError("mask mode must be plane or surface")
        masks.append(np.asarray(Image.open(path).convert("L"))>127)
        modes.append(mode)
    if not masks:
        raise ValueError("specify --plane, --surface or --mask")
    selected = np.zeros_like(measured,bool)
    protected = np.zeros_like(selected)
    parts, records = [], []
    for i,(mode,mask) in enumerate(zip(modes,masks)):
        if mask.shape!=selected.shape or mask.sum()<100:
            raise ValueError("empty or incorrectly sized mask")
        mask = mask & ~selected
        if mask.sum()<100:
            raise ValueError("object hidden by earlier masks")
        selected |= mask
        name = "%02d_%s"%(i+1,mode)
        Image.fromarray(mask.astype(np.uint8)*255).save(out/(name+".png"))
        core = erode(mask,3)
        info = dict(name=name,pixels=int(mask.sum()),measured=int((mask&(measured>0)).sum()))
        if mode=="plane":
            fraction = (core&(measured>0)).sum()/max(1,core.sum())
            use_sensor = fraction >= .6
            source = measured if use_sensor else z
            depth,fit = fit_plane(grid,source,core)
            median = np.median(source[core&(source>0)])
            if np.any((depth[mask]<.3*median)|(depth[mask]>3*median)):
                raise ValueError("unstable plane; use surface mode")
            info.update(fit=fit,source="ZED" if use_sensor else "input mesh estimate")
        else:
            depth = np.where(measured>0,measured,z)
            info.update(source="ZED and mesh")
        protected |= mask & (measured>0) & (abs(depth-measured)>.015)
        part = layer(cam,depth,rgb,mask)
        if mode=="plane" and args.panel_mm:
            part = panel_shell(part,args.panel_mm*.001)
            info.update(estimated_thickness_mm=args.panel_mm,back="synthetic dark casing")
        part,info["clipped_faces"] = protect_depth(part,cam,measured)
        parts.append(part)
        records.append(info)
    if selected.mean()>.65:
        raise ValueError("insufficient background for extrapolation")
    # Remove the previously fused front and rear surfaces only along selected rays.
    inside,v,u,_ = project(mesh["positions"],cam.pose,cam)
    replace = selected & ~dilate(protected,1)
    # Keep conflicting measured surfaces at their original depth even inside a SAM box.
    remove = (inside & replace[v,u])[mesh["indices"]].any(1)
    background = subset(mesh,~remove)
    region = dilate(selected,3)
    ring = dilate(selected,40) & ~region
    wall,fit = fit_plane(grid,measured,ring,.04)
    median = np.median(measured[ring&(measured>0)])
    if np.any((wall[region]<median*.5)|(wall[region]>median*2)):
        raise ValueError("unstable background extrapolation")
    clean = fill_background(rgb,region,out,args.local_fill)
    patch = layer(cam,wall,clean,region)
    patch,fit["clipped_faces"] = protect_depth(patch,cam,measured)
    background = join([background,patch])
    combined = join([background]+parts)
    final_z,_ = geometry_pass(combined,cam.pose,cam)
    report = dict(frame=frame,cameras=1,source_mesh=str(args.mesh.resolve()),
                  reference_depth=dict(before=depth_stats(z,measured),after=depth_stats(final_z,measured)),
                  source_boxes=boxes,objects=records,removed_faces=int(remove.sum()),
                  background_fit=fit,background_fill="local" if args.local_fill else "LaMa")
    for part,name in zip([background]+parts,["background"]+[r["name"] for r in records]):
        write_mesh(out/(name+".glb"),part,dict(frame=frame,cameras=1,layer=name))
    write_mesh(out/"scene.glb",combined,report)
    print(out,json.dumps(report),flush=True)
    return out/"scene.glb"


def register(subparsers):
    p = subparsers.add_parser("object-layers",help="Split foreground surfaces and fit local planes")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--mesh",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    for opt in ("plane","surface"):
        p.add_argument("--"+opt,nargs=4,action="append",type=int,default=[],metavar=("X1","Y1","X2","Y2"))
    p.add_argument("--mask",nargs=2,action="append",default=[],metavar=("MODE","PNG"))
    p.add_argument("--sam-python",type=Path,default=Path(os.environ.get("BT_SAM_PYTHON","D:/ComfyUI/venv/Scripts/python.exe")))
    p.add_argument("--sam-model",type=Path,default=MODEL)
    p.add_argument("--local-fill",action="store_true")
    p.add_argument("--panel-mm",type=float,default=0,help="add a synthetic back and edges to planes")
    p.set_defaults(func=main)


def main(args):
    reconstruct(args)
    return 0
