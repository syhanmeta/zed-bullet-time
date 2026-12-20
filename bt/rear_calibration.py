"""Fit a pinhole rear camera using ZED depth and manually paired image landmarks."""
from dataclasses import asdict
import hashlib
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image

from .bundle import CameraInfo,Take
from .geometry import invert_pose,transform_points
from .rig_quality import load


def inputs(root,index=None):
    root = Path(root)
    take = Take.load(root)
    sync = load(root/"canon/sync.json")
    i = sync["event_frame"] if index is None else index
    if len(take.cameras)!=1 or not 0<=i<take.frame_count or len(sync["frames"])!=take.frame_count:
        raise ValueError("expected synchronized single ZED + Canon take")
    row = sync["frames"][i]
    name = row.get("file") or ""
    if (row["frame"]!=i or not re.fullmatch("[0-9]+[.]jpg",name)
            or not abs(float(row["skew_ms"]))<=sync["tolerance_ms"]):
        raise ValueError("no synchronized rear image at this frame")
    path = root/"canon"/name
    with Image.open(path) as image:
        rgb = np.asarray(image.convert("RGB"))
    cam = take.cameras[0]
    depth = take.read_depth_m(cam.id,i)
    digest = hashlib.sha256(depth.tobytes()+cam.K.tobytes()+cam.pose.tobytes()).hexdigest()
    return take,i,depth,rgb,row,digest


def project(cam,xyz):
    points = transform_points(invert_pose(cam.pose),xyz)
    p = points@cam.K.T
    return p[:,:2]/p[:,2:].clip(1e-8),points[:,2]


def fit(xyz,uv,w,h):
    mean = xyz.mean(0)
    scale = np.linalg.norm(xyz-mean,axis=1).mean()
    x = np.column_stack(((xyz-mean)/scale,np.ones(len(xyz))))
    u,v = ((uv-[w/2,h/2])/w).T
    zero = np.zeros_like(x)
    a = np.vstack((np.hstack((x,zero,-u[:,None]*x)),np.hstack((zero,x,-v[:,None]*x))))
    p = np.linalg.svd(a,full_matrices=False)[2][-1].reshape(3,4)
    p = np.array([[w,0,w/2],[0,w,h/2],[0,0,1]])@p
    if np.linalg.det(p[:,:3])<0:
        p *= -1
    p /= np.linalg.norm(p[2,:3])
    z = p[2,:3]
    cx,cy = p[:2,:3]@z
    rows = p[:2,:3]-np.outer([cx,cy],z)
    fx,fy = np.linalg.norm(rows,axis=1)
    if not (w*.15<fx<w*30 and .7<fy/fx<1.3 and .2*w<cx<.8*w and .2*h<cy<.8*h):
        raise ValueError("implausible lens")
    u,_,vt = np.linalg.svd(np.vstack((rows[0]/fx,rows[1]/fy,z)))
    rot = u@vt
    pose = np.eye(4)
    pose[:3,:3] = rot.T
    pose[:3,3] = mean-scale*np.linalg.solve(p[:,:3],p[:,3])
    return CameraInfo("canon",w,h,float(fx),float(fy),float(cx),float(cy),pose.tolist(),model="CR-N300")


def calibrate(data,pairs,lens=None):
    take,i,depth,rgb,row,digest = data
    front = take.cameras[0]
    h,w = rgb.shape[:2]
    points = np.asarray(pairs,float)
    if points.ndim!=2 or points.shape[1]!=4 or len(points)<10 or not np.isfinite(points).all():
        raise ValueError("need at least 10 matching points")
    if (points<0).any() or (points>=[front.width,front.height,w,h]).any():
        raise ValueError("point outside image")
    xy = points[:,:2]
    uv = points[:,2:]
    zoom_set = None
    if lens is not None:
        from .lens import resolve,undistort,refine
        if isinstance(lens,dict) and "profiles" in lens:
            zoom_set = lens
        lens = resolve(lens,data)
        uv = undistort(uv,lens)
    dz = depth[xy[:,1].astype(int),xy[:,0].astype(int)]
    if not np.all(np.isfinite(dz)&(dz>0)):
        raise ValueError("missing ZED depth at landmark")
    rays = np.column_stack((xy,np.ones(len(xy))))@np.linalg.inv(front.K).T
    xyz = transform_points(front.pose,rays*dz[:,None])
    def spread(x):
        s = np.linalg.svd(x-x.mean(0),compute_uv=False)
        return s[-1]>.025*s[0] and len(np.unique(x,axis=0))>=8
    if not spread(xyz):
        raise ValueError("use non-coplanar landmarks at different depths")
    tolerance = max(3.,w*.005)
    rng = np.random.default_rng(32)
    best = np.zeros(len(xyz),bool)
    for n in range(260):
        idx = rng.choice(len(xyz),8,replace=False) if n else np.arange(len(xyz))
        if not spread(xyz[idx]):
            continue
        try:
            c = fit(xyz[idx],uv[idx],w,h)
        except (ValueError,np.linalg.LinAlgError):
            continue
        px,z = project(c,xyz)
        keep = (np.linalg.norm(px-uv,axis=1)<=tolerance)&(z>.1)
        if keep.sum()>best.sum():
            best = keep
        if best.all():
            break
    if best.sum()<max(9,.75*len(points)) or not spread(xyz[best]):
        raise ValueError("too few consistent landmarks")
    if (np.ptp(uv[best],axis=0)<[.2*w,.2*h]).any():
        raise ValueError("spread points across the Canon image")
    cam = fit(xyz[best],uv[best],w,h)
    if lens is not None:
        cam = refine(cam,xyz[best],uv[best],lens)
    pred,z = project(cam,xyz[best])
    error = np.linalg.norm(pred-uv[best],axis=1)
    if (z<=.1).any() or np.max(error)>2*tolerance or np.mean(error)>tolerance:
        raise ValueError("large reprojection error")
    return dict(lens=lens,zoom_set=zoom_set,camera=asdict(cam),frame=i,reference=digest,freed=row.get("freed"),
                rgb_hash=hashlib.sha256(rgb.tobytes()).hexdigest(),
                pairs=points.tolist(),world=xyz[best].tolist(),pixels=uv[best].tolist(),
                inliers=int(best.sum()),mean_px=float(error.mean()),max_px=float(error.max()))


def rotation(fd):
    p,t,r = np.radians([fd[k] for k in ("pan","tilt","roll")])
    cp,ct,cr = np.cos([p,t,r])
    sp,st,sr = np.sin([p,t,r])
    return (np.array([[cp,0,sp],[0,1,0],[-sp,0,cp]])@
            np.array([[1,0,0],[0,ct,-st],[0,st,ct]])@
            np.array([[cr,-sr,0],[sr,cr,0],[0,0,1]]))


def aligned_camera(cal,data):
    take,i,depth,rgb,row,digest = data
    cam = CameraInfo(**cal["camera"])
    if rgb.shape[:2]!=(cam.height,cam.width):
        raise ValueError("rear resolution changed")
    from .lens import frame_lens
    active = frame_lens(cal,data)
    if i==cal["frame"]:
        if active!=cal.get("lens"):
            raise ValueError("reference lens profile changed")
        if digest!=cal["reference"] or hashlib.sha256(rgb.tobytes()).hexdigest()!=cal["rgb_hash"]:
            raise ValueError("calibration belongs to a different input")
        return cam
    ref = inputs(take.root,cal["frame"])
    aligned_camera(cal,ref)
    old,new = cal.get("freed"),row.get("freed")
    if (not old or not new or old["camera_id"]!=new["camera_id"]
            or (not cal.get("zoom_set") and old["zoom"]!=new["zoom"])
            or old.get("focus")!=new.get("focus")):
        raise ValueError("missing FreeD or changed zoom/focus/ID; recalibrate")
    if abs(old["roll"]-new["roll"])>.1:
        raise ValueError("mount roll changed")
    pose = cam.pose.copy()
    pose[:3,:3] = pose[:3,:3]@rotation(old).T@rotation(new)
    offset = np.asarray((cal.get("lens") or {}).get("nodal_mm",[0,0,0]),float)/1000
    new_offset = np.asarray((active or {}).get("nodal_mm",[0,0,0]),float)/1000
    pose[:3,3] += pose[:3,:3]@new_offset-cam.pose[:3,:3]@offset
    if active:
        cam.fx,cam.fy = active["f"]
        cam.cx,cam.cy = active["c"]
    cam.world_from_cam = pose.tolist()
    return cam
