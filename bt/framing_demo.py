"""Repeatable two-person walk-through of the guide, independent of any device."""
import math
import tkinter as tk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

from .bundle import CameraInfo
from .framing import Framer, depth_packet
from .rig_plan import pinhole, views, zoom_lens
from .rig_search import subjects
from .motion_review import COLORS, STEPS, TYPES, PATHS, positions, review, render_rear, save_report
from tkinter import ttk, filedialog, messagebox
from .studio import frame, label, button, WHITE, DARK, INK, LIME, MUTED

W, H = 640, 360
GOLD = "#ffbd77"


def camera(cfg, front=None):
    w,h,fx,fy,cx,cy = front or pinhole(cfg["front"])
    return CameraInfo("demo", w,h,fx,fy,cx,cy, np.diag([1,-1,-1,1]).tolist()).scaled(W,H)


def compare(cfg, front, lens, selected=None):
    rows = review(cfg,front,lens,selected or 0)[::4]
    return len(rows), sum(r[0].clear for r in rows), sum(r[1].clear for r in rows)


def scene(cfg, cam, step):
    # Analytic boxes deliberately bypass the detector. Keep performer IDs stable.
    phase = step/STEPS
    image = Image.new("RGB", (W,H), "#0e1422")
    draw = ImageDraw.Draw(image)
    for y in range(0,H,3):
        t = y/H
        draw.rectangle((0,y,W,y+2),fill=(16+int(20*t),22+int(21*t),39+int(34*t)))
    for x in range(-W,2*W+1,80):
        draw.line((W/2,H*.49,x,H), fill="#3c4864")
    for i in range(10):
        y = H*(.5+.005*i*i)
        draw.line((0,y,W,y),fill="#37435f")
    draw.rectangle((0,0,W,H*.49),fill="#171f32")
    for x in range(20,W,40):
        draw.line((x,0,x,H*.48),fill="#26324c",width=2)
    draw.line((0,H*.49,W,H*.49),fill="#7386b0",width=2)
    tracks = []
    depth = np.zeros((H,W),np.uint16)
    feet = positions(cfg,step)
    for i in sorted((1,0),key=lambda idx:feet[idx,2]):
        x, floor, z = feet[i]
        z = -z
        if not .5 <= z <= 65:
            continue
        u = cam.cx+.5+cam.fx*x/z
        top = cam.cy+.5-cam.fy*(floor+1.75)/z
        bottom = cam.cy+.5-cam.fy*floor/z
        radius = .29*cam.fx/z
        a,b,r,d = max(0,u-radius),max(0,top),min(W,u+radius),min(H,bottom)
        if r-a<2 or d-b<5:
            continue
        depth[int(b):int(d),int(a):int(r)] = round(z*1000)
        h = bottom-top
        color = COLORS[i]
        draw.ellipse((u-.085*h,top,u+.085*h,top+.17*h),fill=color)
        draw.rounded_rectangle((u-radius*.69,top+.19*h,u+radius*.69,top+.58*h),
                               radius=max(1,int(h*.04)),fill=color)
        stride = math.sin(phase*8*math.pi)*.26
        for side in (-1,1):
            draw.line((u+side*radius*.42,top+.53*h,u+side*radius*(.52+stride),bottom),
                      fill=color,width=max(1,int(.08*h)))
            draw.line((u+side*radius*.72,top+.24*h,u+side*radius*.94,top+.55*h),
                      fill=color,width=max(1,int(.05*h)))
        if i==0 and 80<=step<89:
            continue
        draw.rectangle((a,b,r,d),outline=color)
        draw.text((a+2,b+1),f"P{i+1}",fill=color)
        tracks.append((i+1,[a/W,b/H,r/W,d/H,.98]))
    if 98<=step<108:
        depth.fill(0)
    return image, tracks, depth_packet(cam,depth)


class Rehearsal:
    def __init__(self, planner, cfg):
        self.planner, self.cfg = planner, dict(cfg)
        self.cam = camera(cfg,planner.front)
        self.lens = zoom_lens(planner.rows, int(planner.slider.get())) if planner.rows else None
        self.win = win = tk.Toplevel(planner.win, bg=DARK)
        win.title("Orbit Studio   /   동선 리허설")
        win.transient(planner.win)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.grab_set()
        top = frame(win,WHITE,padx=14,pady=10)
        top.pack(fill="x")
        label(top,"동선 리허설   /   합성 입력",13,True,GOLD).pack(side="left")
        self.mode = tk.IntVar(win,0)
        for i,name in enumerate(("단체","P1","P2")):
            tk.Radiobutton(top,text=name,variable=self.mode,value=i,command=self.restart,
                           bg=WHITE,fg=LIME,selectcolor=DARK,activebackground=WHITE,
                           activeforeground=INK).pack(side="left",padx=6)
        button(top,"처음부터",self.restart,DARK,INK).pack(side="right")
        self.play = button(top,"일시정지",self.toggle,DARK,LIME)
        self.play.pack(side="right",padx=6)
        row = frame(win)
        row.pack(fill="x",padx=14,pady=6)
        self.path = ttk.Combobox(row,state="readonly",values=PATHS,width=12)
        self.path.current(0)
        self.path.pack(side="left",padx=(0,6))
        self.path.bind("<<ComboboxSelected>>", lambda e:self.restart())
        self.view = ttk.Combobox(row,state="readonly",values=TYPES,width=12)
        self.view.current(2)
        self.view.pack(side="left")
        self.view.bind("<<ComboboxSelected>>", lambda e:self.draw())
        delay,speed = planner.response or (250,30)
        self.delay = tk.StringVar(win,str(delay))
        self.speed = tk.StringVar(win,str(speed))
        if planner.response:
            label(row,"FreeD 기본값",9,color=GOLD).pack(side="right",padx=3)
        for title,var in (("지연 ms",self.delay),("속도 °/s",self.speed)):
            label(row,title,9).pack(side="left",padx=(12,3))
            ttk.Entry(row,textvariable=var,width=6).pack(side="left")
        button(row,"조건 적용",self.restart,WHITE,LIME,8,4).pack(side="left",padx=5)
        button(row,"CSV 저장",self.export,WHITE,INK,8,4).pack(side="right")
        self.preview_width = min(480,max(300,(win.winfo_screenwidth()-76)//2))
        self.picture = tk.Label(win,bg=DARK,bd=0)
        self.picture.pack(padx=14,pady=(0,6))
        self.reason = label(win,"",10,True,INK)
        self.reason.pack(fill="x",padx=14)
        self.motion = label(win,"",9,color=MUTED)
        self.motion.pack(fill="x",padx=14,pady=(0,4))
        self.status = label(win,"",11,True,LIME)
        self.status.pack(fill="x",padx=14)
        self.detail = label(win,"",10,color=INK)
        self.detail.pack(fill="x",padx=14,pady=4)
        self.stats = label(win,"",9,True,GOLD)
        self.stats.pack(fill="x",padx=14,pady=(0,6))
        self.strip = tk.Canvas(win,height=20,bg=DARK,highlightthickness=0,cursor="hand2")
        self.strip.pack(fill="x",padx=14,pady=(0,6))
        self.strip.bind("<Button-1>",lambda e:self.seek(round(STEPS*e.x/max(1,self.strip.winfo_width()))))
        bar = frame(win)
        bar.pack(fill="x",padx=14)
        for name,index in [("진입",0),("중간 지점",60),("P1 소실",85),("깊이 누락",102)]:
            button(bar,name,lambda n=index:self.seek(n),WHITE,INK,8,5).pack(
                side="left",fill="x",expand=True,padx=2)
        label(win,"키 1.75 m  ·  바닥 Y −1.45 m  ·  감지 상자 모의 입력  ·  실제 모터 제어 없음",
              9,color=MUTED).pack(fill="x",padx=14,pady=10)
        self.timer = None
        self.restart()

    def stop(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        self.play.configure(text="재생")

    def restart(self):
        self.stop()
        try:
            delay, speed = float(self.delay.get()),float(self.speed.get())
            proposed = dict(self.cfg,path_index=self.path.current())
            rows = review(proposed,self.planner.front,self.lens,self.mode.get(),delay,speed)
        except ValueError:
            self.mode.set(self.applied_mode)
            self.path.current(self.cfg["path_index"])
            self.stats.configure(text="지연 0~3000 ms, 속도 0.1~180°/s 범위로 입력한 뒤 조건을 적용하세요.")
            return
        self.cfg = proposed
        self.applied_mode = self.mode.get()
        self.conditions = (self.applied_mode,delay,speed,bool(self.lens))
        self.rows = rows
        counts = [sum(r[i].clear for r in rows[::4]) for i in range(3)]
        self.stats.configure(text=f"양쪽 전신   /   고정 {counts[0]}/31    이상적 추적 {counts[1]}/31    지연 추적 {counts[2]}/31    ·    {delay:g} ms   {speed:g}°/s   ·   구간 클릭으로 이동")
        self.step = 0
        self.engine = Framer(self.mode.get() or None)
        self.tick()

    def export(self):
        self.stop()
        path = filedialog.asksaveasfilename(parent=self.win,defaultextension=".csv",
                                            filetypes=[("CSV","*.csv")],initialfile="orbit-motion.csv")
        if path:
            try:
                save_report(path,self.rows,self.cfg,*self.conditions)
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def seek(self, index):
        self.stop()
        self.engine = Framer(self.mode.get() or None)
        index = max(0,min(STEPS,index))
        for step in range(index):
            _,tracks,_ = scene(self.cfg,self.cam,step)
            self.engine.update(step/12,tracks)
        self.step = index
        self.draw()

    def toggle(self):
        if self.timer is not None:
            self.stop()
        elif self.step>=STEPS:
            self.restart()
        else:
            self.step += 1
            self.tick()

    def tick(self):
        self.timer = None
        self.play.configure(text="일시정지")
        self.draw()
        if self.step < STEPS:
            def advance():
                self.step += 1
                self.tick()
            self.timer = self.win.after(83, advance)
        else:
            self.stop()

    def draw(self):
        image,tracks,sample = scene(self.cfg,self.cam,self.step)
        shot = self.engine.update(self.step/12,tracks,sample,self.cfg)
        draw = ImageDraw.Draw(image)
        a,b,r,d = shot.rect
        draw.rectangle((a*W,b*H,r*W-1,d*H-1),outline=GOLD,width=3)
        mode = self.view.current()
        check = self.rows[self.step][mode]
        rear = render_rear(self.cfg,self.lens,self.step,check)
        width = self.preview_width
        height = round(width*9/16)
        pair = Image.new("RGB",(2*width+8,height),"#0e1016")
        for i,(view,title) in enumerate(((image,"01   ZED"),(rear,"02   CR-N300"))):
            mini = view.resize((width,height),Image.BILINEAR)
            pen = ImageDraw.Draw(mini)
            pen.rectangle((8,8,110,31),fill="#0d1320")
            pen.text((15,13),title,fill=COLORS[i])
            pair.paste(mini,(i*(width+8),0))
        self.picture.photo = ImageTk.PhotoImage(pair)
        self.reason.configure(text="ZED   "+(check.front or "전신 가능")+"      /      CR-N300   "+(check.rear or "전신 가능"),
                              fg=LIME if check.clear else "#ffa48e")
        pose = f"팬 {check.pan:+.1f}°   틸트 {check.tilt:+.1f}°" if check.pan is not None else "조준 불가"
        self.motion.configure(text=TYPES[mode]+"    "+pose+"    "+check.note)
        strip = self.strip
        strip.delete("all")
        size = max(strip.winfo_width(),width*2+8)/len(self.rows)
        for j,row in enumerate(self.rows):
            col = "#48b995" if row[mode].clear else "#c06577"
            strip.create_rectangle(j*size,4,(j+1)*size,16,fill=col,outline="")
        strip.create_line((self.step+.5)*size,0,(self.step+.5)*size,20,width=3,fill="white")
        self.picture.configure(image=self.picture.photo)
        status = dict(active="구도 추천",blocked="겹침 · 유지",hold="소실 · 유지",
                      lost="대상 소실 · 재선택 필요",waiting="화각 안에 인물 없음")[shot.state]
        self.status.configure(text=f"{self.step/12:04.1f} / 10초    {status}    {len(shot.ids)}명    {1/(r-a):.2f}×")
        text = "예상각 보류   ·   가림, 깊이, 대상 선택 및 설치 범위를 확인하세요."
        if shot.advice:
            pan, tilt, required = shot.advice
            rear = views(dict(self.cfg,pan=pan,tilt=tilt),self.planner.front,self.lens)[1]
            seen = subjects(rear,positions(self.cfg,self.step),1.75)[0]
            fit = all(seen[i-1] for i in shot.ids)
            text = f"팬 {pan:+.1f}°   틸트 {tilt:+.1f}°   ·   " + ("전신 가능" if fit else "가림 또는 잘림")
            if self.lens:
                text += "   ·   보정 렌즈 기준"
            else:
                extra = required-self.cfg["rear"]
                text += f"   ·   여유 포함 {required:.1f}°"
                if extra>0:
                    text += f"   (설정보다 +{extra:.1f}°)"
        self.detail.configure(text="구도 추천   /   "+text)

    def close(self):
        self.stop()
        self.win.destroy()
        self.planner.win.grab_set()
