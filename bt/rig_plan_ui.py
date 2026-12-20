"""Interactive offline camera layout inside the CR-N300 settings dialog."""
import math
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,ttk

import numpy as np
from PIL import Image,ImageTk

from .canon import angles
from .rig_plan import DEFAULTS,Projection,coverage,model,values,views,zoom_lens
from .rig_quality import load
from .studio import frame,label,button,WHITE,INK,DARK,LIME,MUTED,FONT

COLORS = ("#ff7991","#56d9ff","#ffc06e","#81e7b0")
FILL = np.array([[107,44,65],[24,92,127],[132,82,38],[31,117,92]],dtype=np.uint8)
BG = "#10141e"


class Planner:
    def __init__(self,parent,fields,clip=None,response=None):
        self.response = response
        self.parent,self.fields = parent,fields
        self.mount = ("x","y","z","yaw","tilt_bias")
        self.front = None
        self.rows = []
        self.az,self.el,self.zoom = 32,40,1.
        self.timer = self.drag = self.projection = self.marker = self.baseline = None
        win = self.win = tk.Toplevel(parent,bg=DARK)
        win.title("Orbit Studio  /  3D 카메라 배치")
        win.geometry("1120x730")
        win.minsize(960,655)
        win.transient(parent)
        self.params = {k:tk.StringVar(win,fields[k].get() if k in self.mount else str(v))
                       for k,v in DEFAULTS.items()}
        top = frame(win,WHITE)
        top.pack(fill="x")
        label(top,"ORBIT   /   카메라 배치",14,True,INK).pack(side="left",padx=16,pady=10)
        label(top,"오프라인  ·  모터 제어 없음",9,True,LIME).pack(side="left")
        button(top,"배치 추천",self.search,LIME,DARK,12,5).pack(side="right",padx=10)
        button(top,"동선 리허설",self.rehearse,DARK,"#ffbd77",9,5).pack(side="right")
        for title,az,el in [("평면",0,90),("측면",90,22),("3D",32,40)]:
            button(top,title,lambda a=az,e=el:self.view(a,e),DARK,INK,10,5).pack(side="right",padx=3)
        base = frame(win,WHITE)
        base.pack(side="bottom",fill="x")
        button(base,"설치값만 반영",self.apply,LIME,DARK).pack(side="right",padx=10,pady=7)
        button(base,"취소",self.close,DARK,INK).pack(side="right")
        self.status = label(base,"",9,color=MUTED,wraplength=660)
        self.status.pack(side="left",padx=14)
        side = frame(win,WHITE,padx=14,pady=8)
        side.pack(side="right",fill="y",padx=(1,0),pady=1)
        self.entries = {}
        def row(*pairs):
            bar = frame(side)
            bar.pack(fill="x",pady=2)
            for key,name in pairs:
                label(bar,name,9).pack(side="left",padx=(0,4))
                ent = self.entries[key] = ttk.Entry(bar,textvariable=self.params[key],width=6)
                ent.pack(side="left",padx=(0,6))
        def title(text,color):
            label(side,text,10,True,color).pack(anchor="w",pady=(4,2))
        title("01   분석 영역   /   m",LIME)
        row(("width","폭"),("depth","깊이"),("level","높이 Y"))
        row(("center_x","중심 X"),("center_z","중심 Z"))
        title("02   ZED 2i   /   원점 고정",COLORS[1])
        row(("front","수평 화각 °"))
        self.front_label = label(side,"16:9 가정값",9,color=MUTED)
        self.front_label.pack(anchor="w")
        if clip and len(clip.cameras)==1:
            cam = clip.cameras[0]
            try:
                self.front = model(cam.width,cam.height,cam.fx,cam.fy,cam.cx,cam.cy)
                self.set_fov("front",self.front)
                self.front_label.configure(text="선택한 테이크 · %d × %d"%(cam.width,cam.height))
            except ValueError:
                pass
        title("03   CR-N300   /   설치 위치 m",COLORS[2])
        row(("x","X"),("y","Y"),("z","Z"))
        row(("yaw","팬 0° 방향"),("tilt_bias","틸트 보정 °"))
        title("미리보기   /   °",INK)
        row(("pan","팬"),("tilt","틸트"),("rear","화각"))
        actions = frame(side)
        actions.pack(fill="x",pady=4)
        button(actions,"중앙 조준",self.aim,DARK,INK,9,5).pack(side="left")
        self.lens_btn = button(actions,"렌즈 JSON 선택",self.lenses,DARK,COLORS[2],9,5)
        self.lens_btn.pack(side="left",padx=5)
        self.lens_label = label(side,"16:9 가정값 · 실측 프로필 선택 가능",9,color=MUTED)
        self.lens_label.pack(anchor="w")
        self.slider = tk.Scale(side,from_=0,to=1,orient="horizontal",resolution=1,showvalue=0,
                               state="disabled",bg=WHITE,fg=INK,highlightthickness=0,troughcolor=DARK,
                               length=255,command=lambda _:self.schedule())
        self.slider.pack(fill="x")
        title("04   면적 비교",LIME)
        compare = frame(side)
        compare.pack(fill="x")
        button(compare,"기준 저장",self.remember,DARK,INK,9,4).pack(side="left")
        button(compare,"기준 복원",self.restore,DARK,INK,9,4).pack(side="left",padx=4)
        self.diff = label(side,"현재 배치를 기준으로 비교하세요.",9,color=MUTED)
        self.diff.pack(anchor="w",pady=5)
        label(side,"선택 높이 단면 · 장애물과 깊이 품질 제외",9,color=MUTED).pack(anchor="w")
        pane = frame(win,BG)
        pane.pack(fill="both",expand=True,pady=1)
        stats = frame(pane,BG)
        stats.pack(side="bottom",fill="x",pady=14)
        self.numbers = {}
        for n,title in [(3,"두 카메라 겹침"),(0,"사각지대"),(1,"ZED만"),(2,"Canon만")]:
            block = frame(stats,BG)
            block.pack(side="left",expand=True)
            label(block,"●  "+title,9,True,COLORS[n]).pack(anchor="w")
            num = self.numbers[n] = label(block,"—",16,True)
            num.pack(anchor="w")
        self.canvas = tk.Canvas(pane,bg=BG,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",self.schedule)
        self.canvas.bind("<Button-1>",self.press)
        self.canvas.bind("<B1-Motion>",self.motion)
        self.canvas.bind("<ButtonRelease-1>",self.release)
        self.canvas.bind("<MouseWheel>",self.wheel)
        for var in self.params.values():
            var.trace_add("write",self.schedule)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        self.schedule()

    def rehearse(self):
        from .framing_demo import Rehearsal
        try:
            return Rehearsal(self, self.config())
        except ValueError:
            self.status.configure(text="배치와 분석 영역의 숫자를 확인하세요.", fg=COLORS[0])

    def search(self):
        from .rig_search_ui import Search
        try:
            return Search(self,self.config())
        except ValueError:
            self.status.configure(text="배치와 분석 영역의 숫자를 확인하세요.",fg=COLORS[0])

    def set_fov(self,key,model):
        w,_,fx,_,cx,_ = model
        angle = sum(math.degrees(math.atan(x/fx)) for x in (cx+.5,w-.5-cx))
        self.entries[key].configure(state="disabled")
        self.params[key].set(f"{angle:.2f}")

    def lenses(self):
        if self.rows:
            self.rows = []
            self.last_lens = None
            self.entries["rear"].configure(state="normal")
            self.params["rear"].set("62")
            self.slider.configure(state="disabled")
            self.lens_btn.configure(text="렌즈 JSON 선택")
            self.lens_label.configure(text="16:9 가정값 · 실측 프로필 선택 가능")
            self.baseline = None
            self.schedule()
            return
        files = filedialog.askopenfilenames(parent=self.win,filetypes=[("Lens JSON","*.json")])
        if not files:
            return
        try:
            self.use_profiles([load(Path(f)) for f in files])
        except (ValueError,KeyError,TypeError,OSError,IndexError,OverflowError):
            self.status.configure(text="프로필의 카메라 ID·초점·해상도와 줌 중복을 확인하세요.",fg=COLORS[0])

    def use_profiles(self,rows):
        zs = sorted(r["zoom"] for r in rows)
        zoom_lens(rows,zs[0])
        self.rows = rows
        self.baseline = None
        self.slider.configure(from_=zs[0],to=zs[-1],state="normal" if len(zs)>1 else "disabled")
        self.slider.set(zs[0])
        self.lens_btn.configure(text="렌즈 해제")
        self.schedule()

    def config(self):
        raw = {k:v.get() for k,v in self.params.items()}
        if self.rows:
            raw["rear"] = DEFAULTS["rear"]
        if self.front:
            raw["front"] = DEFAULTS["front"]
        return values(raw)

    def aim(self):
        try:
            c = self.config()
            target = angles(c,(c["center_x"],c["level"],c["center_z"]))
            if not target:
                raise ValueError()
            for key,value in zip(("pan","tilt"),target):
                self.params[key].set(str(value))
        except ValueError:
            self.status.configure(text="중앙 조준 불가 · 위치와 기계적 이동 한계를 확인하세요.",fg=COLORS[0])

    def view(self,az,el):
        self.az,self.el,self.zoom = az,el,1.
        self.schedule()

    def press(self,event):
        if self.marker is not None and np.linalg.norm(self.marker-[event.x,event.y])<22:
            xy = [event.x,event.y]
            try:
                params = self.config()
            except ValueError:
                return
            origin = self.projection.screen([params[k] for k in "xyz"])
            self.drag = ("move",self.projection,origin-xy)
        else:
            self.drag = ("orbit",event.x,event.y,self.az,self.el)

    def motion(self,event):
        if not self.drag:
            return
        if self.drag[0]=="move":
            try:
                x,z = self.drag[1].pick(self.drag[2]+[event.x,event.y],float(self.params["y"].get()))
            except ValueError:
                return
            for key,value in zip(("x","z"),(x,z)):
                self.params[key].set(f"{max(-100,min(100,value)):.2f}")
        else:
            _,x,y,a,e = self.drag
            self.az = a+(event.x-x)*.4
            self.el = min(90,max(12,e+(event.y-y)*.4))
        self.schedule()

    def release(self,event):
        self.drag = None
        self.schedule()

    def wheel(self,event):
        self.zoom = max(.4,min(4,self.zoom*1.12**(1 if event.delta>0 else -1)))
        self.schedule()

    def schedule(self,*_):
        if self.timer is None:
            self.timer = self.win.after(25,self.refresh)

    def refresh(self):
        self.timer = None
        c = self.canvas
        w,h = c.winfo_width(),c.winfo_height()
        if min(w,h)<20:
            return
        c.delete("all")
        self.marker = None
        try:
            cfg = self.config()
            lens = zoom_lens(self.rows,int(self.slider.get())) if self.rows else None
            cameras = views(cfg,self.front,lens)
            if lens:
                fx = cameras[1].intrinsics
                if getattr(self,"last_lens",None)!=fx:
                    self.last_lens = fx
                    self.set_fov("rear",fx)
                self.lens_label.configure(text=f"FreeD Z {lens['zoom']}   ·   "+("보간" if "bracket" in lens else "실측"))
            ids,pct = coverage(cfg,cameras)
        except (ValueError,TypeError,KeyError):
            self.status.configure(text="거리·각도·렌즈 범위를 확인하세요. 올바른 숫자를 입력하세요.",fg=COLORS[0])
            for num in self.numbers.values():
                num.configure(text="—")
            self.diff.configure(text="계산 대기")
            return
        self.status.configure(text="주황색 카메라 드래그로 이동   ·   빈 곳 드래그로 회전   ·   휠로 확대",fg=MUTED)
        for n,num in self.numbers.items():
            num.configure(text=f"{pct[n]:.1f}%")
        if self.baseline:
            old,oldz,oldpct = self.baseline
            same = all(old[key]==cfg[key] for key in ("width","depth","center_x","center_z","level"))
            self.diff.configure(text=(f"겹침 {pct[3]-oldpct[3]:+.1f}%p   사각 {pct[0]-oldpct[0]:+.1f}%p"
                                     if same else "분석 영역이 달라 비교할 수 없습니다."))
        else:
            self.diff.configure(text="현재 배치를 기준으로 비교하세요.")
        center = np.array([cfg["center_x"],cfg["level"],cfg["center_z"]])
        width,depth = cfg["width"],cfg["depth"]
        rect = center+np.array([[-1,0,-1],[1,0,-1],[1,0,1],[-1,0,1]])*[width/2,0,depth/2]
        extent = np.vstack([rect,cameras[0].center,cameras[1].center])
        unit = Projection(center,self.az,self.el,1,(0,0))
        bounds = abs(unit.screen(extent)).max(axis=0)
        scale = min((w-136)/2/max(.1,bounds[0]),(h-108)/2/max(.1,bounds[1]))*self.zoom
        proj = Projection(center,self.az,self.el,max(.1,scale),(w,h))
        if self.drag and self.drag[0]=="move":
            proj = self.drag[1]
        self.projection = proj
        def line(points,color,weight=1,**kw):
            c.create_line(*proj.screen(points).ravel().tolist(),fill=color,width=weight,**kw)
        step = max(1,math.ceil(max(width,depth)/20))
        span = step*14
        for n in range(-14,15):
            for dim in (0,2):
                pts = np.array([center,center])
                pts[:,dim] += n*step
                pts[:,2-dim] += [-span,span]
                line(pts,"#283447" if n==0 else "#1b2332")
        # Project the analysis texture without gaps between adjacent cells.
        n = len(ids)
        basis = np.linalg.inv(proj.matrix[:,[0,2]])*np.array([[n/width],[n/depth]])
        affine = np.column_stack([basis,n/2-basis@proj.mid]).ravel()
        tex = Image.fromarray(FILL[ids]).convert("RGBA")
        transform = getattr(Image,"Transform",Image)
        bitmap = tex.transform((w,h),transform.AFFINE,tuple(affine))
        self.photo = ImageTk.PhotoImage(bitmap,master=self.win)
        c.create_image(0,0,image=self.photo,anchor="nw")
        line(np.vstack([rect,rect[0]]),"#99a7bd",1)
        def tag(point,text,color):
            x,y = point
            item = c.create_text(x,y,text=text,font=(FONT,9,"bold"),fill=color)
            x0,y0,x1,y1 = c.bbox(item)
            box = c.create_rectangle(x0-6,y0-3,x1+6,y1+3,fill=BG,outline="")
            c.tag_lower(box,item)
        # Draw truncated wireframes. The percentage calculation uses full rays.
        for cam,color in zip(cameras,COLORS[1:3]):
            dist = np.linalg.norm(cam.center-center)
            length = min(max(width,depth)*.6,max(.1,dist*.78))
            length = min(length,max(width,depth)*.68/np.linalg.norm(cam.corners(1)-cam.center,axis=1).max())
            corners = cam.corners(length)
            for corner in corners:
                line([cam.center,corner],color)
            line(np.vstack([corners,corners[0]]),color,dash=(4,4))
            line([cam.center,cam.center+cam.axes[2]*length],color,2,arrow=tk.LAST)
        mx,my = proj.mid
        c.create_oval(mx-6,my-6,mx+6,my+6,outline=INK,width=2)
        c.create_line(mx-11,my,mx+11,my,fill=INK)
        c.create_line(mx,my-11,mx,my+11,fill=INK)
        for j,cam in enumerate(cameras):
            xy = proj.screen(cam.center)
            if j:
                self.marker = xy
            x,y = xy
            color = COLORS[j+1]
            c.create_oval(x-12,y-12,x+12,y+12,fill=BG,outline=color,width=2)
            c.create_oval(x-5,y-5,x+5,y+5,fill=color,outline="")
            tag((x,y+(-27 if y<my else 27)),("ZED 2i","CR-N300")[j],color)
        c.create_text(16,18,anchor="w",text=f"Y {cfg['level']:+.2f} m     /     {width*depth:.1f} m²     /     격자 {step} m",
                      font=(FONT,10,"bold"),fill=INK)
        c.create_text(16,h-16,anchor="w",text="화각 경계는 축약 표시   ·   색상은 분석 영역 전체 기준",fill=MUTED,font=(FONT,9))

    def remember(self):
        try:
            cfg = self.config()
            lens = zoom_lens(self.rows,int(self.slider.get())) if self.rows else None
            self.baseline = (cfg,self.slider.get(),coverage(cfg,views(cfg,self.front,lens))[1])
            self.schedule()
        except (ValueError,TypeError,KeyError):
            self.status.configure(text="입력값을 확인하세요.",fg=COLORS[0])

    def restore(self):
        if self.baseline:
            cfg,z,_ = self.baseline
            for key,value in cfg.items():
                if (key=="front" and self.front) or (key=="rear" and self.rows):
                    continue
                self.params[key].set(str(value))
            self.slider.set(z)
            self.schedule()

    def apply(self):
        try:
            cfg = self.config()
        except ValueError:
            self.status.configure(text="입력값을 확인하세요.",fg=COLORS[0])
            return
        for key in self.mount:
            self.fields[key].set(str(cfg[key]))
        self.close()

    def close(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
        self.win.destroy()
        self.parent.grab_set()
