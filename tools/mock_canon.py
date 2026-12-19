"""Generate a synchronized ZED/Canon test take with withheld metric rear depth."""
from pathlib import Path
import argparse
import json
import numpy as np
from PIL import Image
from bt import mock_capture as mock
from bt.geometry import unproject_depth,transform_points
from bt.rear_calibration import project


def make(root,w=640,h=360):
    root = Path(root)
    take = mock.generate(root,frames=3,width=w,height=h,noise=False)
    rear = mock.ring_cameras(3,w,h,3.,0)[1]
    folder = root/"canon"
    folder.mkdir()
    frames = []
    for i in range(3):
        rgb,truth,_ = mock.render_view(rear,i/30,3/30,None,False)
        name = "%06d.jpg"%i
        Image.fromarray(rgb).save(folder/name,quality=96)
        frames.append(dict(frame=i,file=name,skew_ms=0,freed=dict(camera_id=1,pan=0,tilt=0,roll=0,zoom=0)))
        if i==1:
            np.save(root/"truth.npy",truth)
            c = take.cameras[0]
            depth = take.read_depth_m(c.id,i)
            xyz,ok = unproject_depth(depth,c.fx,c.fy,c.cx,c.cy)
            uv,z = project(rear,transform_points(c.pose,xyz))
            y,x = np.where(ok)
            a,b = np.rint(uv).astype(int).T
            shared = (a>=1)&(b>=1)&(a<w-1)&(b<h-1)&(z>.2)
            shared &= abs(truth[b.clip(0,h-1),a.clip(0,w-1)]-z)<.045
            ids = np.flatnonzero(shared)
            rng = np.random.default_rng(9)
            sel = rng.choice(ids,60,replace=False)
            pairs = np.column_stack((x,y,uv))[sel]
            (root/"pairs.json").write_text(json.dumps(pairs.tolist()))
    (folder/"sync.json").write_text(json.dumps(dict(source="simulation",tolerance_ms=40,
                                event_frame=1,frames=frames)))
    return rear


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    make(parser.parse_args().folder)
