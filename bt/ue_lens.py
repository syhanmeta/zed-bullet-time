"""Build a centred, square-pixel 16:9 preview and corresponding UE camera pose."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from .export_unreal import camera_to_ue
from .lens import resolve, warp
from .rear_calibration import rotation


def load_profiles(paths):
    rows = []
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data,dict):
            raise ValueError("profile must be an object")
        rows.extend(data.get("profiles",[data]))
    if not 1<=len(rows)<=128:
        raise ValueError("select 1 to 128 calibration profiles")
    first = rows[0]
    if not isinstance(first,dict):
        raise ValueError("invalid calibration")
    w,h = first["size"]
    if not all(type(n) is int and 2<=n<=32768 for n in (w,h)):
        raise ValueError("invalid resolution")
    fd = {k:first[k] for k in ("camera_id","zoom","focus")}
    if not all(type(v) is int and 0<=v<=0xffffff for v in fd.values()) or fd["camera_id"]>255:
        raise ValueError("invalid encoder")
    profiles = rows[0] if len(rows)==1 else {"profiles":rows}
    active_lens(profiles,fd,(w,h))
    return profiles


def active_lens(profiles, fd, size):
    w,h = size
    return resolve(profiles,(None,None,None,SimpleNamespace(shape=(h,w,3)),dict(freed=fd)))


def extrinsics(cfg,fd,lens):
    """Pivot is in ZED world metres. Local offset is in CV right/down/forward mm."""
    pan,tilt,roll = [fd[k] for k in ("pan","tilt","roll")]
    if not (-170<=pan<=170 and -30<=tilt<=90 and abs(roll)<=1):
        raise ValueError("encoder range")
    R = np.diag([1.,-1.,-1.])@rotation(dict(pan=cfg["yaw"]+pan,
        tilt=tilt-cfg.get("tilt_bias",0),roll=roll))
    pose = np.eye(4)
    pose[:3,:3] = R
    pose[:3,3] = np.array([cfg[k] for k in "xyz"])+R@np.asarray(lens.get("nodal_mm",[0,0,0]))*.001
    return camera_to_ue(pose)


def rectification(lens):
    """Map output pixel edges to original JPEG edges. Keep the centre at (320,180)."""
    w,h = lens["size"]
    fx,fy = lens["f"]
    cx,cy = lens["c"]
    f = max(320*fx/min(cx+.5,w-.5-cx),180*fy/min(cy+.5,h-.5-cy))
    x,y = np.meshgrid(np.arange(0,641,20),np.arange(0,361,20))
    grid = np.stack([x-320,y-180],axis=-1)*[fx,fy]
    # Increase the crop until all warped vertices lie inside the source.
    for _ in range(48):
        sample = warp(grid/f+[cx,cy],lens)+.5
        if np.isfinite(sample).all() and (sample>=-1e-6).all() and (sample<=[w+1e-6,h+1e-6]).all():
            break
        f *= 1.02
    else:
        raise ValueError("cannot rectify lens")
    quads = np.concatenate((sample[:-1,:-1],sample[1:,:-1],sample[1:,1:],sample[:-1,1:]),axis=-1)
    mesh = [((i*20,j*20,i*20+20,j*20+20),tuple(q)) for j,row in enumerate(quads.tolist())
            for i,q in enumerate(row)]
    fov = math.degrees(2*math.atan(320/f))
    if not 1<=fov<=150:
        raise ValueError("unsupported FOV")
    return mesh,fov


class Projection:
    """One-entry cache. A zoom, focus, camera or resolution change invalidates it."""
    def __init__(self,profiles):
        self.profiles = profiles
        self.key = None

    def apply(self,image,fd,cfg):
        if not fd:
            return image,None,"no_pose"
        key = (image.size,fd["camera_id"],fd["zoom"],fd["focus"])
        if self.key!=key:
            try:
                lens = active_lens(self.profiles,fd,image.size)
                mesh,fov = rectification(lens)
            except (ValueError,KeyError,TypeError,OverflowError,IndexError):
                return image,None,"lens_mismatch"
            self.lens,self.mesh,self.fov,self.key = lens,mesh,fov,key
        try:
            pose = extrinsics(cfg,fd,self.lens)
        except (ValueError,KeyError,TypeError):
            return image,None,"pose_range"
        pose.update(hfov=round(self.fov,6),aspect=16/9)
        output = image.transform((640,360),Image.MESH,self.mesh,Image.BILINEAR)
        return output,pose,"ready"
