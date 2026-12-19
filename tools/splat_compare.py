"""Run python -m tools.splat_compare OUTPUT from the project root."""
from pathlib import Path
from bt.bundle import Take,CameraInfo
from bt.mock_capture import render_view
from bt.concert import cloud,members
import numpy as np,time,subprocess,os
from PIL import Image,ImageDraw
import argparse
parser=argparse.ArgumentParser(description="Compare a 640x360 four-camera mock at frame 10")
parser.add_argument("output",type=Path)
parser.add_argument("--take",type=Path,default=Path("captures/ring4"))
args=parser.parse_args()
d=args.output
d.mkdir(parents=True,exist_ok=True)
t=Take.load(args.take)
if len(t.cameras)!=4 or t.frame_count<11:
    parser.error("Expected a four-camera ring mock with at least 11 frames")
i=10
pivot=np.array(t.pivot)
centers=members(t.read_bodies(i),pivot)
cams=t.cameras
raw=[(c,t.read_depth_m(c.id,i),t.read_rgb(c.id,i)) for c in cams]
for high,name in enumerate(["base","detail"]):
 times=[]
 for _ in range(12):
  start=time.perf_counter()
  data=b"".join(cloud(c,pivot,140,z,rgb,high,centers.values()) for c,z,rgb in raw)
  times.append(1000*(time.perf_counter()-start))
 print(name,len(data),np.median(times))
 pts=np.frombuffer(data,dtype=[("xyz","<i2",3),("color","u1",4)])
 x,y,z=pts["xyz"].astype(float).T
 (d/(name+".bin")).write_bytes(pts[(np.hypot(x,z)<1400)&(y>-945)].tobytes())
subprocess.run(["node","tools/splat_browser.cjs",str(d)],env=dict(os.environ,NODE_PATH=str(Path(".deps/qa/node_modules").resolve())),check=True)
ref=CameraInfo('ref',960,540,540/.78,540/.78,479.5,269.5,cams[0].world_from_cam)
rgb,depth,mask=render_view(ref,i/t.fps,t.frame_count/t.fps,None,False)
out=Image.new("RGB",(1200,580),"#0b081b")
draw=ImageDraw.Draw(out)
for k,name in enumerate(["points","smooth","detail"]):
 im=Image.open(d/(name+".png")).convert("RGB")
 arr=np.asarray(im).astype(float)
 pred=(arr!=arr[0,0]).any(axis=2)
 print(name,"IoU",(pred&mask).sum()/(pred|mask).sum(),"MAE",abs(arr[mask]-rgb[mask]).mean(),"missed",(mask&~pred).sum())
 out.paste(im.crop((280,0,680,540)),(400*k,40))
 draw.text((400*k+18,10),["01   Original","02   Gaussian","03   Gaussian + Detail"][k],fill="#ff659f",font_size=18)
out.save(d/"Compare.png")
