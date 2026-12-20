"""Test independent E-BARD stills through the live JPEG detector protocol."""
import argparse
import base64
import csv
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image
import torch

from train_court import dataset
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.court import Confirmation


def run(path,out):
    images,targets = dataset(path,"test","cpu")
    counts = [[0,0,0] for _ in range(2)]
    with out.open("x",encoding="utf8",newline="") as stream, subprocess.Popen(
            [sys.executable,"-u",str(Path(__file__).with_name("director_vision.py")),"--court"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        writer = csv.writer(stream)
        writer.writerow(["sample","class","label_x","label_y","pred_x","pred_y","score",
                         "accepted","distance_px","tp","fp","fn","inference_ms"])
        try:
            for index,(frame,truth) in enumerate(zip(images.numpy(),targets.tolist()),1):
                buf = io.BytesIO()
                image = Image.fromarray(frame).resize((640,360))
                image.save(buf,"JPEG",quality=85)
                start = time.perf_counter()
                proc.stdin.write(base64.b64encode(buf.getvalue())+b"\n")
                proc.stdin.flush()
                result = json.loads(proc.stdout.readline())
                delay = round((time.perf_counter()-start)*1000,2)
                centres = result["centres"]
                measured = Confirmation().filter(0,result)["court"]
                for j,(name,radius) in enumerate((("ball",8),("hoop",14))):
                    x,y = truth[j]
                    u,v,score = centres[j]
                    valid = x>=0
                    distance = math.hypot(640*(x-u),352*(y-v)) if valid else None
                    accept = measured[name] is not None
                    hit = valid and accept and distance<=radius
                    flags = [int(hit),int(accept and not hit),int(valid and not hit)]
                    counts[j] = [n+m for n,m in zip(counts[j],flags)]
                    writer.writerow([index,name,x,y,u,v,score,int(accept),distance,*flags,delay])
        finally:
            proc.stdin.close()
    if proc.returncode:
        raise RuntimeError("detector process stopped")
    print("ball, hoop [TP FP FN]",counts)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    run(args.data,args.out)
