"""Brown-Conrady pinhole rectification. Coordinates refer to the original RTSP stream."""
import numpy as np


def warp(uv,profile):
    f = np.array(profile["f"])
    c = np.array(profile["c"])
    x,y = np.moveaxis((uv-c)/f,-1,0)
    a,b,p,q,d = profile["coeff"]
    r = x*x+y*y
    scale = 1+r*(a+r*(b+r*d))
    return np.stack((x*scale+2*p*x*y+q*(r+2*x*x),
                     y*scale+p*(r+2*y*y)+2*q*x*y),-1)*f+c


def check(profile,data):
    h,w = data[3].shape[:2]
    if profile["size"]!=[w,h]:
        raise ValueError("lens resolution mismatch")
    fd = data[4].get("freed") or {}
    if any(fd.get(k)!=profile[k] for k in ("camera_id","zoom","focus")):
        raise ValueError("lens requires matching FreeD ID, zoom and focus")
    offset = np.asarray(profile.get("nodal_mm",[0,0,0]),float)
    if offset.shape!=(3,) or not np.linalg.norm(offset)<=500:
        raise ValueError("invalid nodal offset in mm")
    f,c,d = [np.asarray(profile[k],float) for k in ("f","c","coeff")]
    if (f.shape!=(2,) or c.shape!=(2,) or d.shape!=(5,)
            or not np.isfinite(np.r_[f,c,d]).all() or not (.15*w<f.min()<=f.max()<30*w)
            or not np.all(abs(c/[w,h]-.5)<.25) or not 0<=profile["rms"]<=1.5):
        raise ValueError("invalid lens calibration")
    grid = np.mgrid[0:w:31j,0:h:21j].transpose(1,2,0)
    uv = warp(grid,profile)
    dx = warp(grid+[1,0],profile)-uv
    dy = warp(grid+[0,1],profile)-uv
    jac = np.stack([dx,dy],-1)
    if not (np.isfinite(jac).all() and (np.linalg.det(jac)>.1).all()
            and (np.linalg.norm(jac-np.eye(2),ord=2,axis=(-1,-2))<.9).all()):
        raise ValueError("unstable lens distortion at image edges")


def undistort(uv,profile):
    ideal = uv.copy()
    for _ in range(80):
        delta = uv-warp(ideal,profile)
        ideal += delta
        if abs(delta).max()<.001:
            return ideal
    raise ValueError("cannot invert lens at landmarks")


def rectify(rgb,profile):
    if not profile:
        return rgb,None
    h,w = rgb.shape[:2]
    out = np.empty_like(rgb)
    mask = np.empty((h,w),bool)
    for start in range(0,h,64):
        end = min(start+64,h)
        y,x = np.mgrid[start:end,:w]
        u,v = np.moveaxis(warp(np.stack((x,y),-1),profile),-1,0)
        mask[start:end] = (u>=0)&(u<=w-1)&(v>=0)&(v<=h-1)
        u,v = u.clip(0,w-1),v.clip(0,h-1)
        i,j = u.astype(int).clip(max=w-2),v.astype(int).clip(max=h-2)
        a,b = (u-i)[...,None],(v-j)[...,None]
        out[start:end] = np.rint((1-b)*((1-a)*rgb[j,i]+a*rgb[j,i+1])+
                                  b*((1-a)*rgb[j+1,i]+a*rgb[j+1,i+1]))
    return out,mask


def refine(cam,xyz,uv,profile):
    """Refine pose with intrinsics fixed to the measured lens."""
    cam.fx,cam.fy = profile["f"]
    cam.cx,cam.cy = profile["c"]
    pose = np.linalg.inv(cam.pose)
    def move(p,d):
        x,y,z = d[:3]
        skew = np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
        q = p.copy()
        q[:3,:3] = np.linalg.solve(np.eye(3)-skew/2,np.eye(3)+skew/2)@p[:3,:3]
        q[:3,3] += d[3:]
        return q
    def residual(p):
        a = (xyz@p[:3,:3].T+p[:3,3])@cam.K.T
        return (a[:,:2]/a[:,2:].clip(1e-6)-uv).ravel()
    for _ in range(15):
        r = residual(pose)
        jac = np.array([(residual(move(pose,d))-r)/1e-6 for d in np.eye(6)*1e-6]).T
        step = np.linalg.lstsq(jac,-r,rcond=None)[0]
        new = move(pose,step)
        if np.linalg.norm(residual(new))>=np.linalg.norm(r):
            break
        pose = new
        if np.linalg.norm(step)<1e-8:
            break
    cam.world_from_cam = np.linalg.inv(pose).tolist()
    return cam


def resolve(profile,data):
    """Select or interpolate measured anchors at the frame's raw D1 zoom."""
    if profile is None:
        return None
    if not isinstance(profile,dict):
        raise ValueError("expected lens JSON object")
    if "profiles" not in profile:
        check(profile,data)
        return profile
    rows = profile["profiles"]
    fd = data[4].get("freed") or {}
    def valid(z):
        return type(z) is int and 0<=z<=0xffffff
    if (not isinstance(rows,list) or not 2<=len(rows)<=128 or not valid(fd.get("zoom"))
            or not valid(fd.get("focus")) or type(fd.get("camera_id")) is not int
            or not 0<=fd["camera_id"]<=255):
        raise ValueError("need 2..128 zoom profiles and FreeD ID, zoom and focus")
    anchors = {}
    for row in rows:
        if not isinstance(row,dict) or not valid(row.get("zoom")) or row["zoom"] in anchors:
            raise ValueError("invalid or duplicate lens zoom")
        if type(row.get("camera_id")) is not int or not valid(row.get("focus")):
            raise ValueError("invalid profile camera ID or focus")
        # Validate every anchor, including those outside the active bracket.
        check(row,(*data[:4],dict(freed=dict(fd,zoom=row["zoom"]))))
        anchors[row["zoom"]] = row
    z = fd["zoom"]
    if z in anchors:
        return anchors[z]
    if not min(anchors)<z<max(anchors):
        raise ValueError("zoom outside measured range")
    low = max(k for k in anchors if k<z)
    high = min(k for k in anchors if k>z)
    a,b = anchors[low],anchors[high]
    weight = (z-low)/(high-low)
    out = dict(size=a["size"],camera_id=fd["camera_id"],zoom=z,focus=fd["focus"],
               rms=max(a["rms"],b["rms"]),bracket=[low,high],weight=weight)
    for key in ("f","c","coeff","nodal_mm"):
        x,y = (np.asarray(row.get(key,[0,0,0]),float) for row in (a,b))
        out[key] = (x+(y-x)*weight).tolist()
    check(out,data)
    return out


def frame_lens(cal,data):
    return resolve(cal.get("zoom_set") or cal.get("lens"),data)
