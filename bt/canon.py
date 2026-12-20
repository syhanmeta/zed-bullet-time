"""CR-N300 hybrid replay. Fixed level mount, world Y up, forward -Z at yaw 0."""
import base64
import bisect
from collections import deque
import io
import ipaddress
import json
import math
from pathlib import Path
import struct
import subprocess
import threading
import time
from urllib import request, parse

from PIL import Image

from .frame_sync import MediaClock,limit,rate
from .director import focus
from .director_worker import worker


def validate(config):
    c = dict(config)
    src = c["source"].strip()
    if not src or "\n" in src or "\r" in src:
        raise ValueError("RTSP 주소 또는 영상 파일을 확인하세요.")
    if src.lower().startswith("rtsp://"):
        parsed = parse.urlsplit(src)
        if not parsed.hostname or parsed.port==0 or any(c.isspace() for c in parsed.hostname):
            raise ValueError("RTSP 호스트가 없습니다.")
    elif Path(src).is_file():
        src = str(Path(src).resolve())
    else:
        raise ValueError("RTSP 주소 또는 영상 파일을 확인하세요.")
    c["source"] = src
    if c.get("host"):
        c["host"] = str(ipaddress.IPv4Address(c["host"]))
        if not src.lower().startswith("rtsp://"):
            raise ValueError("파일 재생 중에는 PTZ 제어를 사용할 수 없습니다.")
    for key,limit in (("x",1000),("y",1000),("z",1000),("yaw",360),("delay",2000),("tolerance",100)):
        c[key] = float(c[key])
        if not math.isfinite(c[key]) or abs(c[key])>limit:
            raise ValueError(key+" 범위를 확인하세요.")
    if c["tolerance"]<1:
        raise ValueError("허용 오차는 1~100ms입니다.")
    c["tilt_bias"] = float(c.get("tilt_bias",0))
    if not -10<=c["tilt_bias"]<=10:
        raise ValueError("Tilt offset outside ±10 degrees")
    c["freed_delay"] = float(c.get("freed_delay",0))
    if not -1000<=c["freed_delay"]<=1000:
        raise ValueError("FreeD delay must be within ±1000 ms")
    c["freed_port"] = int(c.get("freed_port",0))
    if c["freed_port"] and (not c.get("host") or not 1024<=c["freed_port"]<=65535):
        raise ValueError("FreeD needs Canon IPv4 and UDP port 1024..65535")
    for key in ("preset_on","preset_off"):
        value = str(c.get(key,"")).strip()
        if value and (not value.isascii() or not value.isdigit() or not 1<=int(value)<=100):
            raise ValueError("Preset number must be 1..100")
        c[key] = int(value) if value else ""
    if c["preset_on"] or c["preset_off"]:
        if not c.get("host") or not c["preset_on"] or not c["preset_off"] or c["preset_on"]==c["preset_off"]:
            raise ValueError("Two different ON and OFF presets required")
    return c


def angles(cfg,point):
    x,y,z = [v-cfg[k] for v,k in zip(point,"xyz")]
    distance = math.hypot(x,z)
    if distance < .5:
        return None
    pan = (math.degrees(math.atan2(x,-z))-cfg["yaw"]+180)%360-180
    tilt = math.degrees(math.atan2(y,distance))+cfg.get("tilt_bias",0)
    if not (-168<=pan<=168 and -29<=tilt<=89):
        return None
    return round(pan,2),round(tilt,2)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def canon_move(cfg,position):
    # Canon XC control.cgi sessionless absolute position. Positive right and up.
    if position is None:
        values = {"c.1.pan":"stop","c.1.tilt":"stop"}
    else:
        pan,tilt = position
        if not (-168<=pan<=168 and -29<=tilt<=89):
            raise ValueError("PTZ limit")
        values = {"c.1.pan":round(100*pan),"c.1.tilt":round(100*tilt)}
    xc(cfg,values)


def xc(cfg,values):
    base = "http://"+cfg["host"]+"/-wvhttp-01-/"
    auth = request.HTTPPasswordMgrWithDefaultRealm()
    auth.add_password(None,base,cfg.get("user",""),cfg.get("password",""))
    client = request.build_opener(request.ProxyHandler({}),NoRedirect(),
                                  request.HTTPDigestAuthHandler(auth))
    with client.open(base+"control.cgi?"+parse.urlencode(values),timeout=.6) as reply:
        body = reply.read(8192).decode("ascii","replace")
        if reply.headers.get("Livescope-Status")!="0" or "==?" in body:
            raise RuntimeError("XC rejected command")
        if "p" in values and not any(line.strip() in ("p="+str(values["p"]),"p:="+str(values["p"]))
                                     for line in body.splitlines()):
            raise RuntimeError("XC did not acknowledge the requested preset")


def match_frames(stamps,frames,delay,tolerance):
    """Receive-time alignment, positive delay means the PTZ arrives later."""
    times = [f[0]-delay/1000 for f in frames]
    for stamp in stamps:
        i = bisect.bisect_left(times,stamp)
        if not times:
            yield None,None
            continue
        j = min((max(0,i-1),min(i,len(times)-1)),key=lambda k:abs(times[k]-stamp))
        error = (times[j]-stamp)*1000
        yield (j if abs(error)<=tolerance else None),round(error,3)


def save_pair(root,ticks,index,frames,config,telemetry=None):
    folder = root/"canon"
    folder.mkdir()
    stamps = [getattr(tick,"sync_time",tick.received) for tick in ticks]
    tolerance = limit(frames,config)
    rows = []
    saved = set()
    for i,(j,error) in enumerate(match_frames(stamps,frames,config["delay"],tolerance)):
        name = None
        reused = j in saved
        if j is not None:
            name = "%06d.jpg"%j
            if j not in saved:
                (folder/name).write_bytes(frames[j][1])
                saved.add(j)
        rows.append(dict(frame=i,file=name,reused=reused,skew_ms=error,elapsed_ms=round((stamps[i]-stamps[0])*1000,3)))
    if telemetry:
        times = [stamp for stamp,_ in telemetry]
        for row in rows:
            if not row["file"]:
                continue
            t = stamps[row["frame"]]+row["skew_ms"]/1000
            from .freed import sample_at
            pose = sample_at(telemetry,times,t+config.get("freed_delay",0)/1000)
            if pose:
                row["freed"] = pose
    errors = sorted(abs(r["skew_ms"]) for r in rows if r["file"])
    meta = dict(zed_fps=rate(stamps),canon_fps=rate([f[0] for f in frames],max_fps=120),
                unique_rear=len(saved),reused=len(errors)-len(saved),missing=len(rows)-len(errors),
                skew_p95_ms=errors[math.ceil(.95*len(errors))-1] if errors else None,
                requested_tolerance_ms=config["tolerance"],freed_delay_ms=config.get("freed_delay",0),
                freed_matched=sum("freed" in r for r in rows),source="RTSP" if config["source"].lower().startswith("rtsp://") else "simulation",
                basis="media timestamps mapped to monotonic receive clock, arrival fallback",delay_ms=config["delay"],
                tolerance_ms=tolerance,event_frame=index,event_matched=bool(rows[index]["file"]),
                matched=sum(bool(r["file"]) for r in rows),frames=rows,
                mount=dict({k:config[k] for k in ("x","y","z","yaw")},tilt_bias=config.get("tilt_bias",0)))
    pending = folder/"pending.json"
    pending.write_text(json.dumps(meta,indent=2),encoding="utf8")
    pending.rename(folder/"sync.json")
    return meta


class Hybrid:
    def __init__(self,config,seconds):
        self.cfg = validate(config)
        self.duration = seconds+4
        self.frames = deque()
        self.size = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.motor_stop = threading.Event()
        self.proc = None
        self.preview = None
        self.state = "connecting"
        self.aim = self.missing = None
        self.control = "idle"
        self.armed = False
        self.mode = "fixed"
        self.pending = None
        self.pending_at = 0
        self.motion = None
        from .ptz_feedback import Observer
        self.observer = Observer()
        self.meter = self.pose_meter = None
        self.heartbeat = 0
        self.command_lock = threading.Lock()
        self.freed = None
        self.freed_error = False
        if self.cfg["freed_port"]:
            from .freed import Receiver
            try:
                self.freed = Receiver(self.cfg["host"],self.cfg["freed_port"])
            except OSError:
                self.freed_error = True
        self.threads = [threading.Thread(target=f,daemon=True) for f in (self.receive,self.drive)]
        for thread in self.threads:
            thread.start()

    def receive(self):
        while not self.stop.is_set():
            try:
                proc = self.proc = worker("canon_feed.py",stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL)
                proc.stdin.write((self.cfg["source"]+"\n").encode("utf8"))
                proc.stdin.close()
                clock = MediaClock()
                while not self.stop.is_set():
                    head = proc.stdout.read(20)
                    if len(head)!=20:
                        break
                    arrival,pts,size = struct.unpack("<ddI",head)
                    stamp = clock.map(arrival,pts)
                    if not 0<size<=12_000_000:
                        break
                    data = proc.stdout.read(size)
                    if len(data)!=size:
                        break
                    meter = self.meter
                    if meter:
                        meter.submit(1,stamp,data)
                    pose_meter = self.pose_meter
                    if pose_meter:
                        pose_meter.submit(stamp,data)
                    with self.lock:
                        self.frames.append((stamp,data))
                        self.size += size
                        while self.frames and (stamp-self.frames[0][0]>self.duration or self.size>400_000_000):
                            self.size -= len(self.frames.popleft()[1])
                    self.state = "live"
                    if not self.preview or stamp-self.preview[0]>.12:
                        with Image.open(io.BytesIO(data)) as im:
                            im.draft("RGB",(420,236))
                            im.thumbnail((480,270))
                            buf = io.BytesIO()
                            im.save(buf,"JPEG",quality=78)
                            self.preview = stamp,base64.b64encode(buf.getvalue()).decode("ascii")
            except (ValueError,OSError):
                pass
            finally:
                if self.proc:
                    if self.proc.poll() is None:
                        self.proc.kill()
                    self.proc.wait()
                    self.proc.stdout.close()
            self.state = "retry"
            self.stop.wait(1)

    def align_video(self,command):
        from .pose_sync import MotionMeter
        if self.pose_meter:
            self.pose_meter.stop.set()
            self.pose_meter = None
        token = command.split()[-1]
        if token.isdecimal() and self.freed and self.mode in ("fixed","manual"):
            self.pose_meter = MotionMeter(token,self.freed,self.cfg["delay"])

    def light(self,command):
        from .optical_sync import Meter,parse_measure
        if self.meter:
            self.meter.stop.set()
            self.meter = None
        args = parse_measure(command)
        if args and self.mode=="fixed" and not self.armed:
            self.meter = Meter(*args)

    def metadata(self,stamp=None):
        pic = self.preview
        age = time.monotonic()-pic[0] if pic else 999
        aim = self.aim
        if aim and time.monotonic()-aim[0]>=.45:
            aim = None
        with self.lock:
            frames = list(self.frames)
        recent = frames[-121:]
        window = limit(recent,self.cfg)
        error = None
        if stamp is not None:
            idx,delta = next(match_frames([stamp],frames,self.cfg["delay"],window))
            if idx is not None:
                error = delta
        feedback = self.observer.read(self.freed,self.motion) if self.freed else None
        meter = self.meter
        pose_meter = self.pose_meter
        return dict(pose_sync=pose_meter.progress if pose_meter else None,
                    light=meter.progress if meter else None,feedback=feedback,skew_ms=error,fps=rate([x[0] for x in recent],max_fps=120),window_ms=round(window,1),image=pic[1] if age<.7 else None,state=self.state if age<.7 else "offline",
                    target=aim[1] if aim else None,
                    target_seq=aim[2] if aim and len(aim)>2 else None,
                    target_box=aim[3] if aim and len(aim)>3 else None,
                    control=self.control,armed=self.armed,mode=self.mode,
                    freed=self.freed.latest() if self.freed else None,
                    freed_state="bind error" if self.freed_error else "waiting" if self.freed else "off")

    def point(self,cam,tick,box,seq=None):
        self.missing = None
        xyz = focus(cam,tick.depth_mm[0],box)
        target = angles(self.cfg,xyz) if xyz else None
        self.aim = (tick.received,target,seq,tuple(box)) if target else None

    def command(self,cmd):
        from .canon_tracking import parse_ptz
        cmd = parse_ptz(cmd)
        if not cmd or not self.cfg.get("host"):
            return
        if cmd in ("ptz hold","ptz lost"):
            self.missing = time.monotonic() if cmd=="ptz lost" else None
            self.aim = None
            return
        self.heartbeat = time.monotonic()
        if cmd=="ptz ping":
            return
        with self.command_lock:
            # A stop takes priority even when button presses occur in one tick.
            if self.pending not in ("ptz off","ptz fixed","ptz native-off"):
                self.pending = cmd
                self.pending_at = self.heartbeat
        if cmd in ("ptz off","ptz fixed"):
            self.aim = self.missing = None

    def drive(self):
        from .canon_tracking import Driver
        Driver(self).run()

    def snapshot(self):
        with self.lock:
            return list(self.frames)

    def stop_control(self):
        self.motor_stop.set()
        self.armed = False
        self.aim = None

    def finish_pair(self, initial, deadline):
        """Collect late arrivals separately from the ZED grab and PNG writer."""
        self.stop.wait(max(0.,deadline-time.monotonic()))
        last = initial[-1][0] if initial else float("-inf")
        initial.extend(row for row in self.snapshot() if row[0]>last)
        return initial, self.freed.snapshot() if self.freed else None

    def close(self):
        self.stop_control()
        self.stop.set()
        self.light("light stop")
        self.align_video("align stop")
        if self.freed:
            self.freed.close()
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        for thread in self.threads:
            thread.join(timeout=2)
