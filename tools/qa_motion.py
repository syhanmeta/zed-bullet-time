"""Run the offline motion matrix with no camera, socket, GUI, or model."""
import argparse
import csv
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from bt.motion_compare import compare_options
from bt.motion_review import PATHS, HZ
from bt.rig_plan import DEFAULTS
from bt.rig_search import recommend


def run(path):
    base,picks,_,_ = recommend(DEFAULTS,[[-3,3],[0,1.5],[-9,-5.5]])
    configs = [base.config]+[r.config for r in picks]
    cases = []
    for scenario,name in enumerate(PATHS):
        placements = [dict(cfg,path_index=scenario) for cfg in configs]
        for person in range(3):
            control = None
            for delay,speed in [(0,180),(250,30),(1000,5)]:
                results = compare_options(placements,None,None,person,delay,speed,2)
                baseline = next(r for r in results if r.index==0)
                invariant = {r.index:r.counts[:2] for r in results}
                if control is not None and control!=invariant:
                    raise AssertionError("Fixed or ideal coverage changed with delay")
                control = invariant
                if results[0].counts[2]<baseline.counts[2]:
                    raise AssertionError("Ranking excluded the current position")
                for rank,r in enumerate(results,1):
                    if len(r.flags)!=121 or r.total!=31 or sum(r.flags[::4])!=r.counts[2]:
                        raise AssertionError("Timeline disagrees with summary")
                    if not all(0<=n<=r.total for n in r.counts) or not 0<=r.longest<=10:
                        raise AssertionError("Invalid visibility metric")
                    cfg = r.config
                    cases.append([name,person,delay,speed,rank,r.index,*r.counts,r.total,
                                  round(r.longest,3),"" if r.first_bad is None else round(r.first_bad/HZ,3),
                                  *[cfg[k] for k in ("x","y","z","pan","tilt")]])
                if person==0 and delay==250:
                    best = results[0]
                    print(name,baseline.counts[2],"->",best.counts[2],"candidate",best.index,
                          "gap",round(best.longest,2))
    with path.open("w",encoding="utf-8-sig",newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["scenario","subject_0_group","delay_ms","deg_per_sec","rank",
                      "candidate_0_current","fixed","ideal","limited","total","longest_gap_s",
                      "first_miss_s","x","y","z","pan","tilt"])
        out.writerows(cases)
    print("PASS",len(cases),"placement results")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("motion-qa.csv"))
    run(parser.parse_args().out)
