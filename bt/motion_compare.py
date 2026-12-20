"""Compare the shortlisted mounts on one identical two-performer rehearsal."""
import csv
from dataclasses import dataclass
from itertools import groupby

from .motion_review import HZ, PATHS, STEPS, positions, review
from .rig_plan import pinhole


@dataclass
class Comparison:
    index: int
    config: dict
    counts: tuple
    total: int
    longest: float
    first_bad: int
    flags: tuple
    travel: float
    front_misses: int
    rear_misses: int

    def rank(self, mode):
        # Prefer more clear samples, then a shorter continuous gap and less movement.
        return (-self.counts[mode], -sum(self.flags), self.longest, self.travel, self.index)


def front_clearance(cfg, front, selected):
    """Extra distance along the fixed ZED optical axis for the full centreline.
    Does not compensate for other performers, walls, lens distortion or body width.
    """
    w,h,fx,fy,cx,cy = front or pinhole(cfg["front"])
    left,right,up,down = cx+.5,w-.5-cx,cy+.5,h-.5-cy
    if min(left,right,up,down)<=0:
        return None
    extra = 0.
    for step in range(STEPS+1):
        for i,(x,y,z) in enumerate(positions(cfg,step),1):
            if selected and selected!=i:
                continue
            required = max(-x*fx/left,x*fx/right,-y*fy/down,(y+1.75)*fy/up)
            extra = max(extra,required+z)
    return float(extra)


def compare_options(configs, front, lens, selected, delay, speed, mode, cancel=None):
    if mode not in (0,1,2):
        raise ValueError("추적 방식을 선택하세요.")
    results = []
    for i,cfg in enumerate(configs):
        if cancel and cancel.is_set():
            return None
        rows = review(cfg,front,lens,selected,delay,speed)
        counts = tuple(sum(r[k].clear for r in rows[::4]) for k in range(3))
        flags = tuple(row[mode].clear for row in rows)
        first = next((j for j,ok in enumerate(flags) if not ok),None)
        # Each interval uses its starting sample. The end point adds no extra time.
        gap = max((len(list(chunk)) for ok,chunk in groupby(flags[:-1]) if not ok),default=0)
        travel = sum((cfg[k]-configs[0][k])**2 for k in "xyz")**.5
        results.append(Comparison(i,cfg,counts,len(rows[::4]),gap/HZ,first,flags,travel,
                                  sum(bool(row[mode].front) for row in rows),
                                  sum(bool(row[mode].rear) for row in rows)))
    return sorted(results,key=lambda row:row.rank(mode))


def save_summary(path,results,selected,delay,speed,mode):
    from .motion_review import TYPES
    with open(path,"w",encoding="utf-8-sig",newline="") as stream:
        out = csv.writer(stream)
        keys = ("x","y","z","yaw","tilt_bias","pan","tilt","width","depth","center_x","center_z")
        out.writerow(["rank","candidate_0_current","subject_0_group","mode","delay_ms","deg_per_sec",
                      "fixed","ideal","limited","total","longest_gap_s","first_miss_s","move_m","scenario","zed_misses_121","canon_misses_121",*keys])
        for rank,row in enumerate(results,1):
            out.writerow([rank,row.index,selected,TYPES[mode],delay,speed,*row.counts,row.total,
                          round(row.longest,3),"" if row.first_bad is None else round(row.first_bad/HZ,3),
                          round(row.travel,3),PATHS[row.config.get("path_index",0)],row.front_misses,row.rear_misses,*[row.config[k] for k in keys]])
