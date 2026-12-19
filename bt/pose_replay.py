"""Stylized 3D pose reconstruction from measured world-space joints."""
import numpy as np

from .object_layers import join
from .rig_quality import write_mesh


def tube(a,b,r,color,round_caps=True):
    axis = b-a
    length = np.linalg.norm(axis)
    axis /= length
    u = np.cross(axis,np.eye(3)[np.argmin(abs(axis))])
    u /= np.linalg.norm(u)
    v = np.cross(axis,u)
    n = 16 if round_caps else 6
    theta = np.arange(n)*2*np.pi/n
    radial = np.cos(theta[:,None])*u + np.sin(theta[:,None])*v
    rings = []
    for centre,angles in ((a,np.linspace(-1.55,0,5)),(b,np.linspace(0,1.55,5))):
        for angle in angles if round_caps else [0]:
            rings.append(centre+r*(radial*np.cos(angle)+axis*np.sin(angle)))
    vertices = np.vstack(rings)
    i = np.arange((len(rings)-1)*n)
    j = i//n*n+(i+1)%n
    faces = np.vstack((np.stack((i,j,j+n),axis=1),np.stack((i,j+n,i+n),axis=1)))
    light = np.clip(.68+.32*(radial@np.array([.3,.85,.4])),.22,1)
    return dict(positions=vertices,indices=faces,colors=np.tile(light[:,None]*color,(len(rings),1)))


def pose_mesh(take,frame,path):
    info = take.body_info or {}
    bones = info.get("bones",[])
    parts = []
    used = []
    for body in take.read_bodies(frame):
        points = body["keypoints"]
        conf = body.get("confidence",[])
        lines = []
        for i,j in bones:
            if any(k<0 or k>=len(points) or points[k] is None or
                   (k<len(conf) and conf[k] is not None and conf[k]<15) for k in (i,j)):
                continue
            a,b = np.array([points[i],points[j]],float)
            if .025<np.linalg.norm(a-b)<1.2:
                lines.append((a,b))
        if len(lines)<5:
            continue
        color = [.13,.85,.79] if not used else [.98,.38,.1]
        for a,b in lines:
            parts.append(tube(a,b,.036,color))
        joints = np.unique(np.vstack(lines),axis=0)
        for a in joints:
            parts.append(tube(a,a+[0,.001,0],.052,[.8,.92,1.]))
        used.extend(joints)
    if not used:
        raise ValueError("no usable skeleton at highlight frame; enable body tracking before LIVE")
    centre = (np.min(used,axis=0)+np.max(used,axis=0))*.5
    floor = centre.copy()
    floor[1] = np.min(used,axis=0)[1]-.12
    for radius in (.75,1.5,2.25):
        theta = np.linspace(0,2*np.pi,97)
        ring = floor+radius*np.stack((np.cos(theta),theta*0,np.sin(theta)),axis=1)
        for a,b in zip(ring,ring[1:]):
            parts.append(tube(a,b,.006,[.08,.22,.38],False))
    write_mesh(path,join(parts),dict(frame=frame,cameras=len(take.cameras),pose_replay=True,
                                     pose_pivot=centre.tolist(),joints=len(used)))
