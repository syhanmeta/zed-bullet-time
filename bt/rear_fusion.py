"""Rear RGB constrained MoGe reconstruction. Never modify the measured front layer."""
import math
from pathlib import Path
import tempfile
import uuid

import numpy as np
from PIL import Image

from .object_layers import layer, join, subset, protect_depth, depth_stats
from .lens import rectify,frame_lens
from .rear_calibration import inputs,calibrate,aligned_camera,project
from .rig_quality import save,load,check_prefix
from .virtual_rig import read_source,geometry_pass,project as project_pixels


def estimate(rgb,cam,out):
    from .comfy_client import ComfyClient
    from .comfy_workflows import moge_3d_workflow
    from .fusion import moge_grid
    client = ComfyClient("http://127.0.0.1:8188")
    tag = "rear_"+uuid.uuid4().hex[:10]
    Image.fromarray(rgb).save(out/"input.png")
    name = client.upload_image((out/"input.png").read_bytes(),tag+".png")
    fov = math.degrees(2*math.atan(cam.width/(2*cam.fx)))
    graph = moge_3d_workflow(name,fov_x_degrees=fov,filename_prefix=tag)
    files = client.run_outputs(graph)
    mesh = out/"estimate.glb"
    mesh.write_bytes(files["3d"][0]["bytes"])
    (out/"estimate.png").write_bytes(files["images"][0]["bytes"])
    raw = moge_grid(mesh)
    return np.asarray(Image.fromarray(raw).resize((cam.width,cam.height),Image.NEAREST))


def correct_depth(raw,cam,cal):
    """Fit a robust metric correction from independently measured world landmarks."""
    uv,z = project(cam,np.asarray(cal["world"]))
    inside = (z>.1)&(uv[:,0]>=0)&(uv[:,0]<cam.width-.5)&(uv[:,1]>=0)&(uv[:,1]<cam.height-.5)
    u,v = np.rint(uv[inside]).astype(int).T
    a,b = raw[v,u].astype(float),z[inside]
    ok = np.isfinite(a)&(a>.05)
    a,b = a[ok],b[ok]
    if len(a)<7:
        raise ValueError("need 7 or more landmarks with MoGe depth")
    scale = np.median(b/a)
    keep = abs(a*scale/b-1)<.20
    if keep.sum()<max(6,.7*len(a)) or not .2<scale<5:
        raise ValueError("inconsistent rear depth scale")
    offset = 0.
    # Estimate a bias only if depths span enough distance and it helps withheld anchors.
    idx = np.flatnonzero(keep)
    train,test = idx[1::2],idx[::2]
    def robust(ids):
        x,y = a[ids],b[ids]
        dx,dy = x[:,None]-x,y[:,None]-y
        good = abs(dx)>.2*np.median(x)
        if not good.any():
            return scale,0.
        m = np.median(dy[good]/dx[good])
        return m,np.median(y-m*x)
    if len(idx)>=14:
        m,c = robust(train)
        def score(m,c):
            return np.median(abs((m*a[test]+c)/b[test]-1))
        if score(m,c)<.85*score(scale,0):
            m,c = robust(idx)
            if .5*scale<m<1.5*scale and abs(c)<.3*np.median(b):
                scale,offset = m,c
    before = float(np.median(abs(a/b-1)))
    after = float(np.median(abs((a*scale+offset)/b-1)))
    if after>.12:
        raise ValueError("large residual after metric depth correction")
    if before<after:
        scale,offset,after = 1.,0.,before
    depth = np.where((raw>.05)&np.isfinite(raw),raw*scale+offset,0).astype(np.float32)
    depth[(depth<.1)|(depth>100)] = 0
    return depth,dict(scale=float(scale),bias_m=float(offset),anchors=len(a),inliers=len(idx),
                      median_relative_before=before,median_relative_after=after)


def bridge_background(cam,depth,rgb,foreground):
    """Add only short spans bounded on both sides by compatible distant surfaces."""
    from .matte import dilate
    if foreground is None or not foreground.any() or foreground.mean()>.45:
        return None
    h,w = depth.shape
    gap = dilate(foreground,3)
    valid = ~gap & (depth>.1)
    col = np.arange(w)[None,:]
    left = np.maximum.accumulate(np.where(valid,col,-1),axis=1)
    right = np.minimum.accumulate(np.where(valid,col,w)[:,::-1],axis=1)[:,::-1]
    y,x = np.where(gap&(left>=0)&(right<w)&(right-left<w*.22))
    l,r = left[y,x],right[y,x]
    dl,dr = depth[y,l],depth[y,r]
    ok = (abs(dl-dr)<.12*np.minimum(dl,dr)) & ((depth[y,x]==0)|(np.minimum(dl,dr)>depth[y,x]+.2)
                                                |(~foreground[y,x]&(abs(depth[y,x]-dl)<.1*dl)))
    y,x,l,r,dl,dr = (a[ok] for a in (y,x,l,r,dl,dr))
    if len(x)<100:
        return None
    f = (x-l)/(r-l)
    z = np.zeros_like(depth)
    color = np.zeros_like(rgb)
    z[y,x] = np.maximum((1-f)*dl+f*dr,depth[y,x]+.025)
    color[y,x] = (1-f[:,None])*rgb[y,l]+f[:,None]*rgb[y,r]
    try:
        return layer(cam,z,color,z>0)
    except ValueError:
        return None


def small_gaps(depth,rgb):
    """Extend a neighbouring estimate into narrow masked borders only when colours agree."""
    for _ in range(3):
        y,x = np.where(depth==0)
        best = np.full(len(y),30.)
        values = np.zeros(len(y),depth.dtype)
        for a,b in ((-1,0),(1,0),(0,-1),(0,1)):
            v,u = (y+a).clip(0,depth.shape[0]-1),(x+b).clip(0,depth.shape[1]-1)
            diff = abs(rgb[y,x].astype(float)-rgb[v,u]).mean(1)
            valid = (depth[v,u]>0)&(diff<best)
            values[valid] = depth[v[valid],u[valid]]
            best[valid] = diff[valid]
        depth[y,x] = values


def constrain_subject(take,i,cam,depth,measured):
    """Intersect rear rays with a narrow volume behind the measured foreground silhouette."""
    front = take.cameras[0]
    matte = take.read_mask(front.id,i)
    if matte is None or matte.mean()>.45 or matte.sum()<30:
        return 0
    from .geometry import invert_pose
    transform = invert_pose(front.pose)@cam.pose
    centre_z = (invert_pose(cam.pose)@np.r_[take.pivot,1.])[2]
    if centre_z<=0:
        return 0
    # A calibrated global correction can move the subject off its own silhouette.
    # Use a continuous silhouette interval so an isolated hand cannot mask the torso.
    y,x = np.where((depth>0)&(abs(depth-centre_z)<1.25))
    rays = np.column_stack((x,y,np.ones(len(x))))@np.linalg.inv(cam.K).T
    dirs = rays@transform[:3,:3].T
    origin = transform[:3,3]
    hit = np.zeros(len(y))
    run = np.zeros(len(y),int)
    longest = run.copy()
    for z in np.arange(max(.15,centre_z-1.1),centre_z+1.1,.02):
        p = dirs*z+origin
        u = np.rint(front.fx*p[:,0]/p[:,2].clip(.01)+front.cx).astype(int)
        v = np.rint(front.fy*p[:,1]/p[:,2].clip(.01)+front.cy).astype(int)
        vis = (u>=0)&(u<front.width)&(v>=0)&(v<front.height)
        u,v = u.clip(0,front.width-1),v.clip(0,front.height-1)
        diff = p[:,2]-measured[v,u]
        feasible = vis&matte[v,u]&(measured[v,u]>.1)&(diff>.021)&(diff<.60)
        run = np.where(feasible,run+1,0)
        better = run>longest
        longest[better] = run[better]
        hit[better] = z-.018*(run[better]-1)
    valid = (hit>0)&(abs(hit-depth[y,x])<=1.2)
    depth[y[valid],x[valid]] = hit[valid]
    return int(valid.sum())


def combine(data,cal,raw,out,corrected=None):
    take,i,measured,rgb,row,_ = data
    cam = aligned_camera(cal,data)
    front = take.cameras[0]
    rgb,valid = rectify(rgb,frame_lens(cal,data)) if corrected is None else corrected
    front_rgb = take.read_rgb(front.id,i)
    if raw.shape!=rgb.shape[:2]:
        raise ValueError("rear depth size mismatch")
    depth,stats = correct_depth(raw,cam,cal)
    small_gaps(depth,rgb)
    if valid is not None:
        depth[~valid] = 0
    stats["silhouette_pixels"] = constrain_subject(take,i,cam,depth,measured)
    base = layer(front,measured,front_rgb,measured>0)
    # Reject geometry in ZED free space, including back-facing triangles.
    y,x = np.where(depth>0)
    ray = np.column_stack((x,y,np.ones(len(x))))@np.linalg.inv(cam.K).T
    world = (ray*depth[y,x,None])@cam.pose[:3,:3].T+cam.position
    visible,v,u,z = project_pixels(world,front.pose,front)
    obs = measured[v,u]
    blocked = visible&(obs>0)&(z<=obs+.015)
    # Refine overlapping surfaces where view colour and geometry both agree.
    projected,ids = geometry_pass(base,cam.pose,cam,face_ids=True)
    support = (ids>=0)&(depth>0)&(abs(projected-depth)<.04*projected)
    sy,sx = np.where(support)
    if len(sx):
        pos = base["positions"][base["indices"][ids[sy,sx]]].mean(1)
        good,b,a,_ = project_pixels(pos,front.pose,front)
        agree = good&(abs(rgb[sy,sx].astype(float)-front_rgb[b,a]).mean(1)<25)
        support[sy,sx] = agree
    depth[support] = projected[support]
    # Prefer the measured mesh on shared surfaces that face both cameras.
    mask = (depth>0)&~support
    mask[y[blocked],x[blocked]] = False
    rear = layer(cam,depth,rgb,mask)
    centre = (np.linalg.inv(cam.pose)@np.r_[take.pivot,1.])[2]
    extra = [bridge_background(front,measured,front_rgb,take.read_mask(front.id,i)),
             bridge_background(cam,depth,rgb,(depth>0)&(abs(depth-centre)<1.15))]
    extra = [patch for patch in extra if patch is not None]
    stats["background_triangles"] = sum(len(p["indices"]) for p in extra)
    rear,clipped = protect_depth(join([rear]+extra),front,measured)
    # Missing front triangles must not reveal a conflicting surface behind measured pixels.
    base["positions"] = base["positions"].astype(np.float32)
    z0,_ = geometry_pass(base,front.pose,front)
    holes = (measured>0)&((z0==0)|(z0>measured+.015))
    for _ in range(24):
        if not holes.any():
            break
        rz,owner = geometry_pass(rear,front.pose,front,face_ids=True)
        conflict = holes&(owner>=0)&(abs(rz-measured)>.015)
        if not conflict.any():
            break
        keep = np.ones(len(rear["indices"]),bool)
        keep[owner[conflict]] = False
        clipped += int((~keep).sum())
        if not keep.any():
            raise ValueError("no reliable rear faces")
        rear = subset(rear,keep)
    merged = join([base,rear])
    merged["positions"] = merged["positions"].astype(np.float32)
    z1,_ = geometry_pass(merged,front.pose,front)
    if np.any((z1>0)&(measured>0)&(abs(z1-measured)>.015)&~((z0>0)&(abs(z0-measured)>.015))):
        raise ValueError("introduced front depth conflicts")
    rear_z,_ = geometry_pass(merged,cam.pose,cam)
    if not np.any((rear_z>0)&(projected==0)):
        raise ValueError("no new visible rear surface")
    np.save(out/"rear_depth_m.npy",depth)
    for name,m in (("rear_used",mask),("shared",support)):
        Image.fromarray(m.astype(np.uint8)*255).save(out/(name+".png"))
    from .rig_quality import write_mesh
    from dataclasses import asdict
    report = dict(frame=i,cameras=1,active_lens=frame_lens(cal,data),rear_camera=asdict(cam),skew_ms=row["skew_ms"],
                  freed=row.get("freed"),depth_correction=stats,front_triangles=len(base["indices"]),
                  rear_triangles=len(rear["indices"]),blocked_pixels=int(blocked.sum()),
                  shared_pixels=int(support.sum()),clipped_faces=clipped,
                  front_before=depth_stats(z0,measured),front_after=depth_stats(z1,measured),
                  rear_coverage_before=float((projected>0).mean()),rear_coverage_after=float((rear_z>0).mean()))
    write_mesh(out/"front.glb",base,dict(frame=i,cameras=1))
    write_mesh(out/"rear.glb",rear,dict(frame=i,cameras=1,estimated=True))
    write_mesh(out/"combined.glb",merged,report)
    check_prefix(read_source(out/"combined.glb"),read_source(out/"front.glb"))
    return report


def register(subparsers):
    p = subparsers.add_parser("rear-fusion",help="Calibrate and reconstruct synchronized Canon RGB")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--freeze",type=int)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--pairs",type=Path)
    src.add_argument("--calibration",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--lens",type=Path,nargs="+",help="one lens JSON or measured zoom profiles for --pairs")
    p.add_argument("--render",type=Path,help="optional UE 5.8 project for a calibrated camera arc")
    p.set_defaults(func=main)


def main(args):
    dest = args.out.resolve()
    if dest.exists():
        raise ValueError("select a new output folder")
    data = inputs(args.take,args.freeze)
    lens = getattr(args,"lens",None)
    if lens and not args.pairs:
        raise ValueError("--lens requires --pairs")
    profile = None
    if lens:
        rows = [load(path) for path in (lens if isinstance(lens,list) else [lens])]
        profile = rows[0] if len(rows)==1 else {"profiles":rows}
    cal = calibrate(data,load(args.pairs),profile) if args.pairs else load(args.calibration)
    cam = aligned_camera(cal,data)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        out = Path(temp)/"result"
        out.mkdir()
        save(out/"calibration.json",cal)
        active = frame_lens(cal,data)
        if active is not None:
            save(out/"active_lens.json",active)
        corrected = rectify(data[3],active)
        raw = estimate(corrected[0],cam,out)
        np.save(out/"raw_depth_m.npy",raw)
        report = combine(data,cal,raw,out,corrected)
        out.rename(dest)
    print(dest,report["depth_correction"],flush=True)
    if args.render:
        from .__main__ import main as run
        return run(["render-fusion","--take",str(args.take),"--mesh",str(dest/"combined.glb"),
                    "--out",str(dest/"ue"),"--project",str(args.render)])
    return 0
