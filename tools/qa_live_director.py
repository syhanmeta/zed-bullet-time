"""Pace a short local JPEG sequence through the actual CAM 01 sampler and detector."""
import argparse
import base64
import io
import json
from pathlib import Path
from queue import Empty
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt import live
from bt.director import Analyst
from bt.director_worker import Detector


def benchmark(folder,fps,count,court,collector=None):
    if not 1<=fps<=120 or not 1<=count<=500:
        raise ValueError("use 1-120 fps and 1-500 frames")
    frames = []
    for i in range(1,count+1):
        with Image.open(folder/("%06d.jpg"%i)) as image:
            image.thumbnail((640,360))
            frames.append(np.asarray(image.convert("RGB")))
    data = io.BytesIO()
    Image.fromarray(frames[0]).save(data,"JPEG",quality=85)
    jpeg = base64.b64encode(data.getvalue()).decode("ascii")
    old_emit = live.emit
    sent,done,lag,events = [],[],[],[]
    detector = Detector(court=court)
    feed = None

    def send(line):
        packet = json.loads(line[10:])
        sent.append(packet["seq"])
        detector.submit(packet)
        if collector:
            collector.frame(packet)

    def drain():
        while True:
            try:
                result = detector.results.get_nowait()
            except Empty:
                break
            if result is None:
                raise RuntimeError("detector stopped")
            seq,t,_ = result
            done.append(seq)
            lag.append(1000*(time.monotonic()-t))
        while True:
            try:
                _,event = detector.events.get_nowait()
                events.append([event["kind"],event["seq"]])
                if collector:
                    collector.note("candidate",event,"basketball")
            except Empty:
                break

    try:
        for _ in range(4):
            detector.submit(dict(seq=0,clock=time.monotonic(),views=[dict(image=jpeg)]))
            if detector.results.get(timeout=60) is None:
                raise RuntimeError("warmup failed")
        detector.analyst = Analyst()
        live.emit = send
        feed = live.AnalysisFeed()
        start = time.monotonic()
        for i,frame in enumerate(frames):
            target = start+i/fps
            while time.monotonic()<target:
                drain()
                time.sleep(.001)
            feed.submit(i+1,target,frame)
        feed.close()
        feed = None
        deadline = time.monotonic()+3
        while time.monotonic()<deadline:
            drain()
            if done and done[-1]==sent[-1]:
                break
            time.sleep(.002)
        if not done:
            raise RuntimeError("no detector output")
        return dict(input_frames=count,fps=fps,court=court,sent=len(sent),processed=len(done),
                    hz=round(len(done)*fps/count,2),p50_ms=round(float(np.median(lag)),1),
                    p95_ms=round(float(np.percentile(lag,95)),1),last_seq=done[-1],
                    max_gap_ms=round(max(np.diff(done),default=0)*1000/fps,1),events=events)
    finally:
        if feed:
            feed.close()
        live.emit = old_emit
        detector.close()


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--fps",type=float,default=25)
    p.add_argument("--count",type=int,default=300)
    p.add_argument("--court",action="store_true")
    p.add_argument("--collect",action="store_true",help="Test the writer in a temporary directory")
    a = p.parse_args()
    if a.collect:
        import tempfile
        from bt.training_capture import TrainingCapture
        with tempfile.TemporaryDirectory() as root:
            sink = TrainingCapture(root)
            try:
                result = benchmark(a.folder,a.fps,a.count,a.court,sink)
            finally:
                sink.close()
                sink.thread.join()
            if sink.error:
                raise RuntimeError(sink.error)
            result.update(saved=sink.saved,dropped=sink.dropped,bytes_used=sink.used)
            print(json.dumps(result))
    else:
        print(json.dumps(benchmark(a.folder,a.fps,a.count,a.court)))
