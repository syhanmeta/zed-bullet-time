"""Opt-in, single-client loopback preview. No disk writes or waits on the grab thread."""
from collections import deque
import io
import json
import select
import socket
import struct
import threading
import time

from PIL import Image

from .canon import match_frames
from .frame_sync import limit,lookahead
from .freed import sample_at
from .ue_receipts import Receipts


def preview(image):
    image.thumbnail((640,360))
    # Avoid stretching a 4:3 source onto a 16:9 render target.
    w,h = image.size
    if 9*w!=16*h:
        scale = min(640/w,360/h)
        size = max(1,round(w*scale)),max(1,round(h*scale))
        canvas = Image.new("RGB",(640,360))
        canvas.paste(image.resize(size),((640-size[0])//2,(360-size[1])//2))
        image = canvas
    elif image.mode!="RGB":
        image = image.convert("RGB")
    buf = io.BytesIO()
    image.save(buf,"JPEG",quality=85)
    return buf.getvalue()


def packet(sequence,stamp,front,hybrid,projection=None,metadata=None):
    rear = b""
    info = dict(sequence=sequence,monotonic=stamp,skew_ms=None,freed=None,ack_version=1)
    if projection:
        info["lens_state"] = "no_rear"
    if hybrid:
        frames = hybrid.snapshot()
        cfg = hybrid.cfg
        window = limit(frames,cfg)
        j,error = next(match_frames([stamp],frames,cfg["delay"],window))
        info.update(skew_ms=error,window_ms=window)
        if j is not None:
            when,jpg = frames[j]
            info["rear_stamp"] = when
            if hybrid.freed:
                samples = hybrid.freed.snapshot()
                t = when+(cfg.get("freed_delay",0)-cfg["delay"])/1000
                info["freed"] = sample_at(samples,[s[0] for s in samples],t)
            with Image.open(io.BytesIO(jpg)) as image:
                if projection:
                    image,info["camera"],info["lens_state"] = projection.apply(image,info["freed"],cfg)
                rear = preview(image)
    if metadata is not None:
        metadata.update(info)
    return encode(info,front,rear)


def encode(info,front,rear):
    data = json.dumps(info,allow_nan=False).encode()
    return struct.pack("!4sIII",b"ORB1",len(data),len(front),len(rear))+data+front+rear


class Bridge:
    def __init__(self,hybrid=None,port=19858,projection=None):
        self.projection = projection
        self.lens_state = None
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
        self.receipts = Receipts(self.delay)
        self.pending = deque(maxlen=2)
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def submit(self,tick,sequence):
        if self.connected:
            self.pending.append((sequence,tick.sync_time,tick.rgb[0]))

    def prepare(self,frame):
        return preview(Image.fromarray(frame))

    def build_packet(self,sequence,stamp,front):
        meta = {}
        data = packet(sequence,stamp,front,self.hybrid,self.projection,meta)
        self.lens_state = meta.get("lens_state")
        return data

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
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                waiting = deque(maxlen=256)
                self.receipts = Receipts(self.delay)
                self.connected = True
                try:
                    while not self.stop.is_set():
                        if select.select([client],[],[],0)[0]:
                            data = client.recv(4096)
                            if not data:
                                break
                            self.receipts.accept(data,time.monotonic())
                        if self.pending:
                            seq,stamp,rgb = self.pending.popleft()
                            waiting.append((seq,stamp,self.prepare(rgb)))
                        now = time.monotonic()
                        ready = None
                        while waiting and waiting[0][1]+self.delay<=now:
                            ready = waiting.popleft()
                        if ready and now-ready[1]<self.delay+.5:
                            data = self.build_packet(*ready)
                            self.receipts.record(ready[0],ready[1],time.monotonic())
                            client.sendall(data)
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
