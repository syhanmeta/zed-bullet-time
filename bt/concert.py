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


def samples(cam,pivot,x,y,z):
    rays = np.column_stack(((x-cam.cx)/cam.fx,(y-cam.cy)/cam.fy,np.ones(len(x))))
    return (rays*z[:,None])@cam.pose[:3,:3].T+cam.position-pivot


def pack(xyz,colors,z,cam):
    mm = np.rint(xyz*1000)
    ok = (abs(mm)<32767).all(axis=1)
    # 3 signed millimetre coordinates, RGB, point diameter in units of 2 mm.
    pts = np.zeros((int(ok.sum()),10),np.uint8)
    pts[:,:6] = mm[ok].astype("<i2").view(np.uint8)
    pts[:,6:9] = colors[ok]
    pts[:,9] = np.clip(np.rint(z[ok]*850/min(cam.fx,cam.fy)),1,255)
    return pts.tobytes()


def detail_cells(xyz,x,y,w,h,centers):
    # Rank stage samples by distance to the nearest performer. Dilate their
    # silhouettes by one cell so thin limbs and backlit edges get sampled too.
    score = np.full(len(x),np.inf)
    for cx,cy,cz in list(centers)[:16] or [(0,0,0)]:
        d = (xyz[:,0]-cx)**2+(xyz[:,2]-cz)**2
        dy = np.abs(xyz[:,1]-cy)
        score = np.minimum(score,np.where(dy<=1.35,d+.16*dy**2,np.inf))
    grid = np.full((h,w),np.inf)
    grid[y,x] = score
    extended = np.pad(grid,1,constant_values=np.inf)
    return np.minimum.reduce([extended[j:j+h,i:i+w] for j in range(3) for i in range(3)])


def cloud(camera,pivot,width,depth_m,image,detail=False,centers=()):
    w = min(width,camera.width)
    h = max(1,round(camera.height*w/camera.width))
    cam = camera.scaled(w,h)
    depth = np.asarray(Image.fromarray(depth_m).resize((w,h),Image.NEAREST))
    rgb = np.asarray(Image.fromarray(image).resize((w,h),Image.BILINEAR))
    y,x = np.where(np.isfinite(depth)&(depth>0))
    z = depth[y,x]
    xyz = samples(cam,pivot,x,y,z)
    factor = min(3,camera.width//w,camera.height//h)
    if not detail or factor<2 or not len(z):
        return pack(xyz,rgb[y,x],z,cam)
    score = detail_cells(xyz,x,y,w,h,centers)
    iy,ix = np.where(score<=1.55)
    if not len(iy):
        return pack(xyz,rgb[y,x],z,cam)
    # Never spend more than one extra full grid, even on close-ups.
    if factor>2 and len(iy)>w*h//5:
        factor = 2
    budget = w*h//(factor*factor)
    if len(iy)>budget:
        top = np.argpartition(score[iy,ix],budget)[:budget]
        iy,ix = iy[top],ix[top]
    coarse = np.ones((h,w),bool)
    coarse[iy,ix] = False
    keep = coarse[y,x]
    base = pack(xyz[keep],rgb[y[keep],x[keep]],z[keep],cam)
    dy,dx = np.indices((factor,factor)).reshape(2,-1)
    u = (ix[:,None]*factor+dx).ravel()
    v = (iy[:,None]*factor+dy).ravel()
    # Read calibrated source pixels, never interpolate across a depth discontinuity.
    sx = ((u+.5)*camera.width/(w*factor)).astype(int)
    sy = ((v+.5)*camera.height/(h*factor)).astype(int)
    fine_z = depth_m[sy,sx]
    inside = np.isfinite(fine_z)&(fine_z>0)
    sx,sy,fine_z = sx[inside],sy[inside],fine_z[inside]
    fine = samples(camera,pivot,sx,sy,fine_z)
    return base+pack(fine,image[sy,sx],fine_z,camera.scaled(w*factor,h*factor))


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


def scan(root,out,detail=False,people=False):
    take = Take.load(root)
    cameras = take.cameras
    if people and not take.body_info:
        raise ValueError("인물 분리에는 신체 추적을 포함한 테이크가 필요합니다.")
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
        bodies = take.read_bodies(i)
        positions = members(bodies,pivot)
        parts = []
        for camera in cameras:
            parts.append(cloud(camera,pivot,width,take.read_depth_m(camera.id,i),take.read_rgb(camera.id,i),
                               detail,positions.values()))
        data = b"".join(parts)
        if people:
            from .performer import isolate
            data = isolate(data,bodies,pivot,take.body_info.get("bones"))
        valid += bool(data)
        (out/f"{pos}.bin").write_bytes(data)
        frames.append(i)
        for member,point in positions.items():
            tracks.setdefault(member,{})[pos] = point
    if not valid:
        raise ValueError("사용 가능한 깊이가 없습니다.")
    info = dict(count=len(frames),fps=take.fps/step,duration=take.frame_count/take.fps,
                tracks=tracks,valid=valid,demo=False,people=people,detail=detail,**geometry)
    (out/"stage.json").write_text(json.dumps(info,allow_nan=False),encoding="utf8")
    print(f"{valid}/{len(frames)} frames, {len(cameras)} cameras, {len(tracks)} tracks")


def register(subparsers):
    p = subparsers.add_parser("concert",help="Prepare a 3D concert scan")
    p.add_argument("--take",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--detail",action="store_true")
    p.add_argument("--people",action="store_true")
    p.set_defaults(func=lambda a:scan(a.take,a.out,a.detail,a.people) or 0)


class Room:
    def __init__(self,folder,title,host="127.0.0.1",audio=None,live=None):
        self.stage = dict(live.stage) if live else (json.loads((folder/"stage.json").read_text(encoding="utf8")) if folder else
                      dict(demo=True,count=0,radius=5,az=0,el=3,surround=True,tracks={},duration=24))
        from .concert_sound import theme
        audio = theme() if audio is None and not folder and not live else audio
        self.stage["audio"] = bool(audio)
        self.stage["title"] = title[:80] or "Orbit Concert"
        self.prefix = "/"+secrets.token_urlsafe(18)+"/"
        self.start = live.started if live else time.monotonic()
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
                    elif (live and live.sound and name.startswith("sound/") and len(name)<18
                          and name[6:].isascii() and name[6:].isdigit()):
                        raw = live.sound.after(int(name[6:]))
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
