"""Read-only concert sessions. Only a prepared scan is visible to viewers."""
import http.server
import json
import math
from pathlib import Path
import secrets
import threading
import time

import numpy as np
from PIL import Image

from .bundle import Take
from .geometry import orbit_params

VIEW = Path(__file__).resolve().parents[1]/"viewer"


def cloud(camera,pivot,width,depth_m,image):
    w = min(width,camera.width)
    h = max(1,round(camera.height*w/camera.width))
    cam = camera.scaled(w,h)
    depth = np.asarray(Image.fromarray(depth_m).resize((w,h),Image.NEAREST))
    rgb = np.asarray(Image.fromarray(image).resize((w,h),Image.BILINEAR))
    y,x = np.where(np.isfinite(depth)&(depth>0))
    xyz = (np.column_stack([x,y,np.ones(len(x))])@np.linalg.inv(cam.K).T)*depth[y,x,None]
    mm = np.rint((xyz@cam.pose[:3,:3].T+cam.position-pivot)*1000)
    ok = (abs(mm)<32767).all(axis=1)
    # 3 signed millimetre coordinates, RGB, point diameter.
    pts = np.zeros((int(ok.sum()),10),np.uint8)
    pts[:,:6] = mm[ok].astype("<i2").view(np.uint8)
    pts[:,6:9] = rgb[y[ok],x[ok]]
    # Diameter in units of 2 mm, estimated from the footprint of each sample.
    pts[:,9] = np.clip(np.rint(depth[y[ok],x[ok]]*850/min(cam.fx,cam.fy)),1,255)
    return pts.tobytes()


def layout(cameras,pivot):
    distance,az,el = orbit_params(cameras[0].position,pivot)
    if distance<.1:
        raise ValueError("무대 중심과 카메라 위치를 확인하세요.")
    angles = sorted(orbit_params(c.position,pivot)[1]%360 for c in cameras)
    gaps = np.diff(angles+[angles[0]+360])
    surround = len(angles)>=3 and max(gaps)<=135
    return dict(radius=float(distance),az=float(az),el=float(el),surround=bool(surround),cameras=len(cameras))


def members(bodies,pivot,heights=None):
    positions = {}
    for body in bodies or []:
        if body.get("id") is None or body["id"]==-1:
            continue
        points = np.asarray([v[:3] for v in body.get("keypoints",[]) if v is not None and len(v)>=3],float)
        if len(points):
            points = points[np.isfinite(points).all(axis=1)]
        if len(points)>=3:
            center = np.median(points,axis=0)
            if heights is not None:
                low,high = points[:,1].min(),points[:,1].max()
                if .55<high-low<2.7:
                    center[1] = (low+high)/2
                    heights[str(body["id"])] = round(float(high-low),3)
            positions[str(body["id"])] = np.round(center-pivot,4).tolist()
    return positions


def scan(root,out):
    take = Take.load(root)
    cameras = take.cameras
    pivot = np.array(take.pivot,dtype=float)
    if not cameras or not take.frame_count or not np.isfinite(pivot).all() or take.fps<=0:
        raise ValueError("유효한 무대 테이크를 선택하세요.")
    geometry = layout(cameras,pivot)
    step = max(1,math.ceil(take.fps/15))
    width = max(100,int(280/math.sqrt(len(cameras))))
    out.mkdir(parents=True,exist_ok=False)
    tracks = {}
    frames = []
    valid = 0
    for pos,i in enumerate(range(0,take.frame_count,step)):
        parts = []
        for camera in cameras:
            parts.append(cloud(camera,pivot,width,take.read_depth_m(camera.id,i),take.read_rgb(camera.id,i)))
        data = b"".join(parts)
        valid += bool(data)
        (out/f"{pos}.bin").write_bytes(data)
        frames.append(i)
        for member,point in members(take.read_bodies(i),pivot).items():
            tracks.setdefault(member,{})[pos] = point
    if not valid:
        raise ValueError("사용 가능한 깊이가 없습니다.")
    info = dict(count=len(frames),fps=take.fps/step,duration=take.frame_count/take.fps,
                tracks=tracks,valid=valid,demo=False,**geometry)
    (out/"stage.json").write_text(json.dumps(info,allow_nan=False),encoding="utf8")
    print(f"{valid}/{len(frames)} frames, {len(cameras)} cameras, {len(tracks)} tracks")


def register(subparsers):
    p = subparsers.add_parser("concert",help="Prepare a 3D concert scan")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.set_defaults(func=lambda a:scan(a.take,a.out) or 0)


class Room:
    def __init__(self,folder,title,host="127.0.0.1",audio=None,live=None):
        self.stage = dict(live.stage) if live else (json.loads((folder/"stage.json").read_text(encoding="utf8")) if folder else
                      dict(demo=True,count=0,radius=5,az=0,el=3,surround=True,tracks={},duration=24))
        from .concert_sound import theme
        audio = theme() if audio is None and not folder and not live else audio
        self.stage["audio"] = bool(audio)
        self.stage["title"] = title[:80] or "Orbit Concert"
        self.prefix = "/"+secrets.token_urlsafe(18)+"/"
        self.start = time.monotonic()
        self.folder = folder
        self.closed = False
        self.live = live
        room = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_GET(self):
                if room.closed or not self.path.startswith(room.prefix):
                    return self.send_error(404)
                name = self.path[len(room.prefix):]
                try:
                    if live and name.startswith("live/") and name[5:].isascii() and name[5:].isdigit() and len(name)<20:
                        raw = live.after(int(name[5:]))
                        mime = "application/octet-stream"
                        self.connection.settimeout(2)
                    elif name=="clock":
                        raw = json.dumps(dict(elapsed=time.monotonic()-room.start)).encode()
                        mime = "application/json"
                    elif name=="music.wav" and audio:
                        raw = audio
                        mime = "audio/wav"
                    elif name=="stage.json":
                        raw = json.dumps(room.stage).encode()
                        mime = "application/json"
                    elif name in ("","concert.js","concert.css","btmath.js","stage.js"):
                        raw = (VIEW/(name or "concert.html")).read_bytes()
                        mime = "text/javascript" if name.endswith(".js") else "text/css" if name else "text/html"
                    elif (folder and name.endswith(".bin") and name[:-4].isascii()
                          and name[:-4].isdigit() and len(name)<14 and int(name[:-4])<room.stage["count"]):
                        raw = (folder/name).read_bytes()
                        mime = "application/octet-stream"
                    else:
                        return self.send_error(404)
                except OSError:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type",mime)
                self.send_header("Content-Length",str(len(raw)))
                self.send_header("Cache-Control","no-store")
                self.send_header("Referrer-Policy","no-referrer")
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

        self.server = http.server.ThreadingHTTPServer((host,0),Handler)
        self.url = f"http://{host}:{self.server.server_port}{self.prefix}"
        threading.Thread(target=self.server.serve_forever,args=(.08,),daemon=True).start()

    def close(self):
        self.closed = True
        if self.live:
            self.live.close()
        self.server.shutdown()
        self.server.server_close()
