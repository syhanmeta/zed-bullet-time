"""Offline dual-camera coverage in ZED coordinates. No camera transport."""
from dataclasses import dataclass
import math
from types import SimpleNamespace

import numpy as np

from .lens import resolve,warp


DEFAULTS = dict(x=0,y=0,z=-6,yaw=180,tilt_bias=0,pan=0,tilt=0,front=100,rear=62,
                width=6,depth=4,center_x=0,center_z=-3,level=0)
LIMITS = dict(x=(-100,100),y=(-50,50),z=(-100,100),yaw=(-360,360),tilt_bias=(-10,10),
              pan=(-168,168),tilt=(-29,89),front=(5,150),rear=(1,150),
              width=(.2,100),depth=(.2,100),center_x=(-100,100),center_z=(-100,100),level=(-50,50))


def values(fields):
    result = {}
    for key,(low,high) in LIMITS.items():
        n = float(fields[key])
        if not low<=n<=high:
            raise ValueError(f"{key}  {low} ~ {high}")
        result[key] = n
    return result


def model(width,height,fx,fy,cx,cy):
    if not (1<width<=32768 and 1<height<=32768 and fx>0 and fy>0
            and 0<=cx<width and 0<=cy<height and np.isfinite([fx,fy]).all()):
        raise ValueError("렌즈 크기와 중심을 확인하세요.")
    return [width,height,fx,fy,cx,cy]


def pinhole(hfov):
    focal = 960/math.tan(math.radians(hfov)/2)
    return model(1920,1080,focal,focal,959.5,539.5)


def zoom_lens(rows,zoom):
    first = rows[0]
    w,h = first["size"]
    if not all(type(v) is int and 1<v<=32768 for v in (w,h)):
        raise ValueError("잘못된 해상도")
    fd = dict(camera_id=first["camera_id"],focus=first["focus"],zoom=zoom)
    return resolve(first if len(rows)==1 else dict(profiles=rows),
                   (None,None,None,SimpleNamespace(shape=(h,w,3)),dict(freed=fd)))


@dataclass
class View:
    center: np.ndarray
    axes: np.ndarray
    intrinsics: list
    lens: dict = None

    def contains(self,points):
        w,h,fx,fy,cx,cy = self.intrinsics
        local = (points-self.center)@self.axes.T
        depth = local[...,2]
        uv = local[...,:2]/np.where(depth>1e-6,depth,1)[...,None]*[fx,fy]+[cx,cy]
        valid = (depth>1e-6)&((uv>=-.5)&(uv<[w-.5,h-.5])).all(axis=-1)
        if self.lens and valid.any():
            raw = warp(uv[valid],self.lens)
            valid[valid] = ((raw>=0)&(raw<=[w-1,h-1])).all(axis=-1)
        return valid

    def corners(self,distance):
        w,h,fx,fy,cx,cy = self.intrinsics
        xy = (np.array([[0,0],[w,0],[w,h],[0,h]])-.5-[cx,cy])/[fx,fy]
        return self.center+distance*(np.column_stack([xy,np.ones(4)])@self.axes)


def views(cfg,front=None,lens=None):
    # Encoder tilt includes the measured additive offset. Invert it for display.
    a = math.radians(cfg["yaw"]+cfg["pan"])
    b = math.radians(cfg["tilt"]-cfg["tilt_bias"])
    right = [math.cos(a),0,math.sin(a)]
    forward = [math.sin(a)*math.cos(b),math.sin(b),-math.cos(a)*math.cos(b)]
    axes = np.array([right,np.cross(forward,right),forward])
    origin = np.array([cfg[k] for k in "xyz"],float)
    if lens:
        rear = model(*lens["size"],*lens["f"],*lens["c"])
        origin += np.asarray(lens.get("nodal_mm",[0,0,0]))@axes/1000
    else:
        rear = pinhole(cfg["rear"])
    return (View(np.zeros(3),np.diag([1,-1,-1]),front or pinhole(cfg["front"])),
            View(origin,axes,rear,lens))


def coverage(cfg,cameras,res=160):
    offset = (np.arange(res)+.5)/res-.5
    x,z = np.meshgrid(cfg["center_x"]+cfg["width"]*offset,cfg["center_z"]+cfg["depth"]*offset)
    points = np.stack([x,np.full_like(x,cfg["level"]),z],axis=-1)
    ids = cameras[0].contains(points).astype(np.uint8)+2*cameras[1].contains(points).astype(np.uint8)
    return ids,np.bincount(ids.ravel(),minlength=4)*100/ids.size


class Projection:
    """Orthographic orbit view with inverse picking on a constant Y plane."""
    def __init__(self,center,az,el,scale,size):
        self.center = np.array(center)
        self.mid = np.asarray(size)/2
        a,e = math.radians(az),math.radians(el)
        self.matrix = scale*np.array([[math.cos(a),0,-math.sin(a)],
            [math.sin(a)*math.sin(e),-math.cos(e),math.cos(a)*math.sin(e)]])

    def screen(self,points):
        return (np.asarray(points)-self.center)@self.matrix.T+self.mid

    def pick(self,xy,height):
        rhs = xy-self.mid-self.matrix[:,1]*(height-self.center[1])
        return np.linalg.solve(self.matrix[:,[0,2]],rhs)+self.center[[0,2]]
