"""Opt-in, single-client loopback preview. No disk writes or waits on the grab thread."""
from collections import deque
import io
import json
import socket
import struct
import threading
import time

from PIL import Image

from .canon import match_frames
from .frame_sync import limit,lookahead
from .freed import sample_at


def preview(image):
    image.thumbnail((640,360))
    buf = io.BytesIO()
    image.save(buf,"JPEG",quality=85)
    return buf.getvalue()


def packet(sequence,stamp,front,hybrid):
    rear = b""
    info = dict(sequence=sequence,monotonic=stamp,skew_ms=None,freed=None)
    if hybrid:
        frames = hybrid.snapshot()
        cfg = hybrid.cfg
        window = limit(frames,cfg)
        j,error = next(match_frames([stamp],frames,cfg["delay"],window))
        info.update(skew_ms=error,window_ms=window)
        if j is not None:
            when,jpg = frames[j]
            with Image.open(io.BytesIO(jpg)) as image:
                rear = preview(image)
            info["rear_stamp"] = when
            if hybrid.freed:
                samples = hybrid.freed.snapshot()
                t = when+(cfg.get("freed_delay",0)-cfg["delay"])/1000
                info["freed"] = sample_at(samples,[s[0] for s in samples],t)
    data = json.dumps(info,allow_nan=False).encode()
    return struct.pack("!4sIII",b"ORB1",len(data),len(front),len(rear))+data+front+rear


class Bridge:
    def __init__(self,hybrid=None,port=19858):
        self.hybrid = hybrid
        self.delay = lookahead(hybrid.cfg) if hybrid else 0
        self.server = socket.socket()
        try:
            self.server.bind(("127.0.0.1",port))
            self.server.listen(1)
            self.server.settimeout(.2)
        except OSError:
            self.server.close()
            raise
        self.stop = threading.Event()
        self.connected = False
        self.pending = deque(maxlen=2)
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def submit(self,tick,sequence):
        if self.connected:
            self.pending.append((sequence,tick.sync_time,tick.rgb[0]))

    def run(self):
        while not self.stop.is_set():
            try:
                client,_ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with client:
                client.settimeout(.4)
                waiting = deque(maxlen=256)
                self.connected = True
                try:
                    while not self.stop.is_set():
                        if self.pending:
                            seq,stamp,rgb = self.pending.popleft()
                            waiting.append((seq,stamp,preview(Image.fromarray(rgb))))
                        now = time.monotonic()
                        ready = None
                        while waiting and waiting[0][1]+self.delay<=now:
                            ready = waiting.popleft()
                        if ready and now-ready[1]<self.delay+.5:
                            client.sendall(packet(*ready,self.hybrid))
                        elif not self.pending:
                            self.stop.wait(.003)
                except (OSError,ValueError):
                    pass
                finally:
                    self.connected = False
                    self.pending.clear()

    def close(self):
        self.stop.set()
        self.server.close()
        self.thread.join(timeout=1)
