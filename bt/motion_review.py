"""Offline view coverage and time-limited pan/tilt for the rehearsal path."""
import csv
from dataclasses import dataclass
import math

import numpy as np
from PIL import Image, ImageDraw

from .canon import angles
from .lens import warp
from .rig_plan import views
from .rig_search import subjects

PATHS = ("두 사람 교차","동반 횡단","앞뒤 이동","P1 점프")
STEPS = 120
HZ = 12
TYPES = ("고정", "이상적 추적", "지연 추적")
COLORS = ("#63e9ca", "#c4a5ff")


def positions(cfg, step):
    phase = math.cos(step/STEPS*math.pi)
    path = cfg.get("path_index",0)
    points = []
    for side in (-1,1):
        x,y,z = side*.36*phase,-1.45,-side*.09
        if path==1:
            x = -.26*phase+side*.105
        elif path==2:
            x,z = side*.12,-.35*math.cos(2*math.pi*step/STEPS)
        elif path==3:
            x,z = side*(.13+.14*phase**2),-side*.06
            if side==-1:
                # Ballistic centre movement around the 5 s apex, feet stay on the floor otherwise.
                y += max(0.,.62-4.905*(step/HZ-5)**2)
        points.append([cfg["center_x"]+x*cfg["width"],y,cfg["center_z"]+z*cfg["depth"]])
    return np.asarray(points)


def reason(view, feet, pick):
    targets = feet[pick,None,:]+np.array([[0,0,0],[0,1.75*.58,0],[0,1.75,0]])
    inside = view.contains(targets)
    visible = subjects(view, feet, 1.75)[0]
    issues = []
    for j,i in enumerate(pick):
        if visible[i]:
            continue
        label = f"P{i+1} "
        if not inside[j].any():
            label += "화각 밖"
        elif not inside[j,2]:
            label += "머리 잘림"
        elif not inside[j,0]:
            label += "발 잘림"
        elif not inside[j,1]:
            label += "몸통 잘림"
        else:
            label += "인물 겹침"
        issues.append(label)
    return " · ".join(issues)


@dataclass(frozen=True)
class Check:
    pan: float
    tilt: float
    front: str
    rear: str
    note: str

    @property
    def clear(self):
        return not self.front and not self.rear


def review(cfg, front=None, lens=None, selected=0, delay_ms=250, speed=30):
    """Three outputs per time sample. Simulated only. No command transport."""
    if selected not in (0,1,2) or not 0<=delay_ms<=3000 or not .1<=speed<=180:
        raise ValueError("지연 0~3000 ms, 속도 0.1~180°/s 범위로 입력하세요.")
    zed, fixed = views(cfg, front, lens)
    pick = [selected-1] if selected else [0,1]
    start = (cfg["pan"],cfg["tilt"])
    actual = start
    history, rows = [], []
    lag = math.ceil(delay_ms*HZ/1000)
    for step in range(STEPS+1):
        feet = positions(cfg,step)
        status = reason(zed, feet, pick)
        aim = angles(cfg, feet[pick].mean(axis=0)+[0,.875,0])
        loss = ("P1 검출 누락" if 0 in pick and 80<=step<89 else
                "깊이 누락" if 98<=step<108 else
                "전면 가림·잘림" if status else "조준 범위 밖" if not aim else "")
        history.append((aim,loss))
        target, note = history[step-lag] if step>=lag else (None,"시작 지연")
        if not note and step:
            limit = speed/HZ
            actual = tuple(a+max(-limit,min(limit,b-a)) for a,b in zip(actual,target))
            if any(abs(a-b)>.005 for a,b in zip(actual,target)):
                note = "회전 중"
        def check(position, message):
            if position is None:
                return Check(None,None,status,"조준 범위 밖",message)
            pan,tilt = position
            rear = fixed if position==start else views(dict(cfg,pan=pan,tilt=tilt),front,lens)[1]
            return Check(pan,tilt,status,reason(rear,feet,pick),message)
        rows.append((check(start,""),check(aim,""),check(actual,note)))
    return rows


def save_report(path, rows, cfg, selected, delay, speed, calibrated):
    with open(path, "w", encoding="utf-8-sig", newline="") as stream:
        out = csv.writer(stream)
        keys = ("x","y","z","yaw","tilt_bias","width","depth","center_x","center_z")
        conditions = [selected,delay,speed,int(calibrated),PATHS[cfg.get("path_index",0)]]+[cfg[k] for k in keys]
        out.writerow(["time_s","mode","pan_deg","tilt_deg","both_visible","zed","canon","motion",
                      "subject_id_0_group","delay_ms","speed_deg_s","calibrated_lens","scenario",*keys])
        for step, group in enumerate(rows):
            for mode, row in zip(TYPES,group):
                out.writerow([round(step/HZ,4),mode,row.pan,row.tilt,int(row.clear),
                              row.front,row.rear,row.note,*conditions])


def project(view, xyz):
    """Return normalized screen coordinates and forward distance for front-facing points."""
    w,h,fx,fy,cx,cy = view.intrinsics
    local = (np.asarray(xyz)-view.center) @ view.axes.T
    valid = local[:,2]>.05
    uv = np.full((len(xyz),2),np.nan)
    uv[valid] = local[valid,:2]/local[valid,2,None]*[fx,fy]+[cx,cy]
    if view.lens:
        inside = valid & ((uv>=-.5)&(uv<[w-.5,h-.5])).all(axis=1)
        uv[inside] = warp(uv[inside],view.lens)
        uv[~inside] = np.nan
    return (uv+.5)/[w,h], local[:,2]


def render_rear(cfg, lens, step, check):
    image = Image.new("RGB",(640,360),"#101827")
    draw = ImageDraw.Draw(image)
    if check.pan is None:
        draw.text((270,170),"OUT OF RANGE",fill="#ff977e")
        return image
    view = views(dict(cfg,pan=check.pan,tilt=check.tilt),lens=lens)[1]
    feet = positions(cfg,step)
    width,height = view.intrinsics[:2]
    scale = min(640/width,360/height)
    size = np.array([width,height])*scale
    offset = (np.array(image.size)-size)/2
    draw.rectangle((*offset,*(offset+size)),fill="#1c263a")
    for i in (1,2):
        draw.line((offset[0]+i*size[0]/3,offset[1],offset[0]+i*size[0]/3,offset[1]+size[1]),fill="#364660")
        draw.line((offset[0],offset[1]+i*size[1]/3,offset[0]+size[0],offset[1]+i*size[1]/3),fill="#364660")
    _,depths = project(view,feet)
    for i in np.argsort(-depths):
        # Project a simplified standing figure, drawing farthest performer first.
        color = COLORS[i]
        stride = .06*math.sin(step/STEPS*8*math.pi)
        pts = [[0,1.62],[0,1.42],[0,.78]]
        for side in (-1,1):
            pts.extend([(side*.19,1.36),(side*.26,.82),(side*(.13+stride),0)])
        xyz = feet[i]+np.array([[x,y,0] for x,y in pts])
        uv,z = project(view,xyz)
        xy = uv*size+offset
        thick = int(min(140,max(2,.14*view.intrinsics[3]*scale/max(.05,z[1]))))
        for a,b in ((2,5),(2,8),(1,3),(1,6),(3,4),(6,7),(1,2)):
            if np.isfinite(xy[[a,b]]).all():
                draw.line((*xy[a],*xy[b]),fill=color,width=thick*(2 if a==1 and b==2 else 1))
        if np.isfinite(xy[0]).all():
            x,y = xy[0]
            draw.ellipse((x-thick,y-thick,x+thick,y+thick),fill=color)
            draw.text((x+thick+3,y-6),f"P{i+1}",fill=color)
    for axis in (0,1):
        if offset[axis]>.5:
            for start,end in ((0,offset[axis]-1),(offset[axis]+size[axis],image.size[axis])):
                rect = [0,0,*image.size]
                rect[axis],rect[axis+2] = start,end
                draw.rectangle(rect,fill="#101827")
    return image
