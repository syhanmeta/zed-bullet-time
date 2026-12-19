"""Compare two matched UE renders and estimate depth error on withheld ZED tiles."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
from bt.bundle import Take
from bt.depth_completion import guided_resize, calibrate
from bt.fusion import moge_grid


def holdout(pred, depth, block):
    y, x = np.indices(depth.shape)
    errors = []
    for k in range(5):
        hidden = ((x//block + 2*(y//block)) % 5 == k) & (depth>0) & (pred>0)
        local, stats = calibrate(pred, np.where(hidden,0,depth))
        global_depth = pred[hidden] * stats["scale"]
        errors.append(abs(np.stack((global_depth,local[hidden]))/depth[hidden]-1))
    a = np.concatenate(errors,axis=1)
    return dict(pixels=a.shape[1], global_then_local_median=np.median(a,axis=1).tolist(),
                global_then_local_p90=np.percentile(a,90,axis=1).tolist())


def compare(root, before, after):
    manifests = [json.loads((folder/"manifest.json").read_text(encoding="utf8"))
                 for folder in (before,after)]
    if any(manifests[0][key]!=manifests[1][key] for key in ("plan","camera","fps")):
        raise ValueError("camera plans differ")
    plan = manifests[0]["plan"]
    frame = plan[0]["capture_frame"]
    take = Take.load(root)
    cam = take.cameras[0]
    rgb = take.read_rgb(cam.id,frame)
    folder = root/"bullet/3d_moge2"
    if not np.array_equal(rgb,np.asarray(Image.open(folder/"input.png").convert("RGB"))):
        raise ValueError("frontal image mismatch")
    pred = guided_resize(moge_grid(folder/"mesh.glb"),rgb)
    ref = take.read_depth_m(cam.id,frame)
    report = dict(frame=frame, frames=len(plan), holdout={size:holdout(pred,ref,size)
                  for size in (32,64)})
    for label, folder in (("before",before),("after",after)):
        coverage = []
        for i in range(len(plan)):
            with Image.open(folder/"png"/("Fusion.%04d.png"%i)) as im:
                coverage.append(float((np.asarray(im.getchannel("A"))>127).mean()))
        report[label] = dict(mean_alpha_coverage=float(np.mean(coverage)), coverage=coverage)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("take","before","after"):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.take,args.before,args.after),indent=2))
