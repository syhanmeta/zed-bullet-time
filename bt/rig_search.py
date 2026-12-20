"""Constrained, deterministic evolutionary search for a second camera."""
import math
from dataclasses import dataclass

import numpy as np

from .canon import angles
from .rig_plan import values,views

# Union, overlap, full bodies, two-view full bodies, rear image size.
GOALS = {
    "사각지대 최소화": (.70,.12,.13,.05,0),
    "3D 재구성": (.12,.48,.08,.27,.05),
    "공연 전신 촬영": (.08,.07,.37,.23,.25),
}


@dataclass
class Result:
    config: dict
    score: float
    blind: float
    overlap: float
    full: int
    dual: int
    size: float


def formation(cfg,count,floor,height):
    """Evenly distribute standing subjects in as few centred rows as fit."""
    if type(count) is not int or not 1<=count<=40:
        raise ValueError("인원은 1~40명으로 입력하세요.")
    if not -50<=floor<=50 or not .5<=height<=2.5:
        raise ValueError("바닥 Y는 ±50m, 키는 0.5~2.5m 범위입니다.")
    w,d = cfg["width"],cfg["depth"]
    cols = int(w/.65)
    if cols*int(d/.8)<count:
        raise ValueError("인원에 비해 영역이 좁습니다. 폭·깊이를 늘리세요.")
    rows = math.ceil(count/cols)
    positions = []
    for i in range(rows):
        n = count//rows+int(i<count%rows)
        for j in range(n):
            positions.append([cfg["center_x"]+w*((j+.5)/n-.5),floor,
                              cfg["center_z"]+d*((i+.5)/rows-.5)])
    return np.array(positions,dtype=float)


def subjects(cam,feet,height):
    # Require all three sample points and an unobstructed sightline to the torso.
    targets = feet[:,None,:]+np.array([[0,0,0],[0,.58*height,0],[0,height,0]])
    visible = cam.contains(targets).all(axis=1)
    ray = targets[:,1]-cam.center
    delta = feet-cam.center
    # Test other performers as vertical cylinders of radius 23 cm.
    planar = ray[:,[0,2]]
    t = (planar@planar.T)/np.maximum(np.sum(planar**2,axis=1)[:,None],1e-9)
    t = np.clip(t,0,1)
    dist = planar[:,None,:]*t[:,:,None]-planar[None,:,:]
    y = ray[:,1,None]*t-delta[None,:,1]
    hit = ((dist**2).sum(axis=-1)<.23**2)&(y>=0)&(y<=height)
    np.fill_diagonal(hit,False)
    visible &= ~hit.any(axis=1)
    local = (targets-cam.center)@cam.axes.T
    image_y = local[:,:,1]/np.maximum(local[:,:,2],1e-6)
    size = abs(image_y[:,0]-image_y[:,2])*cam.intrinsics[3]/cam.intrinsics[1]
    return visible,float(np.where(visible,np.minimum(size,1),0).mean())


class Evaluation:
    def __init__(self,cfg,feet,height,weights,front,lens,res):
        self.feet,self.height,self.weights = feet,height,weights
        self.front,self.lens = front,lens
        offset = (np.arange(res)+.5)/res-.5
        x,z = np.meshgrid(cfg["center_x"]+cfg["width"]*offset,cfg["center_z"]+cfg["depth"]*offset)
        self.xyz = np.vstack([np.column_stack((x.ravel(),np.full(x.size,feet[0,1]+h*height),z.ravel()))
                              for h in (0,.58,1)])
        cam = views(cfg,front,lens)[0]
        self.a = cam.contains(self.xyz)
        self.people = subjects(cam,feet,height)[0]

    def __call__(self,cfg):
        rear = views(cfg,self.front,self.lens)[1]
        b = rear.contains(self.xyz)
        people,size = subjects(rear,self.feet,self.height)
        union = (self.a|b).mean()
        overlap = (self.a&b).mean()
        full = int((self.people|people).sum())
        dual = int((self.people&people).sum())
        score = np.dot(self.weights,[union,overlap,full/len(people),dual/len(people),size])
        return Result(cfg,float(score)*100,100*(1-union),100*overlap,full,dual,100*size)


def recommend(config,bounds,count=4,floor=-1.45,height=1.75,goal="3D 재구성",
              front=None,lens=None,cancel=None):
    cfg = values(config)
    feet = formation(cfg,count,floor,height)
    ranges = np.asarray(bounds,float)
    if (ranges.shape!=(3,2) or not np.isfinite(ranges).all() or
            (np.abs(ranges)>np.array([[100],[50],[100]])).any() or
            (ranges[:,0]>ranges[:,1]).any()):
        raise ValueError("설치 범위의 최소·최대와 단위를 확인하세요.")
    lo,hi = ranges.T
    if goal not in GOALS:
        raise ValueError("촬영 목적을 선택하세요.")
    weights = GOALS[goal]
    coarse,precise = (Evaluation(cfg,feet,height,weights,front,lens,n) for n in (16,72))
    baseline = precise(cfg)
    current = np.array([cfg[k] for k in "xyz"])
    center = np.array([cfg["center_x"],floor+height/2,cfg["center_z"]])
    rng = np.random.default_rng(247)
    pool = {}

    def allowed(p):
        return (np.all(p>=lo) and np.all(p<=hi) and np.linalg.norm(p)>=.5 and
                (abs(p[0]-center[0])>=cfg["width"]/2+.25 or
                 abs(p[2]-center[2])>=cfg["depth"]/2+.25))

    def evaluate(v):
        xyz = np.clip(np.round(v[:3],2),lo,hi)
        if not allowed(xyz):
            return
        mount = dict(cfg,**{k:float(x) for k,x in zip("xyz",xyz)})
        aim = angles(mount,center)
        if aim is None:
            return
        pan,tilt = np.round(np.asarray(aim)+v[3:],2)
        if not (-168<=pan<=168 and -29<=tilt<=89):
            return
        key = (*xyz,pan,tilt)
        if key not in pool:
            mount.update(pan=float(pan),tilt=float(tilt))
            pool[key] = (coarse(mount),np.r_[xyz,v[3:]])

    def order(result):
        motion = np.linalg.norm(current-[result.config[k] for k in "xyz"])
        return -round(result.score,8),motion

    for xyz in np.array(np.meshgrid(*[np.linspace(a,b,5) for a,b in ranges])).reshape(3,-1).T:
        if cancel and cancel.is_set():
            return None
        evaluate(np.r_[xyz,0.,0.])
    evaluate(np.r_[current,0.,0.])
    for gen in range(4):
        if cancel and cancel.is_set():
            return None
        elite = [v for _,v in sorted(pool.values(),key=lambda p:order(p[0]))[:12]]
        for _ in range(55):
            if elite and rng.random()<.85:
                a,b = rng.integers(len(elite),size=2)
                v = np.where(rng.random(5)<.5,elite[a],elite[b])
                v += rng.normal(size=5)*np.r_[(hi-lo)*.18,4.,3.]/(gen+1)
            else:
                v = np.r_[rng.uniform(lo,hi),rng.uniform(-3,3,2)]
            evaluate(np.clip(v,np.r_[lo,-10,-8],np.r_[hi,10,8]))
    if not pool:
        raise ValueError("설치 가능한 후보가 없습니다. 영역 밖 여유와 팬·틸트 한계를 확인하세요.")
    # Reserve finalists for distinct physical locations, including edge candidates.
    shortlist = []
    for result,v in sorted(pool.values(),key=lambda p:order(p[0])):
        if len(shortlist)<14 or all(np.linalg.norm(v[:3]-other[:3])>=.45 for _,other in shortlist):
            shortlist.append((result,v))
        if len(shortlist)>=28:
            break
    final = []
    for candidate,_ in shortlist:
        if cancel and cancel.is_set():
            return None
        final.append(precise(candidate.config))
    if allowed(current):
        final.append(baseline)
    picks = []
    for candidate in sorted(final,key=order):
        if all(math.dist([candidate.config[k] for k in "xyz"],[p.config[k] for k in "xyz"])>=.4
               for p in picks):
            picks.append(candidate)
        if len(picks)==3:
            break
    return baseline,picks,len(pool),feet
