"""Latest-only RGB-D broadcast. Camera acquisition is independent of HTTP clients."""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time

import numpy as np

from .bundle import Take,decode_depth
from .concert import Room,cloud,layout,members


class LiveStage:
    def __init__(self,cameras,pivot,source,detail=False,people=False,bones=None):
        self.pivot = np.asarray(pivot,float)
        self.cameras = cameras
        self.bones = bones
        self.stage = dict(people=people,live=True,detail=detail,source=source,demo=False,tracks={},duration=1,count=0,
                          **layout(cameras,self.pivot))
        self.cv = threading.Condition()
        self.sound = None
        self.sequence = 0
        self.latest = b""
        self.closed = False
        self.started = time.monotonic()
        self.last_stat = self.started
        self.last_sequence = 0

    def publish(self,images,depths,bodies,stamp):
        width = max(80,int(280/math.sqrt(len(self.cameras))))
        heights = {}
        tracks = members(bodies,self.pivot,heights)
        data = b"".join(cloud(c,self.pivot,width,d,rgb,self.stage["detail"],tracks.values())
                        for c,d,rgb in zip(self.cameras,depths,images))
        if self.stage["people"]:
            from .performer import isolate
            data = isolate(data,bodies,self.pivot,self.bones)
        now = time.monotonic()
        delay = round(1000*(now-stamp),2)
        with self.cv:
            if self.closed:
                return
            self.sequence += 1
            meta = dict(seq=self.sequence,t=stamp-self.started,tracks=tracks,heights=heights,points=len(data)//10,ms=delay)
            head = json.dumps(meta,allow_nan=False,separators=(",",":")).encode()
            self.latest = struct.pack("!I",len(head))+head+data
            self.cv.notify_all()
        if now-self.last_stat>=1:
            rate = (self.sequence-self.last_sequence)/(now-self.last_stat)
            self.last_stat,self.last_sequence = now,self.sequence
            event("stats",fps=round(rate,1),points=len(data)//10,people=len(tracks),ms=delay,
                  sound=("lost" if self.sound.failed else "on" if self.sound.seq else "waiting") if self.sound else "off")

    def after(self,sequence,timeout=.7):
        with self.cv:
            self.cv.wait_for(lambda:self.sequence>sequence or self.closed,timeout)
            return self.latest if not self.closed and self.sequence>sequence else b""

    def close(self):
        with self.cv:
            self.closed = True
            self.latest = b""
            self.cv.notify_all()
        if self.sound:
            self.sound.close()


def event(kind,**fields):
    print("@concert "+json.dumps(dict(kind=kind,**fields)),flush=True)


class Broadcast:
    def __init__(self,args):
        if abs(args.audio_offset)>150:
            raise ValueError("audio offset must be between -150 and 150 ms")
        self.args = args
        self.stop = threading.Event()
        self.room = None

    def listen(self):
        if not sys.stdin:
            return
        for line in sys.stdin:
            if line.strip()=="q":
                break
        self.stop.set()

    def start(self,cameras,pivot,source,bones=None):
        self.live = LiveStage(cameras,pivot,source,self.args.detail,self.args.people,bones)
        if self.args.test_audio or self.args.audio_device:
            from .live_sound import LiveSound,RATE
            self.live.sound = LiveSound(self.live.started,self.args.audio_device,self.args.audio_offset)
            self.live.stage["pcmRate"] = RATE
        self.room = Room(None,self.args.title,self.args.host,live=self.live)
        event("ready",url=self.room.url,source=source,surround=self.live.stage["surround"],audio=bool(self.live.sound))

    def rehearsal(self):
        take = Take.load(self.args.take)
        if not take.frame_count or not math.isfinite(take.fps) or take.fps<=0:
            raise ValueError("invalid take timing")
        if self.args.people and not take.body_info:
            raise ValueError("인물 분리에는 신체 추적을 포함한 테이크가 필요합니다.")
        self.start(take.cameras,take.pivot,"rehearsal",(take.body_info or {}).get("bones"))
        period = 1/min(take.fps,15.)
        deadline = self.live.started
        while not self.stop.wait(max(0,deadline-time.monotonic())):
            stamp = time.monotonic()
            i = int((stamp-self.live.started)*take.fps)%take.frame_count
            images = [take.read_rgb(c.id,i) for c in take.cameras]
            depths = [take.read_depth_m(c.id,i) for c in take.cameras]
            self.live.publish(images,depths,take.read_bodies(i),stamp)
            deadline += max(1,int((time.monotonic()-deadline)/period)+1)*period

    def camera(self,sl,units,runtime,executor):
        from .capture_zed import grab_tick,estimate_pivot,CaptureError
        cameras = [u.cam for u in units]
        failures = 0
        next_frame = 0
        while not self.stop.is_set():
            status,tick = grab_tick(sl,units,runtime,executor=executor)
            if status=="eof":
                break
            if status!="ok":
                failures += 1
                if failures>=30:
                    raise CaptureError("ZED input lost")
                self.stop.wait(.01)
                continue
            failures = 0
            if tick.received<next_frame:
                continue
            if tick.received-next_frame>.15:
                next_frame = tick.received
            next_frame += 1/15
            depths = [decode_depth(d) for d in tick.depth_mm]
            if self.room is None:
                pivot = estimate_pivot(cameras,depths,[None]*len(cameras))
                from .capture_zed import body_layout
                self.start(cameras,pivot,"zed",body_layout(sl,"BODY_18")[0] if self.args.people else None)
            self.live.publish(tick.rgb,depths,tick.bodies,tick.received)
        return 0

    def run(self):
        threading.Thread(target=self.listen,daemon=True).start()
        try:
            if self.args.take:
                self.rehearsal()
                return 0
            from . import capture_zed as zed
            sl = zed.import_pyzed()
            if sl is None:
                return 2
            parser = argparse.ArgumentParser()
            zed.register(parser.add_subparsers())
            with tempfile.TemporaryDirectory(prefix="orbit-live-") as folder:
                args = parser.parse_args(["capture","--out",folder,"--resolution","HD720",
                                          "--fps","30","--body","BODY_18" if self.args.track or self.args.people else "none"])
                args.concert_callback = self.camera
                return zed.run(args,sl)
        finally:
            if self.room:
                self.room.close()
            elif hasattr(self,"live"):
                self.live.close()


def register(subparsers):
    p = subparsers.add_parser("concert-live",help="Broadcast RGB-D from one ZED or rehearse from a take")
    p.add_argument("--take",type=Path)
    p.add_argument("--detail",action="store_true")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--test-audio",action="store_true",help="Broadcast the generated demo loop")
    source.add_argument("--audio-device",help="FFmpeg DirectShow audio input name")
    p.add_argument("--audio-offset",type=int,default=0,metavar="MS",help="Audio delay, -150 to 150 ms")
    p.add_argument("--people",action="store_true")
    p.add_argument("--track",action="store_true")
    p.add_argument("--title",default="Orbit Live")
    p.add_argument("--host",default="127.0.0.1")
    p.set_defaults(func=lambda args:Broadcast(args).run())
