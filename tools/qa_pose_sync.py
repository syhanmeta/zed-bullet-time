"""Offline D1/video delay test with a moving, JPEG-compressed textured wall."""
import csv
import io
from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.pose_sync import displacement,estimate,spectrum


def angle(t):
    return 6*np.sin(2.15*t+.45*np.cos(t))+3*np.cos(3.81*t)+1.1*np.sin(6.3*t+.7)


def video(fps,delay):
    texture = np.random.default_rng(147).integers(0,256,(180,640),np.uint8)
    source = Image.fromarray(texture)
    last = -1
    for stamp in np.arange(0,12,1/fps):
        if stamp-last<.06:
            continue
        last = stamp
        shift = 160+angle(stamp-delay/1000)*5
        image = source.transform((320,180),Image.AFFINE,(1,0,shift,0,1,0),Image.BILINEAR)
        pixels = io.BytesIO()
        image.save(pixels,"JPEG",quality=80)
        yield stamp,pixels.getvalue()


def encoder(rate,delay,sign=1):
    rng = np.random.default_rng(17+int(rate))
    return [(float(t+rng.uniform(-.002,.002)),dict(camera_id=1,zoom=300,focus=4,tilt=0,
            pan=round(float(sign*angle(t-delay/1000)+rng.normal(0,.008)),3)))
            for t in np.arange(0,12,1/rate) if rng.random()>.005]


def pairs(fps,delay):
    prev = None
    rows = []
    for stamp,jpg in video(fps,delay):
        curr = spectrum(jpg)
        if prev:
            delta = displacement(prev[1],curr)
            if delta:
                rows.append((prev[0],stamp,*delta))
        prev = stamp,curr
    return rows


def run(path):
    results = []
    for fps in (15,25,30000/1001,60000/1001):
        for lag in (120,450):
            rows = pairs(fps,lag)
            for rate in (24,60):
                for delay in (-321,-43,0,73,242,579):
                    r = estimate(rows,encoder(rate,delay),lag)
                    results.append((fps,lag,rate,delay,r["freed_delay_ms"],
                                    abs(r["freed_delay_ms"]-delay),r["correlation"],r["error_p90_px"]))
    with open(path,"w",encoding="utf-8-sig",newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["video_fps","video_delay_ms","d1_fps","d1_delay_ms","estimate_ms",
                      "abs_error_ms","correlation","p90_px"])
        out.writerows(results)
    errors = np.array([row[5] for row in results])
    print(len(results),"cases, median/p95/max error ms",np.percentile(errors,[50,95,100]))
    if errors.max()>30:
        raise SystemExit(1)


if __name__=="__main__":
    run(sys.argv[1] if len(sys.argv)>1 else "pose-qa.csv")
