"""Short, timestamped mono PCM queue shared by independent concert listeners."""
from collections import deque
import io
import re
import struct
import subprocess
import threading
import time
import wave

RATE = 24000
BLOCK = 1920
PERIOD = BLOCK / RATE
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def devices():
    out = subprocess.run(["ffmpeg","-hide_banner","-list_devices","true","-f","dshow","-i","dummy"],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                         timeout=5,creationflags=HIDDEN)
    return list(dict.fromkeys(re.findall(r'"([^"\r\n]+)" \(audio\)',out.stderr.decode("utf8","replace"))))


class LiveSound:
    def __init__(self,origin,device=None,offset_ms=0):
        self.origin = origin
        self.offset = offset_ms/1000
        self.blocks = deque(maxlen=8)
        self.cv = threading.Condition()
        self.stop = threading.Event()
        self.seq = 0
        self.proc = None
        self.failed = False
        if device is not None:
            self.proc = subprocess.Popen(["ffmpeg","-nostdin","-loglevel","error","-f","dshow",
                "-audio_buffer_size","50","-i","audio="+device,"-ac","1","-ar",str(RATE),
                "-f","s16le","pipe:1"],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,creationflags=HIDDEN)
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def run(self):
        try:
            if self.proc:
                stamp = None
                while not self.stop.is_set():
                    data = self.proc.stdout.read(2*BLOCK)
                    if len(data)!=2*BLOCK:
                        break
                    observed = time.monotonic()-self.origin-PERIOD
                    if stamp is None or abs(observed-stamp)>.16:
                        stamp = observed
                    self.publish(stamp,data)
                    stamp += PERIOD
            else:
                from .concert_sound import theme
                with wave.open(io.BytesIO(theme()),"rb") as f:
                    samples = f.readframes(f.getnframes())
                index = int((time.monotonic()-self.origin)/PERIOD)
                while not self.stop.is_set():
                    # Advance exactly once per block despite timer jitter. Bound catch-up
                    # to the same four blocks that listeners can replay.
                    index = max(index,int((time.monotonic()-self.origin)/PERIOD)-4)
                    start = index*BLOCK*2%len(samples)
                    if self.stop.wait(max(0,self.origin+(index+1)*PERIOD-time.monotonic())):
                        break
                    self.publish(index*PERIOD,samples[start:start+2*BLOCK])
                    index += 1
        finally:
            with self.cv:
                self.failed = not self.stop.is_set()
                self.cv.notify_all()

    def publish(self,stamp,data):
        with self.cv:
            if self.stop.is_set():
                return
            self.seq += 1
            self.blocks.append((self.seq,struct.pack("<Id",self.seq,stamp+self.offset)+data))
            self.cv.notify_all()

    def after(self,last):
        with self.cv:
            self.cv.wait_for(lambda:self.stop.is_set() or self.failed or self.seq>last,.5)
            if self.failed:
                raise OSError("audio input lost")
            if not self.blocks or self.seq<=last:
                return b""
            if not last or last<self.seq-4:
                return self.blocks[-1][1]
            return next(data for seq,data in self.blocks if seq>last)

    def close(self):
        self.stop.set()
        if self.proc:
            self.proc.kill()
            self.proc.wait(timeout=3)
        self.thread.join(timeout=3)
        if self.proc:
            self.proc.stdout.close()
        with self.cv:
            self.blocks.clear()
            self.cv.notify_all()
