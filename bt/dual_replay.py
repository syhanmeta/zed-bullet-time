"""Two synchronized views. Missing or out-of-tolerance frames are never repeated as observations."""
import subprocess

from PIL import Image, ImageDraw, ImageOps


def pair(take,frame,rows,simulation,tolerance=100):
    im = Image.new("RGB",(1280,720),"#0c1018")
    draw = ImageDraw.Draw(im)
    draw.text((32,42),"ORBIT   /   HYBRID REPLAY",fill="#bea9ff")
    draw.text((1120,42),"FRAME   %06d"%frame,fill="#e1e5f1")
    mock = getattr(take,"source",None)=="mock"
    draw.text((32,125),"01    "+("SIMULATION" if mock else "ZED 2i")+"    /    FRONT",fill="#7eeac4")
    draw.text((656,125),"02    "+("SIMULATION" if simulation or mock else "CR-N300")+"    /    REAR",fill="#c1b4ff")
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
    from .highlight_time import plan,write
    files = sorted((ue/"png").glob("Fusion.*.png")) if ue else []
    if ue and not files:
        raise ValueError("no rendered frames")
    report = plan(take,index,info,True,len(files))
    def raw(i):
        return pair(take,i,rows,sim,info.get("tolerance_ms")).tobytes()
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        write(proc.stdin,report,files,raw)
    if proc.returncode:
        raise RuntimeError("dual replay encoding failed")
    return report
