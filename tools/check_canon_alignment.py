"""Offline repeatability check. Run python -m tools.check_canon_alignment."""
from collections import Counter

import numpy as np

from bt.canon import angles,validate
from bt.canon_alignment import fit
from bt.canon_preflight import example


def main():
    rng = np.random.default_rng(79)
    accepted = []
    rejected = Counter()
    for _ in range(500):
        cfg = validate(dict(example(),x=rng.uniform(-.5,.5),y=rng.uniform(-.4,.4),z=rng.uniform(-7,-5)))
        truth = dict(cfg,yaw=180+rng.uniform(-4,4),tilt_bias=rng.uniform(-3,3))
        rows = []
        for x in [-1.7,0,1.7,.65]:
            xyz = (x,rng.uniform(-.4,.5),rng.uniform(-3,-2))
            p,t = angles(truth,xyz)
            rows.append((*xyz,p+rng.normal(0,.12),t+rng.normal(0,.12)))
        result = fit(cfg,rows)
        if result["reason"]:
            rejected[result["reason"]] += 1
        else:
            accepted.append([np.linalg.norm(result[key][-1]) for key in ("errors","residuals")])
    print("Accepted",len(accepted),"of 500")
    print("Independent point median and p95 (before, after) in degrees:")
    print(np.percentile(accepted,[50,95],axis=0))
    for reason,count in rejected.items():
        print(count,reason)


if __name__=="__main__":
    main()
