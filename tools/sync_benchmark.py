"""Reproduce the mixed-FPS pairing report on simulated timestamps, no camera needed."""
from pathlib import Path
import json
import sys

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.frame_sync import MediaClock,limit
from bt.canon import match_frames


def trial(front_rate,rear_rate):
    rng = np.random.default_rng(7)

    def stream(fps,lag):
        clock = MediaClock()
        t = 0
        for i in range(round(601*fps)):
            pts = i/fps
            t = max(t+.0001,pts+lag+rng.uniform(0,.006)+(.014 if i%57==18 else 0))
            yield clock.map(t,pts)

    front = list(stream(front_rate,0))[:front_rate*600]
    rear = [(t,None) for t in stream(rear_rate*1.000065,.12)]
    window = limit(rear,dict(tolerance=40))
    pairs = list(match_frames(front,rear,120,window))
    errors = [abs(e) for j,e in pairs if j is not None]
    used = {j for j,e in pairs if j is not None}
    return dict(zed=front_rate,canon=round(rear_rate,3),frames=len(pairs),
                miss=len(pairs)-len(errors),reused=len(errors)-len(used),
                p95_ms=round(float(np.percentile(errors,95)),3),max_ms=max(errors))


if __name__=="__main__":
    rates = [(30,60000/1001),(30,30000/1001),(60,30000/1001),
             (30,25),(60,50),(15,60000/1001),(60,60000/1001)]
    print(json.dumps([trial(a,b) for a,b in rates],indent=2))
