"""Repeatable comparison of masked depth recovery versus a temporal median."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

from bt.bundle import Take
from bt.mock_capture import render_view, ring_cameras
from bt.temporal import recover, _median


def evaluate(take, camera, frame, radius, truth, hidden):
    rgb = take.read_rgb(camera,frame)
    depth = take.read_depth_m(camera,frame)
    hidden = hidden & (truth>0)
    masked = np.where(hidden,0,depth)
    output, stats = recover(take,camera,frame,rgb,masked,radius)
    assert np.array_equal(output[masked>0],masked[masked>0])
    samples = np.stack([take.read_depth_m(camera,i)[hidden] for i in stats["neighbors"]])
    baseline = _median(samples,samples>0)

    def score(z):
        accepted = z>0
        err = abs(z[accepted]/truth[hidden][accepted]-1)
        return dict(filled=int(accepted.sum()), over_5pct=int((err>.05).sum()),
                    median_relative=float(np.median(err)) if err.size else None,
                    p90_relative=float(np.percentile(err,90)) if err.size else None)
    return dict(hidden=int(hidden.sum()), median=score(baseline), temporal=score(output[hidden]))


class MovingScene:
    fps = 30
    frame_count = 60
    timestamps_ms = []

    def __init__(self,frame,radius):
        cam = ring_cameras(1,320,180)[0]
        self.views = {i:render_view(cam,i/self.fps,self.frame_count/self.fps,noise=False)
                      for i in range(frame-radius,frame+radius+1)}

    def read_rgb(self,camera,i):
        return self.views[i][0]

    def read_depth_m(self,camera,i):
        return self.views[i][1]


def benchmark(root, frame, radius, fold=0):
    take = Take.load(root)
    camera = take.cameras[0].id
    if not radius <= frame < take.frame_count-radius:
        raise ValueError("benchmark requires a full window")
    d = take.read_depth_m(camera,frame)
    y,x = np.indices(d.shape)
    real = evaluate(take,camera,frame,radius,d,(x//32+2*(y//32))%5==fold)
    folder = root / "bullet/3d_moge2"
    if (folder / "mesh.glb").exists():
        from bt.fusion import front_view
        from bt.temporal import anchor_front
        cam = take.cameras[0]
        hidden = ((x//32+2*(y//32))%5==fold) & (d>0)
        masked = np.where(hidden,0,d)
        rgb = take.read_rgb(camera,frame)
        metadata = json.loads((folder/"index.json").read_text(encoding="utf8"))
        if metadata["frame"] == frame:
            front,_ = front_view(root,take,frame,(cam,cam.pose,masked,rgb))
            raw = front[2].copy()
            z,_ = recover(take,camera,frame,rgb,masked,radius)
            anchor_front(front[2],masked,z)
            common = hidden & (raw>0) & (front[2]>0)
            errors = abs(np.stack([raw[common],front[2][common]]) / d[common] - 1)
            real["moge_then_moge_temporal"] = dict(common=int(common.sum()),
                median=np.median(errors,axis=1).tolist(),
                p90=np.percentile(errors,90,axis=1).tolist(),
                mean=errors.mean(1).tolist())
    _, natural = recover(take,camera,frame,take.read_rgb(camera,frame),d,radius)
    moving = {}
    for i in [23,30,37]:
        sim = MovingScene(i,radius)
        masks = np.stack([v[2] for v in sim.views.values()])
        changing = masks.any(0) & ~masks.all(0)
        moving[i] = evaluate(sim,"cam0",i,radius,sim.read_depth_m("cam0",i),changing)
    return dict(fold=fold,natural=natural, real_holdout=real, moving_boundaries=moving)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("take",type=Path)
    p.add_argument("--frame",type=int,required=True)
    p.add_argument("--radius",type=int,default=8,choices=range(1,23))
    p.add_argument("--fold",type=int,choices=range(5),default=0)
    args = p.parse_args()
    print(json.dumps(benchmark(args.take,args.frame,args.radius,args.fold),indent=2))
