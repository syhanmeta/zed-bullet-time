"""UE editor viewport listener. Windows PCM output, no external Python packages."""
import array
import ctypes as c
import json
import math
import struct
import threading
import time
from collections import deque


def gains(eye,right,source):
    delta = [s-e for s,e in zip(source,eye)]
    length = math.sqrt(sum(v*v for v in delta))
    pan = max(-1,min(1,sum(v*r for v,r in zip(delta,right))/max(length,1)))
    volume = min(1,300/max(1,length))
    return (volume*math.sqrt((1-pan)/2),volume*math.sqrt((1+pan)/2))


def stereo(data,previous,current):
    mono = array.array("h",data)
    out = array.array("h")
    left,right = previous
    dl,dr = [(b-a)/len(mono) for a,b in zip(previous,current)]
    for sample in mono:
        left += dl
        right += dr
        out.append(round(sample*left))
        out.append(round(sample*right))
    return out.tobytes()


class Format(c.Structure):
    _pack_ = 2
    _fields_ = [("tag",c.c_uint16),("channels",c.c_uint16),("rate",c.c_uint32),
                ("bps",c.c_uint32),("align",c.c_uint16),("bits",c.c_uint16),("extra",c.c_uint16)]


class Header(c.Structure):
    _fields_ = [("data",c.c_void_p),("size",c.c_uint32),("recorded",c.c_uint32),
                ("user",c.c_size_t),("flags",c.c_uint32),("loops",c.c_uint32),
                ("next",c.c_void_p),("reserved",c.c_size_t)]


class Output:
    def __init__(self):
        self.api = c.WinDLL("winmm")
        self.handle = c.c_void_p()
        self.pending = deque()
        fmt = Format(1,2,24000,96000,4,16,0)
        if self.api.waveOutOpen(c.byref(self.handle),-1,c.byref(fmt),0,0,0):
            raise OSError("Windows stereo device unavailable")

    def release(self):
        while self.pending and self.pending[0][0].flags&1:
            h,buf = self.pending[0]
            if self.api.waveOutUnprepareHeader(self.handle,c.byref(h),c.sizeof(h)):
                break
            self.pending.popleft()

    def write(self,data):
        self.release()
        if len(self.pending)>=6:
            raise OSError("Audio device stalled")
        buf = c.create_string_buffer(data)
        h = Header(c.addressof(buf),len(data))
        args = self.handle,c.byref(h),c.sizeof(h)
        if self.api.waveOutPrepareHeader(*args):
            raise OSError("Audio format error")
        if self.api.waveOutWrite(*args):
            self.api.waveOutUnprepareHeader(*args)
            raise OSError("Audio device write failed")
        self.pending.append((h,buf))

    def close(self):
        self.api.waveOutReset(self.handle)
        self.release()
        self.api.waveOutClose(self.handle)


class Listener:
    delay = .42

    def __init__(self,client,url):
        self.url,self.client = url,client
        self.stop = threading.Event()
        self.origin = None
        self.level = (0.,0.)
        self.error = ""
        self.blocks = 0
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def read(self,path):
        with self.client.open(self.url+path,timeout=1.5) as response:
            return response.read(4097)

    def run(self):
        device = None
        try:
            before = time.monotonic()
            elapsed = json.loads(self.read("clock"))["elapsed"]
            self.origin = (before+time.monotonic())/2-elapsed
            device = Output()
            seq = 0
            previous = (0.,0.)
            while not self.stop.is_set():
                raw = self.read("sound/"+str(seq))
                if not raw:
                    continue
                if len(raw)!=3852:
                    raise ValueError("Invalid PCM packet")
                seq,stamp = struct.unpack_from("<Id",raw)
                wait = self.origin+stamp+self.delay-time.monotonic()
                if not math.isfinite(wait) or wait>1:
                    raise ValueError("Invalid sound clock")
                if wait<-.08:
                    continue
                if self.stop.wait(max(0,wait-.025)):
                    break
                level = self.level
                device.write(stereo(raw[12:],previous,level))
                previous = level
                self.blocks += 1
        except Exception as exc:
            self.error = type(exc).__name__+" (check Orbit audio input and Windows output)"
        finally:
            if device:
                device.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
