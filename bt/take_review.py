"""Read-only take validation. A missing rear frame never becomes a synthetic observation."""
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image

LABELS = {"ok":"정상","none":"후면 없음","missing":"매칭 없음","time":"허용 시차 초과",
          "index":"시각표 오류","file":"후면 파일 없음","decode":"후면 영상 손상",
          "rgb":"정면 RGB 손상","depth":"깊이 손상","empty":"유효 깊이 없음"}


def metadata(take):
    path = Path(take.root)/"canon"/"sync.json"
    if not path.exists():
        return None
    try:
        info = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(info,dict) or not isinstance(info.get("frames"),list) or len(info["frames"])!=take.frame_count:
            return {}
        return info
    except (ValueError,OSError):
        return {}


def rear_path(take,info,i):
    if info is None:
        return None,"none"
    try:
        row = info["frames"][i]
        if not isinstance(row,dict) or type(row["frame"]) is not int or row["frame"]!=i:
            return None,"index"
        name = row["file"]
        if name is None:
            return None,"missing"
        if not isinstance(name,str) or not re.fullmatch("[0-9]+[.]jpg",name):
            return None,"index"
        values = row["skew_ms"],info["tolerance_ms"]
        if not all(type(x) in (float,int) and math.isfinite(x) for x in values) or not 0<values[1]<=100:
            return None,"index"
        # save_pair records the measured delta to three decimal places.
        if abs(values[0])>max(values[1],round(values[1],3)):
            return None,"time"
        path = Path(take.root)/"canon"/name
        if not path.is_file():
            return None,"file"
        return path,"ok"
    except (KeyError,TypeError,IndexError,OverflowError,OSError):
        return None,"index"


def read_rear(take,info,i):
    path,status = rear_path(take,info,i)
    if path:
        try:
            with Image.open(path) as im:
                if im.format=="JPEG":
                    return im.convert("RGB"),"ok"
        except (OSError,ValueError,Image.DecompressionBombError):
            pass
        status = "decode"
    return None,status


@dataclass(frozen=True)
class Quality:
    frame: int
    front: str
    depth_pct: float
    rear: str
    skew: float
    reused: bool
    freed: bool
    elapsed_ms: float = None

    def usable(self,dual=False,pose=False):
        return (self.front=="ok" and (not (dual or pose) or self.rear=="ok")
                and (not pose or self.freed))


def timeline_ms(take,info):
    clocks = [(r.get("elapsed_ms") if isinstance(r,dict) else None) for r in (info or {}).get("frames",[])]
    def consistent(ts):
        return (len(ts)==take.frame_count and all(type(v) in (int,float) and abs(v)<1e16 for v in ts)
                and all(y>x for x,y in zip(ts,ts[1:])))
    if consistent(clocks):
        return clocks,"elapsed_ms"
    if consistent(take.timestamps_ms or []):
        return take.timestamps_ms,"timestamps_ms"
    return [1000*i/take.fps for i in range(take.frame_count)],"nominal_fps"


def scan(take,info,cancel=None,progress=None):
    seen = set()
    rows = []
    clocks,_ = timeline_ms(take,info)
    for i in range(take.frame_count):
        if cancel and cancel.is_set():
            return None
        depth_pct = 100.
        front = "ok"
        for cam in take.cameras:
            try:
                with Image.open(take.frame_path(cam.id,i,"rgb")) as im:
                    if im.size!=(cam.width,cam.height):
                        raise ValueError()
                    im.load()
            except (OSError,ValueError,Image.DecompressionBombError):
                front = "rgb"
                depth_pct = None
                break
            try:
                with Image.open(take.frame_path(cam.id,i,"depth")) as im:
                    if im.format!="PNG" or im.mode not in ("I;16","I","I;16B") or im.size!=(cam.width,cam.height):
                        raise ValueError()
                    valid = np.count_nonzero(np.asarray(im))
                if valid==0:
                    front = "empty"
                depth_pct = min(depth_pct,valid*100/(cam.width*cam.height))
            except (OSError,ValueError,Image.DecompressionBombError):
                front = "depth"
                depth_pct = None
                break
        rear,status = read_rear(take,info,i)
        reused = pose = False
        skew = None
        if rear is not None:
            row = info["frames"][i]
            reused = row["file"] in seen
            seen.add(row["file"])
            skew = float(row["skew_ms"])
            fd = row.get("freed")
            pose = isinstance(fd,dict) and all(type(fd.get(k)) in (float,int) and
                    -1e8<fd[k]<1e8 for k in ("camera_id","zoom","pan","tilt","roll"))
        rows.append(Quality(i,front,depth_pct,status,skew,reused,pose,clocks[i]-clocks[0]))
        if progress:
            progress(i+1)
    return rows


def separation_ms(a,b,fps):
    if a.elapsed_ms is None or b.elapsed_ms is None:
        return (a.frame-b.frame)*1000/fps
    return a.elapsed_ms-b.elapsed_ms


def nearest(rows,index,fps,dual,pose=False):
    """Closest usable frame within half a second. Never apply it automatically."""
    candidates = [r for r in rows if abs(separation_ms(r,rows[index],fps))<=500 and r.usable(dual,pose)]
    def rank(r):
        return abs(separation_ms(r,rows[index],fps)),r.reused,abs(r.skew or 0),-r.depth_pct,r.frame
    return min(candidates,key=rank).frame if candidates else None


def export(path,rows):
    with open(path,"w",encoding="utf-8-sig",newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["frame","elapsed_ms","front","valid_depth_pct","rear","skew_ms","rear_reused","freed_present"])
        for row in rows:
            out.writerow([row.frame,row.elapsed_ms,row.front,None if row.depth_pct is None else round(row.depth_pct,2),
                          row.rear,row.skew,int(row.reused),int(row.freed)])
