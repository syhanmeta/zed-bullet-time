"""Deterministic front/rear optical delay sweep, no device/network."""
import argparse
import csv
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.optical_sync import estimate


def stream(fps,lag,seed,schedule,loss=.01):
    rng = np.random.default_rng(seed)
    phase = rng.random()/fps
    offsets = np.arange(int(fps*12))/fps + phase
    # Finite exposure: integrate eight subintervals about the frame centre.
    centres = offsets[:,None]-lag+(np.arange(8)-3.5)/(16*fps)
    exposure = np.zeros(centres.shape,bool)
    for start,end in schedule:
        exposure |= (centres>=start)&(centres<end)
    values = 45+160*exposure.mean(axis=1)+rng.normal(0,3,len(offsets))
    stamps = offsets+rng.uniform(-.002,.002,len(offsets))
    return [(t,value) for t,value in zip(stamps,values) if rng.random()>=loss]


PULSES = [(2.,2.5),(3.18,4.14),(5.,5.41),(6.69,7.4),(8.83,9.45)]


def run(path):
    rows = []
    rates = [(15,60000/1001),(30,25),(30,30000/1001),(60,30000/1001),
             (60,50),(24,25),(30,60)]
    for a,b in rates:
        for ms in (-1500,-250,0,75,120,350,1200,1800):
            for seed in range(10):
                front = stream(a,0,seed,PULSES)
                rear = stream(b,ms/1000,seed+31,PULSES)
                limit = 500/a+500/b+5
                try:
                    data = estimate(front,rear)
                    error = round(data["delay_ms"]-ms,1)
                    rows.append([a,b,ms,seed,data["delay_ms"],error,round(limit,2),
                                 "ok" if abs(error)<=limit else "outside"])
                except ValueError:
                    rows.append([a,b,ms,seed,"","",round(limit,2),"retry"])
    with path.open("w",encoding="utf-8-sig",newline="") as stream_out:
        out = csv.writer(stream_out)
        out.writerow(["zed_fps","rear_fps","delay_ms","seed","estimate_ms","error_ms","test_limit_ms","status"])
        out.writerows(rows)
    values = [abs(r[5]) for r in rows if r[5]!=""]
    print(len(rows),"cases",len(values),"accepted",sum(r[-1]=="outside" for r in rows),"outside")
    print("absolute error median / p95 / max ms",np.round(np.percentile(values,[50,95,100]),2))
    if any(r[-1]=="outside" for r in rows) or len(values)<.95*len(rows):
        raise SystemExit(1)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("optical-qa.csv"))
    run(parser.parse_args().out)
