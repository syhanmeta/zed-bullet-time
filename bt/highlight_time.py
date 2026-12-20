"""Measured source time to constant-rate MP4, with an explicit cut list."""
from bisect import bisect_left
from math import isfinite

from PIL import Image,ImageDraw

from .take_review import timeline_ms


def plan(take,index,info,dual,insert=0):
    fps = take.fps
    if not isfinite(fps) or not 1<=fps<=240 or not 0<=index<take.frame_count:
        raise ValueError("invalid highlight rate or index")
    times,source = timeline_ms(take,info)
    step = 1000/fps
    pivot = times[index]
    before = min(round(3*fps),round((pivot-times[0])/step))
    after = min(round(fps),round((times[-1]-pivot)/step))
    cuts = []
    for offset in range(-before,after+1):
        relative = offset*step
        if not offset:
            if dual:
                cuts.append(dict(kind="freeze",frame=index,frames=max(1,round(.65*fps)),ms=0))
            if insert:
                cuts.append(dict(kind="unreal",frame=index,frames=insert,ms=0))
            continue
        target = pivot+relative
        i = bisect_left(times,target)
        nearest = min(max(0,i-1),min(i,len(times)-1),key=lambda j:abs(times[j]-target))
        # No observation within 3/4 of a frame. Do not extend a frozen pose.
        missing = abs(times[nearest]-target)>.75*step or nearest==index
        cuts.append(dict(kind="gap" if missing else "camera",frame=None if missing else nearest,
                         frames=2 if abs(relative)<=350 else 1,ms=round(relative,3)))
    count = 0
    for cut in cuts:
        cut["start"] = count
        count += cut["frames"]
    return dict(fps=fps,clock=source,event_frame=index,output_frames=count,
                gap_frames=sum(c["frames"] for c in cuts if c["kind"]=="gap"),cuts=cuts)


def write(stream,report,images,raw):
    blank = Image.new("RGB",(1280,720),"#101522")
    ImageDraw.Draw(blank).text((640,360),"ORBIT    /    NO SOURCE FRAME",anchor="mm",fill="#ffae91")
    for cut in report["cuts"]:
        if cut["kind"]=="unreal":
            for path in images:
                with Image.open(path) as image:
                    if image.size!=(1280,720):
                        raise ValueError("unexpected Unreal frame size")
                    stream.write(image.convert("RGB").tobytes())
        else:
            data = blank.tobytes() if cut["kind"]=="gap" else raw(cut["frame"])
            for _ in range(cut["frames"]):
                stream.write(data)
