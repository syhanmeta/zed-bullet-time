"""Two synchronized views. Missing or out-of-tolerance frames are never repeated as observations."""
import subprocess

from PIL import Image, ImageDraw, ImageOps


def pair(take,frame,rows,simulation,tolerance=100):
    im = Image.new("RGB",(1280,720),"#0c1018")
    draw = ImageDraw.Draw(im)
    draw.text((32,42),"ORBIT   /   HYBRID REPLAY",fill="#bea9ff")
    draw.text((1120,42),"FRAME   %06d"%frame,fill="#e1e5f1")
    draw.text((32,125),"01    ZED 2i    /    FRONT",fill="#7eeac4")
    draw.text((656,125),"02    "+("SIMULATION" if simulation else "CR-N300")+"    /    REAR",fill="#c1b4ff")
    row = rows[frame]
    front = Image.fromarray(take.read_rgb(take.cameras[0].id,frame))
    im.paste(ImageOps.pad(front,(624,352)),(12,170))
    from .take_review import read_rear
    rear,status = read_rear(take,dict(frames=rows,tolerance_ms=tolerance),frame)
    if rear is not None:
        im.paste(ImageOps.pad(rear,(624,352)),(644,170))
        suffix = "    /    REUSED" if row.get("reused") else ""
        draw.text((656,540),"RX DELTA    %+.1f ms"%row["skew_ms"]+suffix,fill="#b3bed3")
    else:
        draw.text((805,340),"NO MATCHED FRAME    /    "+status.upper(),fill="#ffae91")
    draw.rectangle((16,645,1264,648),fill="#293040")
    draw.rectangle((16,645,16+int(1248*(frame+1)/take.frame_count),648),fill="#b69eff")
    return im


def render(take,index,out,ue=None):
    from .take_review import metadata
    info = metadata(take)
    if not info:
        raise ValueError("Canon timeline missing or invalid")
    rows = info["frames"]
    sim = info.get("source")=="simulation"
    fps = take.fps
    cmd = ["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pixel_format","rgb24",
           "-video_size","1280x720","-framerate",str(fps),"-i","-","-an","-c:v","libx264",
           "-pix_fmt","yuv420p","-crf","17","-movflags","+faststart",str(out)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        for i in range(max(0,index-round(3*fps)),min(take.frame_count,index+round(fps)+1)):
            data = pair(take,i,rows,sim,info.get("tolerance_ms")).tobytes()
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
