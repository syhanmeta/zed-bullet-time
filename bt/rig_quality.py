"""Optional quality passes on saved virtual rigs. Scores indicate evidence, not probability."""
import json
import shutil
from pathlib import Path
from copy import copy
import numpy as np
from PIL import Image

from . import virtual_rig as rig
from .bundle import Take
from .gltf import write_glb


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf8")


def check_prefix(mesh, locked):
    for key, data in locked.items():
        if not np.array_equal(mesh[key][:len(data)], data):
            raise ValueError("protected mesh changed: "+key)


def choose_angles(rows, iteration):
    """Place a pair near each of the four most incomplete camera sectors."""
    ordered = sorted(rows,key=lambda r:r["yaw"])
    gap = min(b["yaw"]-a["yaw"] for a,b in zip(ordered,ordered[1:]))
    limit = max(abs(r["yaw"]) for r in rows)
    result = []
    for row in sorted(rows,key=lambda r:-r["error"]):
        if row["error"] < .002 or len(result)>=8:
            break
        y = row["yaw"]
        step = gap*(.28 + .07*(iteration-1))
        if abs(y) >= limit-.001:
            pair = (y, y-np.sign(y)*step)
        else:
            pair = (y-step, y+step)
        result.extend(float(t) for t in pair)
    return sorted(set(result))


def islands(faces, minimum=8):
    """Identify tiny connected patches sharing vertices. Only run on generated faces."""
    if not len(faces):
        return np.zeros(0,bool)
    _,ids = np.unique(faces.ravel(),return_inverse=True)
    ids = ids.reshape(-1,3)
    parent = np.arange(ids.max()+1)
    while True:
        leaders = parent[ids]
        lo = leaders.min(axis=1)
        if (leaders==lo[:,None]).all():
            break
        np.minimum.at(parent, leaders, lo[:,None])
        parent = parent[parent]
    groups = parent[ids[:,0]]
    return np.bincount(groups)[groups] < minimum


def linear(rgb):
    x = rgb.astype(float)/255
    return np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)


def audit(root, dest, take, mesh, locked, frame):
    """Cross-check new vertices against stored masked predictions and ZED free space."""
    check_prefix(mesh,locked)
    cam = take.cameras[0]
    n = len(locked["positions"])
    offset = len(locked["indices"])
    pts = mesh["positions"][n:]
    faces = mesh["indices"][offset:].astype(np.int64)-n
    if not len(faces) or faces.min()<0:
        raise ValueError("expected a separate generated mesh layer")
    votes = np.zeros(len(pts),int)
    dissent = np.zeros_like(votes)
    color = np.zeros_like(pts,dtype=float)
    src = mesh["colors"][n:]
    manifest = load(root/"before/manifest.json")
    for shot in manifest["plan"]:
        folder = root/("view_%02d"%shot["t"])
        pred = np.asarray(Image.open(folder/"estimate_mm.png"))*.001
        mask = np.asarray(Image.open(folder/"mask.png"))>0
        rgb = np.asarray(Image.open(folder/"filled.png").convert("RGB"))
        inside,y,x,z = rig.project(pts,np.array(shot["world_from_cam"]),cam)
        valid = inside & mask[y,x] & (pred[y,x]>0)
        delta = abs(pred[y,x]-z)
        sample = linear(rgb[y,x])
        similar = np.max(abs(sample-src),axis=1)<.12
        match = valid & (delta<=.05*z) & similar
        votes += match
        dissent += valid & ((delta>.10*z) | ~similar)
        color[match] += sample[match]
    inside,y,x,z = rig.project(pts,cam.pose,cam)
    ref = take.read_depth_m(cam.id,frame)[y,x]
    observed = inside & (ref>0)
    free = observed & (z<ref-.015)
    aligned = observed & (abs(z-ref)<.008)
    suspect = free | ((votes<2)&(dissent>=2))
    # Never classify the incoming protected prefix as ZED truth.
    scores = np.select([free,suspect,aligned,votes>=3,votes>=2],[0,10,90,75,60],default=35).astype(np.uint8)
    tiny = islands(faces)
    repeated = np.ones(len(faces),bool)
    _,idx = np.unique(np.sort(faces,axis=1),axis=0,return_index=True)
    repeated[idx] = False
    drop = tiny | repeated | free[faces].any(1) | suspect[faces].all(1)
    rgb = mesh["colors"].copy()
    repaint = (votes>=2)&~suspect
    rgb[n:][repaint] = .6*src[repaint]+.4*color[repaint]/votes[repaint,None]
    rgb[n:][aligned] = linear(take.read_rgb(cam.id,frame)[y[aligned],x[aligned]])
    keep = np.r_[np.ones(offset,bool),~drop]
    remaining = mesh["indices"][keep]
    used = np.zeros(len(rgb),bool)
    used[remaining] = True
    used[:n] = True
    cleaned = dict(positions=mesh["positions"][used],colors=rgb[used],
                   indices=(np.cumsum(used)-1)[remaining])
    check_prefix(cleaned,locked)
    face_scores = np.r_[np.full(offset,255,np.uint8),scores[faces].min(1)]
    face_scores[~keep] = 0
    np.savez_compressed(dest/"evidence.npz",scores=scores,votes=votes,dissent=dissent,
                        drop=drop,protected_vertices=n,protected_faces=offset)
    stats = dict(locked_vertices=n,locked_faces=offset,removed_faces=int(drop.sum()),
                 tiny_faces=int(tiny.sum()),duplicate_faces=int(repeated.sum()),
                 depth_conflicts=int(free.sum()),source_color=int(aligned.sum()),
                 blended_vertices=int(repaint.sum()))
    return cleaned,face_scores,stats


def diagnostics(dest,mesh,cam,plan,score):
    rows = []
    for shot in plan:
        z,ids = rig.geometry_pass(mesh,np.array(shot["world_from_cam"]),cam,face_ids=True)
        missing = z==0
        c = np.where(missing,0,score[ids])
        # Protected input blue, supported green, uncertain amber, removed red.
        img = np.zeros((*z.shape,3),np.uint8)
        img[~missing] = (230,65,75)
        img[c>=35] = (252,171,46)
        img[c>=60] = (40,205,142)
        img[c==255] = (47,108,190)
        error = missing | (c<35)
        Image.fromarray(img).save(dest/("confidence_%02d.png"%shot["t"]))
        Image.fromarray(error.astype(np.uint8)*255).save(dest/("error_%02d.png"%shot["t"]))
        rows.append(dict(yaw=shot["yaw_deg"],error=float(error.mean()),missing=float(missing.mean())))
    return rows


def write_mesh(path, mesh, meta):
    write_glb(path,[mesh])
    save(path.with_suffix(".json"),dict(meta,vertices=len(mesh["positions"]),triangles=len(mesh["indices"])))


def prepare(args,root,dest,locked,iteration):
    take = Take.load(args.take)
    meta = load(root/"rig.json")
    mesh = rig.read_source(root/"rig.glb")
    m = load(root/"after/manifest.json")
    rendered = rig.read_source(root/"after/Fused.glb")
    if any(not np.array_equal(mesh[k],rendered[k]) for k in mesh):
        raise ValueError("saved render does not match rig.glb")
    if m["plan"] != rig.rig_plan(take,meta["frame"],args.arc):
        raise ValueError("rig camera plan does not match the take")
    dest.mkdir(parents=True,exist_ok=False)
    cleaned,score,stats = audit(root,dest,take,mesh,locked,meta["frame"])
    rows = diagnostics(dest,mesh,take.cameras[0],m["plan"],score)
    angles = choose_angles(rows,iteration)
    stats.update(views=rows,adaptive_angles=angles)
    save(dest/"audit.json",stats)
    write_mesh(dest/"clean.glb",cleaned,meta)
    print("audit",stats["removed_faces"],"removed; adaptive angles",angles,flush=True)
    if angles:
        return rig.render(args,dest/"clean.glb",dest/"before",angles)


def candidate(args, root, dest, manifest, locked):
    opt = copy(args)
    opt.out = dest
    take = Take.load(args.take)
    cam = take.cameras[0]
    rig.generate_views(dest,manifest,cam)
    path = rig.reconstruct(opt,manifest)
    mesh = rig.read_source(path)
    meta = load(path.with_suffix(".json"))
    clean = rig.read_source(dest/"clean.glb")
    n = len(clean["positions"])
    k = len(clean["indices"])
    # Guard rays at the original evaluation cameras, not just at the adaptive ones.
    pts = mesh["positions"][n:]
    conflict = np.zeros(len(pts),bool)
    for entry in load(root/"after/manifest.json")["plan"]:
        pose = np.asarray(entry["world_from_cam"])
        ref,_ = rig.geometry_pass(clean,pose,cam)
        ok,y,x,z = rig.project(pts,pose,cam)
        observed = ref[y,x]
        conflict |= ok & (observed>0) & (z < observed+.003)
    extra = mesh["indices"][k:]
    extra = extra[~conflict[extra-n].any(1)]
    extra = extra[~islands(extra-n)]
    if not len(extra):
        raise ValueError("no surviving additions")
    keep = np.ones(len(mesh["positions"]),bool)
    keep[n:] = False
    keep[extra] = True
    mesh = dict(positions=mesh["positions"][keep],colors=mesh["colors"][keep],
                indices=np.vstack((mesh["indices"][:k],(np.cumsum(keep)-1)[extra])))
    check_prefix(mesh,locked)
    meta["quality_added_faces"] = len(extra)
    meta["quality_free_space_conflicts"] = int(conflict.sum())
    write_mesh(path,mesh,meta)
    rig.render(args,path,dest/"after")
    return rig.compare(dest,root/"after","after","validation")


def rejection(report):
    """Fail closed on incomplete metrics, small improvements, or new damage."""
    if not report.get("frames"):
        return "missing QA frames"
    if not all(np.isfinite(report.get(k,np.nan)) for k in ("before","after")):
        return "invalid summary"
    for row in report["frames"]:
        if not all(np.isfinite(row.get(k,np.nan)) for k in ("before","after","lost","rgb_mae")):
            return "invalid QA measurements"
        if row["lost"] > .005 or row["after"] < row["before"]-.002:
            return "visible surface loss"
        if row["rgb_mae"] > 1.5:
            return "visible colour changed"
    if report["after"]-report["before"] < .001:
        return "coverage gain below 0.1 percentage points"
    return None


def motion_check(before, after, rows):
    """Frame-to-frame residual changes on previously stable, visible pixels only."""
    last = None
    tested = flashes = 0
    for i in range(len(rows)):
        path = "png/Fusion.%04d.png"%i
        a,b = [np.asarray(Image.open(folder/path),dtype=np.int16) for folder in (before,after)]
        visible = (a[:,:,3]>127)&(b[:,:,3]>127)
        rgb = a[:,:,:3]
        residual = b[:,:,:3]-rgb
        if last is not None:
            mask = visible & last[0] & (np.max(abs(rgb-last[1]),axis=2)<=4)
            tested += int(mask.sum())
            flashes += int((mask & (np.max(abs(residual-last[2]),axis=2)>24)).sum())
        last = visible,rgb,residual
    return dict(stable_samples=tested,large_changes=flashes,
                changed_fraction=flashes/tested if tested else 1.)


def validate_sweep(source, output, before, after, report):
    motion = motion_check(before,after,report["frames"])
    reason = rejection(report)
    if not reason and motion["changed_fraction"]>.002:
        reason = "unstable RGB on previously stable pixels"
    save(output/"motion.json",dict(motion,accepted=reason is None,reason=reason))
    if reason:
        prev = load(output/"quality.json")["passes"]
        prev.append(dict(accepted=False,reason="sweep: "+reason))
        promote(source,output,rig.read_source(source/"before/Fused.glb"),prev)
    return reason


def promote(root, dest, locked, history):
    mesh = rig.read_source(root/"rig.glb")
    check_prefix(mesh, locked)
    for suffix in (".glb",".json"):
        shutil.copyfile(root/("rig"+suffix),dest/("best"+suffix))
    save(dest/"quality.json",dict(selected=str(root),passes=history,
                                 protected_geometry_preserved=True))


def refine(args, source, output, passes):
    """Checkpoint each accepted pass. Source folders are never overwritten."""
    source, output = source.resolve(), output.resolve()
    if not 1<=passes<=3:
        raise ValueError("choose one to three passes")
    locked = rig.read_source(source/"before/Fused.glb")
    output.mkdir(parents=True,exist_ok=False)
    root, history = source, []
    promote(root,output,locked,history)
    for i in range(1,passes+1):
        dest = output/("pass_%d"%i)
        m = prepare(args,root,dest,locked,i)
        if not m:
            history.append(dict(iteration=i,accepted=False,reason="no target areas"))
            promote(root,output,locked,history)
            break
        try:
            report = candidate(args,root,dest,m,locked)
            reason = rejection(report)
        except ValueError as exc:
            if str(exc) not in ("no mutually supported additions","no surviving additions"):
                raise
            report,reason = {},str(exc)
        history.append(dict(iteration=i,accepted=reason is None,reason=reason,
                            metrics={k:v for k,v in report.items() if k!="frames"}))
        if not reason:
            root = dest
        promote(root,output,locked,history)
        if reason or report["after"]>=.98:
            break
    return output/"best.glb"


def register(subparsers):
    p = subparsers.add_parser("refine-rig",help="Audit and refine an existing AI rig")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--rig",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--project",type=Path,required=True)
    p.add_argument("--editor",type=Path,default=Path.home()/
                   "Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe")
    p.add_argument("--passes",type=int,choices=(1,2,3),default=1)
    p.add_argument("--sweep",action="store_true")
    p.set_defaults(func=main)


def main(args):
    if load(args.project).get("EngineAssociation")!="5.8" or not args.editor.is_file():
        raise ValueError("check UE 5.8 project and editor")
    args.arc = load(args.rig/"after/manifest.json")["plan_meta"]["orbit_deg"]
    path = refine(args,args.rig,args.out,args.passes)
    if args.sweep:
        for name,mesh in (("baseline",args.rig/"rig.glb"),("result",path)):
            opt = copy(args)
            opt.seconds,opt.degrees,opt.out,opt.mesh = 4,args.arc,args.out/name,mesh
            rig.render_fusion.main(opt)
        report = rig.compare(args.out,"baseline","result","sweep")
        reason = validate_sweep(args.rig,args.out,args.out/"baseline",args.out/"result",report)
        if reason:
            print("Candidate rejected. Use baseline render:",reason)
    print(path,flush=True)
    return 0
