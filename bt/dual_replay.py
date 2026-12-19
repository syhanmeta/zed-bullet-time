"""Two synchronized views. Missing or out-of-tolerance frames are never repeated as observations."""
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


def pair(take,frame,rows,simulation):
    im = Image.new("RGB",(1280,720),"#0c1018")
    draw = ImageDraw.Draw(im)
    draw.text((32,42),"ORBIT   /   HYBRID REPLAY",fill="#bea9ff")
    draw.text((1120,42),"FRAME   %06d"%frame,fill="#e1e5f1")
    draw.text((32,125),"01    ZED 2i    /    FRONT",fill="#7eeac4")
    draw.text((656,125),"02    "+("SIMULATION" if simulation else "CR-N300")+"    /    REAR",fill="#c1b4ff")
    row = rows[frame]
    front = Image.fromarray(take.read_rgb(take.cameras[0].id,frame))
    im.paste(ImageOps.pad(front,(624,352)),(12,170))
    name = row["file"]
    if name:
        if not re.fullmatch("[0-9]+[.]jpg",name):
            raise ValueError("invalid Canon frame")
        with Image.open(Path(take.root)/"canon"/name) as rear:
            im.paste(ImageOps.pad(rear.convert("RGB"),(624,352)),(644,170))
        draw.text((656,540),"RX DELTA    %+.1f ms"%row["skew_ms"],fill="#b3bed3")
    else:
        draw.text((850,340),"NO MATCHED FRAME",fill="#ffae91")
    draw.rectangle((16,645,1264,648),fill="#293040")
    draw.rectangle((16,645,16+int(1248*(frame+1)/take.frame_count),648),fill="#b69eff")
    return im


def render(take,index,out,ue=None):
    metadata = Path(take.root)/"canon/sync.json"
    rows = [dict(frame=i,file=None) for i in range(take.frame_count)]
    sim = False
    if metadata.exists():
        info = json.loads(metadata.read_text(encoding="utf8"))
        rows = info["frames"]
        sim = info["source"]=="simulation"
        if len(rows)!=take.frame_count or any(r["frame"]!=i for i,r in enumerate(rows)):
            raise ValueError("Canon timeline mismatch")
    fps = take.fps
    cmd = ["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pixel_format","rgb24",
           "-video_size","1280x720","-framerate",str(fps),"-i","-","-an","-c:v","libx264",
           "-pix_fmt","yuv420p","-crf","17","-movflags","+faststart",str(out)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        for i in range(max(0,index-round(3*fps)),min(take.frame_count,index+round(fps)+1)):
            data = pair(take,i,rows,sim).tobytes()
            repeat = 2 if abs(index-i)<fps*.35 else 1
            if i==index:
                repeat = max(1,round(fps*.65))
            for _ in range(repeat):
                proc.stdin.write(data)
            if i==index and ue:
                for png in sorted((ue/"png").glob("Fusion.*.png")):
                    with Image.open(png) as im:
                        proc.stdin.write(im.convert("RGB").tobytes())
    if proc.returncode:
        raise RuntimeError("dual replay encoding failed")
