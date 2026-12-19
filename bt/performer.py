"""3-D foreground selection from AI body tracks and measured RGB-D points."""
import numpy as np


def isolate(raw,bodies,pivot,bones):
    # Select before publishing. Never send a full scene when tracking is lost.
    if not raw or not bodies:
        return b""
    pts = np.frombuffer(raw,dtype=[("xyz","<i2",3),("rgba","u1",4)])
    xyz = pts["xyz"].astype(np.float32)*.001
    keep = np.zeros(len(pts),bool)
    for body in bodies:
        if body.get("id") in (None,-1):
            continue
        joints = np.array([k[:3] if k is not None and len(k)>=3 else [np.nan]*3
                           for k in body.get("keypoints",[])],np.float32)
        if len(joints)<3:
            continue
        joints -= pivot
        ok = np.isfinite(joints).all(axis=1)
        confidence = body.get("confidence")
        if confidence is not None and len(confidence)==len(joints):
            ok &= np.asarray(confidence)>0
        if ok.sum()<3:
            continue
        low,high = joints[ok].min(axis=0),joints[ok].max(axis=0)
        scale = np.clip((high[1]-low[1])/1.55,.72,1.25)
        pad = .37*scale
        x,y,z = xyz.T
        ids = np.flatnonzero((x>=low[0]-pad)&(x<=high[0]+pad)&
                             (y>=low[1]-.12*scale)&(y<=high[1]+pad)&
                             (z>=low[2]-pad)&(z<=high[2]+pad)&~keep)
        if not len(ids):
            continue
        points = xyz[ids]
        inside = np.zeros(len(ids),bool)
        def capsule(a,b,radius):
            axis = b-a
            delta = points-a
            u = np.clip(np.einsum("ij,j->i",delta,axis)/max(float(axis@axis),1e-8),0,1)
            diff = delta-u[:,None]*axis
            inside[:] |= np.einsum("ij,ij->i",diff,diff)<(radius*scale)**2
        for i,j in bones or []:
            if 0<=i<len(ok) and 0<=j<len(ok) and ok[i] and ok[j]:
                capsule(joints[i],joints[j],.148)
        # Widen torso and head using the tracked centre line.
        if len(joints)==18:
            hips,neck,head = [8,11],1,0
        elif len(joints)==16:
            hips,neck,head = [0],2,3
        else:
            hips,neck,head = [0],(4 if len(joints)==38 else 3),(5 if len(joints)==38 else 26)
        if max(hips+[neck,head])<len(ok) and ok[neck] and all(ok[i] for i in hips):
            capsule(joints[hips].mean(axis=0),joints[neck],.32)
            if ok[head]:
                capsule(joints[neck],joints[head],.224)
        if not bones:
            for joint in joints[ok]:
                capsule(joint,joint,.18)
        keep[ids[inside]] = True
    return pts[keep].tobytes()
