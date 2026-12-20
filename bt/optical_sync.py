"""Estimate rear minus front media-clock offset from a shared visual cue."""
import io
import math
import queue
from statistics import median
import threading
import time

import numpy as np
from PIL import Image

DURATION = 12
MAX_DELAY = 2000


def parse_measure(command):
    args = command.split()
    if len(args)!=10 or args[0]!="light" or not args[1].isascii() or not args[1].isdigit() or len(args[1])>12:
        return None
    try:
        coords = list(map(float,args[2:]))
    except ValueError:
        return None
    boxes = (coords[:4],coords[4:])
    for x,y,r,b in boxes:
        if not (0<=x<r<=1 and 0<=y<b<=1 and r-x>=.01 and b-y>=.01):
            return None
    return args[1],boxes


def luminance(pixels, box):
    h,w = pixels.shape[:2]
    x,y,r,b = box
    patch = pixels[int(y*h):math.ceil(b*h),int(x*w):math.ceil(r*w)]
    step = max(1,max(patch.shape[:2])//36)
    return round(float(patch[::step,::step,:3].mean()),2)


def from_jpeg(jpg, box):
    with Image.open(io.BytesIO(jpg)) as im:
        im.draft("RGB",(320,180))
        return luminance(np.asarray(im.convert("RGB")),box)


def transitions(samples):
    if len(samples)<24:
        raise ValueError("수신 프레임이 부족합니다.")
    stamp,light = np.asarray(samples,dtype=float).T
    dt = np.diff(stamp)
    if not np.isfinite([stamp,light]).all() or np.any(dt<=0):
        raise ValueError("영상 시각이 잘못됐습니다. 연결을 다시 확인하세요.")
    period = float(np.median(dt))
    if period>.125 or stamp[-1]-stamp[0]<5 or np.max(dt)>max(.25,period*4):
        raise ValueError("영상이 끊겼거나 수신 속도가 부족합니다.")
    low,high = np.percentile(light,[10,90])
    if high-low<25:
        raise ValueError("밝기 차이가 작습니다. 표시등만 보이도록 영역을 좁히세요.")
    # Hysteresis plus two stable samples. Timestamp the midpoint of the first crossing.
    state = light[0]>(low+high)/2
    edges = []
    for i in range(1,len(light)-1):
        values = light[i:i+2]
        if (not state and min(values)>low+.65*(high-low)) or (state and max(values)<low+.35*(high-low)):
            state = not state
            edges.append((float((stamp[i]+stamp[i-1])/2),bool(state)))
    if not 6<=len(edges)<=26:
        raise ValueError("표시등을 불규칙한 간격으로 4~5회 켰다 끄세요.")
    intervals = [edges[i+2][0]-edges[i][0] for i in range(len(edges)-2)]
    if max(intervals)-min(intervals) < max(.08,2*period):
        raise ValueError("주기가 반복되어 시차를 구분하기 어렵습니다. 간격과 길이를 바꾸세요.")
    return edges,period


def estimate(front, rear):
    a,ta = transitions(front)
    b,tb = transitions(rear)
    tolerance = min(.14,max(.035,.85*(ta+tb)))
    candidates = {}
    # Match edges of the same polarity one-to-one, permitting dropped transitions.
    for t,up in a:
        for u,other in b:
            lag = u-t
            if up!=other or abs(lag)>MAX_DELAY/1000+tolerance:
                continue
            pairs = []
            last = -1
            for i,(s,polarity) in enumerate(a):
                errors = [(abs(v-s-lag),j) for j,(v,p) in enumerate(b)
                          if j>last and polarity==p and abs(v-s-lag)<=tolerance]
                if errors:
                    _,last = min(errors)
                    pairs.append((i,last))
            diffs = [b[j][0]-a[i][0] for i,j in pairs]
            if len(diffs)<6:
                continue
            shift = median(diffs)
            errors = [abs(v-shift) for v in diffs]
            candidates[tuple(pairs)] = (len(pairs),-median(errors),shift,errors)
    if not candidates:
        raise ValueError("두 영역에서 일치하는 밝기 변화가 부족합니다.")
    best = max(candidates,key=lambda k:candidates[k][:2])
    count,_,shift,errors = candidates[best]
    span = a[best[-1][0]][0]-a[best[0][0]][0]
    if count<.75*max(len(a),len(b)) or span<3:
        raise ValueError("공통 신호가 짧거나 일치율이 낮습니다. 6초 이상에 걸쳐 반복하세요.")
    if any(n>=count-2 and abs(other-shift)>2*tolerance for n,_,other,_ in candidates.values()):
        raise ValueError("주기가 반복되어 시차를 구분하기 어렵습니다. 간격과 길이를 바꾸세요.")
    jitter = float(np.percentile(errors,90))
    if jitter>tolerance*.8 or abs(shift)>MAX_DELAY/1000:
        raise ValueError("시차의 편차가 크거나 ±2초 범위를 벗어납니다.")
    diffs = [b[j][0]-a[i][0] for i,j in best]
    if abs(median(diffs[-3:])-median(diffs[:3]))>tolerance:
        raise ValueError("측정 중 지연이 변했습니다. 영상 연결을 안정화한 뒤 재측정하세요.")
    return dict(delay_ms=round(1000*shift,1),matched=count,edges=[len(a),len(b)],
                residual_p90_ms=round(1000*jitter,1),period_ms=[round(1000*t,1) for t in (ta,tb)])


class Meter:
    """Fixed lifetime. Neither the ZED grab nor the RTSP reader waits on JPEG decoding."""
    def __init__(self,token,boxes):
        self.token,self.boxes = token,boxes
        self.start = time.monotonic()
        self.end = self.start+DURATION
        self.stop = threading.Event()
        self.inbox = queue.Queue(maxsize=16)
        self.dropped = 0
        self.progress = dict(state="running",token=token,counts=[0,0],values=[0,0],seconds=0)
        self.worker = threading.Thread(target=self.run,daemon=True)
        self.worker.start()

    def submit(self,index,stamp,data):
        if self.stop.is_set() or stamp<self.start or stamp>self.end:
            return
        item = data if index else luminance(data,self.boxes[0])
        try:
            self.inbox.put_nowait((index,stamp,item))
        except queue.Full:
            self.dropped += 1

    def run(self):
        signals = [[],[]]
        latest = [0,0]
        try:
            while not self.stop.is_set():
                now = time.monotonic()
                if now>=self.end and self.inbox.empty():
                    break
                try:
                    index,stamp,value = self.inbox.get(timeout=.1)
                except queue.Empty:
                    continue
                if index:
                    value = from_jpeg(value,self.boxes[1])
                signals[index].append((stamp,value))
                latest[index] = value
                self.progress = dict(token=self.token,state="running",counts=list(map(len,signals)),
                                     seconds=round(now-self.start,1),values=latest.copy())
            if self.stop.is_set():
                return
            result = estimate(*signals)
            self.progress = dict(self.progress,**result,state="done",drops=self.dropped)
        except ValueError as exc:
            self.progress = dict(self.progress,state="error",message=str(exc))
        except Exception:
            self.progress = dict(self.progress,state="error",message="영상 형식과 연결을 확인하세요.")
        finally:
            self.stop.set()
            while not self.inbox.empty():
                self.inbox.get_nowait()


def summarize(results):
    recent = results[-3:]
    values = [r["delay_ms"] for r in recent]
    spread = max(values)-min(values)
    limit = max(10.,max(max(r["period_ms"]) for r in recent))
    return round(median(values),1),round(spread,1),spread<=limit


def save_csv(path,results):
    import csv
    with open(path,"w",encoding="utf-8-sig",newline="") as f:
        out = csv.writer(f)
        out.writerow(["trial","delay_ms","front_edges","rear_edges","matched",
                      "p90_ms","front_frame_ms","rear_frame_ms","processing_drops"])
        for i,r in enumerate(results,1):
            out.writerow([i,r["delay_ms"],*r["edges"],r["matched"],
                          r["residual_p90_ms"],*r["period_ms"],r["drops"]])


def simulation(front_fps,rear_fps,delay_ms,periodic=False):
    if not (10<=front_fps<=120 and 10<=rear_fps<=120 and abs(delay_ms)<=2000):
        raise ValueError("각 FPS는 10~120, 지연은 ±2000ms 범위로 입력하세요.")
    pulses = ([(i,i+.45) for i in range(2,10)] if periodic else
              [(2.,2.5),(3.18,4.14),(5.,5.41),(6.69,7.4),(8.83,9.45)])
    def trace(fps,lag):
        rows = []
        for i in range(int(fps*DURATION)):
            t = (i+.5)/fps
            high = any(start<=t-lag<end for start,end in pulses)
            rows.append((t,35+160*int(high)+3*math.sin(t*5)))
        return rows
    return trace(front_fps,0),trace(rear_fps,delay_ms/1000)
