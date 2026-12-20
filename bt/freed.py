"""FreeD D1 telemetry for one explicitly configured camera."""
import bisect
from collections import deque
import socket
import threading
import time


def decode(packet):
    if len(packet)!=29 or packet[0]!=0xd1 or sum(packet)%256!=0x40:
        raise ValueError("invalid FreeD D1 packet")
    def signed(i):
        return int.from_bytes(packet[i:i+3],"big",signed=True)
    return dict(camera_id=packet[1],pan=signed(2)/32768,tilt=signed(5)/32768,
                roll=signed(8)/32768,xyz_raw=[signed(i) for i in (11,14,17)],
                zoom=int.from_bytes(packet[20:23],"big"),focus=int.from_bytes(packet[23:26],"big"))


def sample_at(samples,times,target):
    """Match host timestamps. Never blend across lens or sender transitions."""
    if not times:
        return None
    i = bisect.bisect_left(times,target)
    j = min(max(i-1,0),min(i,len(times)-1),key=lambda k:abs(times[k]-target))
    dt = times[j]-target
    if abs(dt)>.050001:
        return None
    near = dict(samples[j][1],dt_ms=round(dt*1000,3),method="nearest")
    if abs(dt)<1e-6 or not 0<i<len(times):
        return near
    gap = times[i]-times[i-1]
    a,b = samples[i-1][1],samples[i][1]
    if any(a.get(k)!=b.get(k) for k in ("camera_id","zoom","focus")):
        return None
    if gap>.100001:
        return near if abs(dt)<.01 else None
    fraction = (target-times[i-1])/gap
    for k,limit in (("pan",300),("tilt",180),("roll",90)):
        delta = (b[k]-a[k]+180)%360-180
        if abs(delta)>limit*gap+.1:
            return None
        near[k] = a[k]+fraction*delta
    return dict(near,method="interpolated",gap_ms=round(gap*1000,3),dt_ms=0.)


class Receiver:
    def __init__(self,source,port,bind=""):
        self.source = source
        self.samples = deque(maxlen=18000)
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            self.sock.bind((bind,port))
            self.sock.settimeout(.2)
        except OSError:
            self.sock.close()
            raise
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.receive,daemon=True)
        self.thread.start()

    def receive(self):
        while not self.stop.is_set():
            try:
                data,peer = self.sock.recvfrom(256)
                stamp = time.monotonic()
                if peer[0]!=self.source:
                    continue
                packet = decode(data)
            except (socket.timeout,ValueError):
                continue
            except OSError:
                return
            with self.lock:
                if not self.samples or self.samples[0][1]["camera_id"]==packet["camera_id"]:
                    self.samples.append((stamp,packet))

    def latest(self):
        with self.lock:
            if self.samples and time.monotonic()-self.samples[-1][0]<.5:
                return self.samples[-1][1]

    def recent(self, seconds):
        cutoff = time.monotonic()-seconds
        rows = []
        with self.lock:
            for sample in reversed(self.samples):
                if sample[0]<cutoff:
                    break
                rows.append(sample)
        rows.reverse()
        return rows

    def snapshot(self):
        with self.lock:
            return list(self.samples)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=.5)
        self.sock.close()


def stable_pose(samples,since,now):
    """Median of a recent stationary interval after explicit capture arming."""
    from statistics import median
    recent = [(t,v) for t,v in samples if max(since,now-.9)<=t<=now]
    if len(recent)<6 or now-recent[-1][0]>.2:
        return None
    # Use only the last ~0.6s. A packet gap or a moving head resets stability.
    i = len(recent)-1
    while i and recent[-1][0]-recent[i][0]<.6:
        i -= 1
    recent = recent[i:]
    if len(recent)<6 or recent[-1][0]-recent[0][0]<.6:
        return None
    if any(not 0<b[0]-a[0]<=.2 for a,b in zip(recent,recent[1:])):
        return None
    reference = recent[-1][1]
    result = {k:reference[k] for k in ("camera_id","zoom","focus")}
    if any(row[k]!=v for _,row in recent for k,v in result.items()):
        return None
    for key in ("pan","tilt","roll"):
        values = [row[key] for _,row in recent]
        if max(values)-min(values)>.08:
            return None
        result[key] = median(values)
    if not (-168<=result["pan"]<=168 and -29<=result["tilt"]<=89 and abs(result["roll"])<=1):
        return None
    return result
