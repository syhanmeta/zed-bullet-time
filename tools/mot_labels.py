"""Convert consecutive MOT ground truth to the 1-based Orbit player QA format."""
import argparse
import configparser
import csv
import json
from pathlib import Path


def convert(info,gt,dest):
    cfg = configparser.ConfigParser()
    cfg.read(info,encoding="utf-8-sig")
    seq = cfg["Sequence"]
    w,h,n = [seq.getint(k) for k in ("imWidth","imHeight","seqLength")]
    if min(w,h,n)<=0:
        raise ValueError("invalid sequence dimensions")
    frames = [{} for _ in range(n)]
    with gt.open(encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            i,key = map(int,row[:2])
            x,y,width,height,visible = map(float,row[2:7])
            if not visible:
                continue
            if not 1<=i<=n or key in frames[i-1]:
                raise ValueError("invalid sample or duplicate ID")
            box = [max(0,x/w),max(0,y/h),min(1,(x+width)/w),min(1,(y+height)/h)]
            if not (box[0]<box[2] and box[1]<box[3]):
                raise ValueError("invalid normalized box")
            frames[i-1][key] = box
    with dest.open("x",encoding="utf8") as f:
        for i,players in enumerate(frames,1):
            f.write(json.dumps(dict(sample=i,players=[
                dict(id=k,box=b) for k,b in players.items()]))+"\n")


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("info",type=Path)
    p.add_argument("gt",type=Path)
    p.add_argument("dest",type=Path)
    args = p.parse_args()
    convert(args.info,args.gt,args.dest)
