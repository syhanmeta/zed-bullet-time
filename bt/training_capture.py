"""Opt-in CAM 01 sampling. No inference, capture command or network access."""
import base64
from collections import deque
import io
import json
from pathlib import Path
import queue
import shutil
import threading
import time
import uuid

import numpy as np
from PIL import Image


class StorageLimit(OSError):
    pass


class TrainingCapture:
    """One writer. Keep JPEG references only until a delayed event is known."""
    def __init__(self,root,limit=1024**3,reserve=2*1024**3):
        self.folder = Path(root)/(time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
        self.limit,self.reserve = limit,reserve
        self.start = time.monotonic()
        self.queue = queue.Queue(64)
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.saved = self.skipped = self.dropped = self.used = 0
        self.error = self.reason = ""
        self.thread = threading.Thread(target=self.run,name="training-writer",daemon=False)
        self.thread.start()

    def enqueue(self,item):
        with self.lock:
            if self.stopping.is_set():
                return False
            # Reserve queue space for operator feedback during disk stalls.
            if self.queue.full() or (item[0]=="frame" and self.queue.qsize()>=48):
                self.dropped += 1
                return False
            self.queue.put_nowait(item)
            return True

    def frame(self,packet):
        if packet["clock"]<self.start:
            return False
        return self.enqueue(("frame",packet["seq"],packet["clock"],packet["views"][0]["image"]))

    def note(self,action,event,sport):
        if event["time"]<self.start:
            return False
        return self.enqueue(("note",dict(action=action,sport=sport,event=dict(event))))

    def close(self):
        with self.lock:
            self.stopping.set()

    def write(self,stream,row,data=None):
        line = (json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n").encode()
        size = len(line)+(len(data) if data else 0)
        # Reserve a final record so completed samples remain exportable.
        margin = 0 if row["type"]=="end" else 512
        if self.used+size+margin>self.limit:
            raise StorageLimit("세션 용량 한도 도달")
        if shutil.disk_usage(self.folder).free<self.reserve+size+margin:
            raise StorageLimit("디스크 여유 공간 부족")
        if data:
            path = self.folder/row["file"]
            temp = path.with_suffix(".part")
            with temp.open("xb") as f:
                f.write(data)
            temp.replace(path)
            self.saved += 1
        stream.write(line)
        stream.flush()
        self.used += size

    def run(self):
        try:
            self.folder.mkdir(parents=True,exist_ok=False)
            with (self.folder/"samples.jsonl").open("xb") as stream:
                self.write(stream,dict(type="session",version=1,camera="CAM 01",
                                       start=self.start,window_seconds=1))
                try:
                    self.consume(stream)
                except StorageLimit as exc:
                    self.reason = str(exc)
                    self.close()
                    self.dropped += 1+self.queue.qsize()
                self.write(stream,dict(type="end",saved=self.saved,skipped=self.skipped,
                                       dropped=self.dropped,reason=self.reason))
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            self.close()

    def consume(self,stream):
        recent = deque(maxlen=90)
        previous = None
        last_seq = last_sample = until = -1
        while not self.stopping.is_set() or not self.queue.empty():
            try:
                item = self.queue.get(timeout=.1)
            except queue.Empty:
                continue
            if item[0]=="note":
                note = item[1]
                self.write(stream,dict(type="note",**note))
                if note["action"] in ("candidate","manual"):
                    t = note["event"]["time"]
                    until = max(until,t+1)
                    for frame in recent:
                        if abs(frame["clock"]-t)<=1:
                            self.persist(stream,frame,"event")
                continue
            _,seq,clock,image = item
            if seq<=last_seq:
                continue
            last_seq = seq
            frame = dict(seq=seq,clock=clock,image=image)
            recent.append(frame)
            while clock-recent[0]["clock"]>3:
                recent.popleft()
            if clock<=until:
                self.persist(stream,frame,"event")
            elif clock-last_sample>=1:
                last_sample = clock
                raw = base64.b64decode(image,validate=True)
                with Image.open(io.BytesIO(raw)) as im:
                    thumb = np.asarray(im.convert("L").resize((32,18)),dtype=np.int16)
                if previous is not None and np.abs(thumb-previous).mean()<4:
                    self.skipped += 1
                    continue
                previous = thumb
                self.persist(stream,frame,"sample",raw)

    def persist(self,stream,frame,reason,raw=None):
        if frame.get("saved"):
            return
        raw = raw or base64.b64decode(frame["image"],validate=True)
        if not (raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")):
            raise ValueError("invalid CAM 01 JPEG")
        self.write(stream,dict(type="frame",seq=frame["seq"],clock=frame["clock"],
                               file="%010d.jpg"%frame["seq"],reason=reason),raw)
        frame["saved"] = True
