"""Local click annotations. Save only frames explicitly approved by the operator."""
import io
import json
from pathlib import Path
import subprocess
import time
import tkinter as tk

from PIL import Image, ImageTk
from .studio import frame, button, label, WHITE, DARK, LIME, INK


def get_frame(video,ms):
    data = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file,pipe",
        "-ss","%.3f"%(ms/1000),"-i",str(video),"-frames:v","1","-vf","scale=960:-2",
        "-f","image2pipe","-vcodec","png","pipe:1"],timeout=8,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    return Image.open(io.BytesIO(data)).convert("RGB")


def save_example(folder,video,ms,image,points):
    if set(points)!={"ball","hoop"} or ms<0:
        raise ValueError("공과 골대 중심을 표시하거나 각각 ‘없음’을 선택하세요.")
    for p in points.values():
        if p is not None and (len(p)!=2 or not all(0<=v<=1 for v in p)):
            raise ValueError("표시 위치를 확인하세요.")
    folder.mkdir(parents=True,exist_ok=True)
    photo = folder/("%010d.jpg"%ms)
    annotation = photo.with_suffix(".json")
    if annotation.exists() or photo.exists():
        raise ValueError("이미 저장한 시점입니다.")
    record = dict(source=Path(video).name,ms=ms,**points)
    with photo.open("xb") as f:
        image.save(f,"JPEG",quality=95)
    with annotation.open("x",encoding="utf8") as f:
        json.dump(record,f,ensure_ascii=False)


class LabelDesk:
    def __init__(self,parent,video,base):
        self.video = video
        self.folder = base/"CourtLabels"/str(time.time_ns())
        self.win = w = tk.Toplevel(parent,bg=DARK)
        w.title("Orbit Studio   /   농구 정답 표시")
        label(w,"왼쪽 클릭  ·  공 중심      오른쪽 클릭  ·  골대 그물 중심",12,True,LIME).pack(pady=8)
        self.canvas = tk.Canvas(w,width=960,height=540,bg="#121214",highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>",lambda e:self.mark("ball",e))
        self.canvas.bind("<Button-3>",lambda e:self.mark("hoop",e))
        self.note = label(w,"",10,color=INK)
        self.note.pack(pady=4)
        bar = frame(w,WHITE,padx=6,pady=6)
        bar.pack(fill="x")
        self.ms = tk.StringVar(w,"0.0")
        tk.Entry(bar,width=9,textvariable=self.ms).pack(side="left")
        button(bar,"초 이동",self.seek,DARK,INK).pack(side="left")
        for step in (-100,100,1000):
            button(bar,"%+.1f초"%(step/1000),lambda v=step:self.seek(v),DARK,INK).pack(side="left",padx=2)
        for k,name in (("ball","공 없음"),("hoop","골대 없음")):
            button(bar,name,lambda key=k:self.mark(key,None),DARK,INK).pack(side="left",padx=2)
        button(bar,"이 장면 저장",self.save,LIME,DARK).pack(side="right")
        self.current = 0
        self.image = None
        self.count = 0
        self.seek()
        w.grab_set()

    def seek(self,step=None):
        try:
            ms = max(0,self.current+step if step else round(float(self.ms.get())*1000))
            image = get_frame(self.video,ms)
        except (ValueError,OverflowError,OSError,subprocess.SubprocessError):
            self.ms.set("%.3f"%(self.current/1000))
            self.note.configure(text="해당 시점을 읽지 못했습니다. 이전 화면을 유지합니다.")
            return
        self.current = ms
        self.ms.set("%.3f"%(ms/1000))
        image.thumbnail((960,540))
        self.image = image
        self.points = {}
        self.canvas.delete("all")
        self.canvas.configure(width=image.width,height=image.height)
        self.photo = ImageTk.PhotoImage(image,master=self.win)
        self.canvas.create_image(0,0,anchor="nw",image=self.photo)
        self.status()

    def mark(self,key,event):
        if not self.image:
            return
        self.canvas.delete(key)
        self.points[key] = None
        if event:
            x,y = event.x,event.y
            self.points[key] = [x/self.image.width,y/self.image.height]
            self.canvas.create_oval(x-7,y-7,x+7,y+7,width=2,tags=key,
                                    outline="#ffc469" if key=="ball" else "#c3a4ff")
        self.status()

    def status(self):
        names = ["미표시" if k not in self.points else "표시" if self.points[k] else "없음"
                 for k in ("ball","hoop")]
        self.note.configure(text="%.3f초    공 %s   /   골대 %s     ·     저장 %d장   ·   CourtLabels/%s"%
                            (self.current/1000,*names,self.count,self.folder.name))

    def save(self):
        if not self.image:
            return
        try:
            save_example(self.folder,self.video,self.current,self.image,self.points)
        except (ValueError,OSError) as exc:
            self.note.configure(text=str(exc))
            return
        self.count += 1
        self.status()
