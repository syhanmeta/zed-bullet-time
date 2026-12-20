"""Passive alignment of Canon video with its D1 pan encoder on the host clock."""
import io
import queue
import threading
import time

import numpy as np
from PIL import Image

DURATION = 12
WIDTH, HEIGHT = 192, 108
WINDOW = np.outer(np.hanning(HEIGHT),np.hanning(WIDTH))


def spectrum(jpeg):
    with Image.open(io.BytesIO(jpeg)) as image:
        image.draft("L",(320,180))
        pixels = np.asarray(image.convert("L").resize((320,180),Image.BILINEAR),float)
    patch = pixels[36:144,64:256]
    if patch.std()<6:
        return None
    return np.fft.rfft2((patch-patch.mean())*WINDOW)


def displacement(a,b):
    """Subpixel peak from a Hann-windowed phase correlation."""
    if a is None or b is None:
        return None
    cross = b*a.conj()
    corr = np.fft.irfft2(cross/np.maximum(abs(cross),1e-9))
    y,x = np.unravel_index(corr.argmax(),corr.shape)
    peak = corr[y,x]
    if peak<.10 or peak<10*corr.std():
        return None

    def axis(line,i):
        n = len(line)
        low,high = line[i-1],line[(i+1)%n]
        offset = .5*(high-low)/max(2*peak-low-high,1e-12)
        return float((i if i<n/2 else i-n)+offset)

    dx,dy = axis(corr[y,:],x),axis(corr[:,x],y)
    if abs(dx)>40 or abs(dy)>12:
        return None
    return dx,dy


def _scores(start,end,dx,t,pan,offsets):
    # Evaluate encoder displacement over each exact video interval, not nearest frame numbers.
    a = np.interp(start[None,:]+offsets[:,None],t,pan)
    b = np.interp(end[None,:]+offsets[:,None],t,pan)
    encoder = b-a
    motion = encoder-encoder.mean(axis=1,keepdims=True)
    visual = dx-dx.mean()
    corr = (motion@visual)/np.maximum(1e-9,np.linalg.norm(motion,axis=1)*np.linalg.norm(visual))
    return corr,encoder


def estimate(intervals,samples,video_delay_ms):
    """Return D1 receipt delay relative to the already aligned front video."""
    if len(intervals)<36 or len(samples)<40:
        raise ValueError("유효한 영상 또는 FreeD 표본이 부족합니다.")
    t = np.array([r[0] for r in samples],float)
    pan = np.array([r[1]["pan"] for r in samples],float)
    tilt = np.array([r[1]["tilt"] for r in samples],float)
    if len({(r["camera_id"],r["zoom"],r["focus"]) for _,r in samples})!=1:
        raise ValueError("측정 중 ID·줌·초점이 바뀌었습니다. 고정한 뒤 다시 측정하세요.")
    if (not np.isfinite([t,pan,tilt]).all() or np.diff(t).min()<=0 or np.diff(t).max()>.15
            or abs(np.diff(pan)).max()>30):
        raise ValueError("FreeD 수신 단절 또는 각도 점프를 확인하세요.")
    if np.ptp(tilt)>1:
        raise ValueError("틸트를 고정하고 팬만 움직이세요.")
    start,end,dx,dy = np.asarray(intervals,dtype=float).T
    if (not np.isfinite([start,end,dx,dy]).all() or not np.isfinite(video_delay_ms)
            or abs(video_delay_ms)>2000 or np.any(end<=start) or np.any(np.diff(start)<=0)):
        raise ValueError("영상 시각 또는 지연값을 확인하세요.")
    base = video_delay_ms/1000
    # All trial offsets must have the same set of valid samples.
    valid = (start-1-base>=t[0]) & (end+1-base<=t[-1]) & (end-start<=.2)
    start,end,dx,dy = start[valid],end[valid],dx[valid],dy[valid]
    common = t[-1]-t[0]-2
    if (len(dx)<36 or end[-1]-start[0]<max(5,.75*common)
            or np.max(np.diff(start))>.65 or np.sum(end-start)<.65*common):
        raise ValueError("공통 구간이 짧습니다. 무늬가 있는 정지 배경으로 재측정하세요.")
    if np.std(dx)<.65 or np.ptp(pan)<4 or min(sum(dx>.5),sum(dx<-.5))<6:
        raise ValueError("좌우 움직임이 부족합니다. 양방향으로 속도와 간격을 바꾸세요.")
    if np.std(dy)>.45*np.std(dx)+.2:
        raise ValueError("수직 움직임이 너무 큽니다.")
    # Positive pan (camera right) moves the background left.
    dx = -dx
    grid = np.arange(-1000,1001,5)
    offsets = grid/1000-base
    corr,encoder = _scores(start,end,dx,t,pan,offsets)
    best = int(np.argmax(corr))
    if -corr.min()>.85 and -corr.min()>corr[best]+.05:
        raise ValueError("팬 부호가 반대입니다. FreeD 방향과 영상 좌우 반전을 확인하세요.")
    if corr[best]<.8:
        raise ValueError("영상과 팬의 일치도가 낮습니다. 움직이는 물체와 흔들림을 피하세요.")
    if best in (0,len(grid)-1):
        raise ValueError("추정값이 ±1000 ms 경계에 있습니다. 후면 영상 지연부터 확인하세요.")
    alternative = corr[abs(grid-grid[best])>=200].max()
    if corr[best]-alternative<.06:
        raise ValueError("시차 후보가 모호합니다. 방향 전환 간격을 다르게 하세요.")
    sections = []
    for idx in np.array_split(np.arange(len(dx)),2):
        if np.std(dx[idx])<.4:
            raise ValueError("측정 전반과 후반 모두 팬을 움직이세요.")
        scores,_ = _scores(start[idx],end[idx],dx[idx],t,pan,offsets)
        sections.append(int(grid[scores.argmax()]))
    if abs(sections[0]-sections[1])>80:
        raise ValueError("전반·후반 측정 편차가 80 ms를 넘습니다. 재측정하세요.")
    expected = encoder[best]
    scale = float(np.dot(dx,expected)/max(1e-9,np.dot(expected,expected)))
    if not .5<scale<300:
        raise ValueError("회전량 대비 영상 이동이 비정상입니다.")
    predicted = expected*scale
    error = np.abs(dx-predicted)
    if np.percentile(error,90)>max(1.5,np.std(dx)*.65):
        raise ValueError("예상 이동과 관측 이동의 오차가 큽니다.")
    return dict(freed_delay_ms=int(grid[best]),relative_ms=round(float(grid[best]-video_delay_ms),2),
                correlation=round(float(corr[best]),4),sections_ms=sections,
                error_p90_px=round(float(np.percentile(error,90)),3),pairs=len(dx),
                graph=[[round(float(s-start[0]),3),round(float(a),2),round(float(b),2)]
                       for s,a,b in zip(start,dx,predicted)])


class MotionMeter:
    """Offline from control: consumes a bounded copy of JPEG references and D1 samples."""
    def __init__(self,token,receiver,delay_ms):
        self.token,self.receiver,self.delay_ms = token,receiver,delay_ms
        self.start = time.monotonic()
        self.last = self.start-.1
        self.stop = threading.Event()
        self.inbox = queue.Queue(maxsize=6)
        self.progress = dict(token=token,state="running",seconds=0,pairs=0)
        self.worker = threading.Thread(target=self.run,daemon=True)
        self.worker.start()

    def submit(self,stamp,jpeg):
        if (self.stop.is_set() or stamp<self.start or stamp-self.start>DURATION or
                stamp-self.last<.06):
            return
        try:
            self.inbox.put_nowait((stamp,jpeg))
            self.last = stamp
        except queue.Full:
            pass

    def run(self):
        previous = None
        intervals = []
        try:
            while not self.stop.is_set():
                elapsed = time.monotonic()-self.start
                if elapsed>DURATION and self.inbox.empty():
                    break
                try:
                    stamp,jpg = self.inbox.get(timeout=.1)
                except queue.Empty:
                    continue
                current = spectrum(jpg)
                if previous and stamp-previous[0]<=.2:
                    delta = displacement(previous[1],current)
                    if delta is not None:
                        intervals.append((previous[0],stamp,*delta))
                previous = stamp,current
                self.progress = dict(token=self.token,state="running",seconds=round(elapsed,1),pairs=len(intervals))
            if self.stop.is_set():
                return
            samples = [(t,r) for t,r in self.receiver.recent(DURATION+1)
                       if self.start<=t<=self.start+DURATION]
            result = estimate(intervals,samples,self.delay_ms)
            self.progress = dict(result,token=self.token,state="done")
        except ValueError as exc:
            self.progress = dict(token=self.token,state="error",message=str(exc))
        except Exception:
            self.progress = dict(token=self.token,state="error",message="영상과 FreeD 형식을 확인하세요.")
        finally:
            self.stop.set()
