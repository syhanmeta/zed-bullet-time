"""Build an Unreal sequence package from a prepared scan, at original show speed."""
import json
import math
from pathlib import Path
import shutil
import uuid
import wave

import numpy as np

from .bundle import Take,CameraInfo
from .export_unreal import MANIFEST_FORMAT,frame_primitives,world_to_ue,camera_to_ue,cine_camera
from .geometry import orbit_pose
from .gltf import write_glb


def package(root,stage,out,view="front",member=None,music=None):
    take = Take.load(root)
    info = json.loads((stage/"stage.json").read_text(encoding="utf8"))
    step = max(1,math.ceil(take.fps/15))
    if (info["count"]!=len(range(0,take.frame_count,step)) or
            info["cameras"]!=len(take.cameras) or
            abs(info["duration"]-take.frame_count/take.fps)>1e-6):
        raise ValueError("테이크가 변경되었습니다. 다시 스캔하세요.")
    if info["count"]>450:
        raise ValueError("UE 내보내기는 최대 450개 메시 프레임입니다. 짧은 테이크를 선택하세요.")
    if music:
        with wave.open(str(music),"rb") as f:
            if abs(f.getnframes()/f.getframerate()-info["duration"])>.001:
                raise ValueError("음원과 공연 길이가 다릅니다.")
    full = info["surround"]
    yaw,pitch,scale = {"front":(0,0,1),"balcony":(0,17 if full else 12,1.3),
                       "above":(32 if full else 19,56 if full else 14,1.18),
                       "follow":(0,3,.7)}[view]
    track = info["tracks"].get(str(member))
    if view=="follow" and not track:
        raise ValueError("공연에서 추적할 멤버를 선택하세요.")
    content = "Concert_"+uuid.uuid4().hex[:10]
    out.mkdir(parents=True,exist_ok=False)
    (out/"frames").mkdir()
    frames,plan = [],[]
    previous = None
    focus = np.zeros(3)
    for i in range(take.frame_count):
        pos = i//step
        if i%step==0:
            name = f"frame_{i:06d}"
            file = "frames/"+name+".glb"
            primitives = frame_primitives(take,i,stride=max(2,take.cameras[0].width//320))
            write_glb(out/file,primitives,mesh_name=name)
            frames.append(dict(file=file,capture_frame=i))
            if i%10==0:
                print(f"UE {i+1}/{take.frame_count}",flush=True)
        if view=="follow" and str(pos) in track:
            point = np.array(track[str(pos)])
            focus = point if previous is None else focus+.32*(point-focus)
            previous = point
        pose = orbit_pose(np.asarray(take.pivot)+focus,info["radius"]*scale,
                          info["az"]+yaw,min(78,info["el"]+pitch))
        plan.append(dict(t=i/take.fps,capture_frame=pos*step,source_frame=i,
                         phase="concert",camera=camera_to_ue(pose)))
    focal = 360/.39
    lens = cine_camera(CameraInfo("stage",1280,720,focal,focal,639.5,359.5))
    data = dict(format=MANIFEST_FORMAT,take=content,plan=plan,frames=frames,
                fps=take.fps,plan_meta=dict(mode="concert",freeze_frame=0,view=view,member=member),
                camera=lens,pivot_ue=world_to_ue(take.pivot).tolist(),
                content_path="/Game/OrbitConcert/"+content,sequence_name="LS_"+content,
                actor_prefix=content+"_",music="music.wav" if music else None)
    if music:
        shutil.copyfile(music,out/"music.wav")
    source = Path(__file__).resolve().parents[1]/"unreal"
    for name in ("import_bullet_time.py","import_concert.py"):
        shutil.copyfile(source/name,out/name)
    (out/"manifest.json").write_text(json.dumps(data,allow_nan=False),encoding="utf8")
    return data


def register(subparsers):
    p = subparsers.add_parser("concert-ue",help="Create UE 5.8 show sequence with optional audio")
    for arg in ("take","stage","out"):
        p.add_argument("--"+arg,type=Path,required=True)
    p.add_argument("--view",choices=("front","balcony","above","follow"),default="front")
    p.add_argument("--member")
    p.add_argument("--music",type=Path)
    p.set_defaults(func=lambda a:package(a.take,a.stage,a.out,a.view,a.member,a.music) and 0)
