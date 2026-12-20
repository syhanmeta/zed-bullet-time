"""Local planning only. No connection to the camera control channel."""
import queue
import threading
import tkinter as tk
from tkinter import ttk

import numpy as np

from .rig_plan import zoom_lens
from .rig_search import GOALS,recommend
from .studio import DARK,WHITE,INK,LIME,MUTED,FONT,frame,label,button


def suggested_ranges(cfg):
    x,w = cfg["center_x"],cfg["width"]/2
    back = cfg["center_z"]-cfg["depth"]/2
    return (max(-100,x-w),min(100,x+w),cfg["y"],min(50,cfg["y"]+1.5),
            max(-100,back-4),min(100,back-.5))


class Search:
    def __init__(self,planner,cfg):
        self.planner,self.cfg = planner,cfg
        self.result = self.worker = None
        self.timer = None
        self.cancel = threading.Event()
        self.mail = queue.Queue()
        self.win = win = tk.Toplevel(planner.win,bg=DARK)
        win.title("Orbit Studio   /   카메라 위치 추천")
        win.transient(planner.win)
        win.resizable(False,False)
        head = frame(win,WHITE,padx=18,pady=12)
        head.pack(fill="x")
        label(head,"배치 추천",15,True).pack(side="left")
        label(head,"고정 ZED   /   CR-N300   •   모터 제어 없음",9,True,LIME).pack(side="right")
        body = frame(win,padx=16,pady=12)
        body.pack()
        side = frame(body,WHITE,padx=14,pady=10)
        side.pack(side="left",fill="y")
        def title(text):
            label(side,text,10,True,LIME).pack(anchor="w",pady=5)
        title("01    촬영 목적")
        opts = getattr(planner,"options",None)
        self.goal = ttk.Combobox(side,state="readonly",values=list(GOALS),width=23)
        self.goal.set(opts[0] if opts else "3D 재구성")
        self.goal.pack(fill="x")
        title("02    출연자")
        self.params = []
        def entry(row,default):
            var = tk.StringVar(win,str(default))
            self.params.append(var)
            ttk.Entry(row,textvariable=var,width=7).pack(side="left",padx=3)
        defaults = opts[1] if opts else [4,-1.45,1.75,*suggested_ranges(cfg)]
        for i,name in enumerate(("인원  /  명","바닥 Y  /  m","키  /  m")):
            row = frame(side)
            row.pack(fill="x",pady=2)
            label(row,name,9,width=13).pack(side="left")
            entry(row,defaults[i])
        title("03    설치 가능 범위  /  m")
        for i,k in enumerate("XYZ"):
            row = frame(side)
            row.pack(fill="x",pady=2)
            label(row,k,10,True,width=3).pack(side="left")
            entry(row,defaults[3+2*i])
            label(row,"–",10).pack(side="left")
            entry(row,defaults[4+2*i])
        self.fixed = tk.BooleanVar(win,opts[2] if opts else False)
        tk.Checkbutton(side,text="현재 위치 고정 · 각도만 탐색",variable=self.fixed,
                       bg=WHITE,fg=INK,selectcolor=DARK,activebackground=WHITE,
                       activeforeground=LIME).pack(anchor="w",pady=7)
        self.run = button(side,"추천 계산",self.start,LIME,DARK)
        self.run.pack(fill="x",pady=4)
        right = frame(body,padx=12)
        right.pack(side="left",fill="y")
        self.map = tk.Canvas(right,width=536,height=193,highlightthickness=0,bg="#10141e")
        self.map.pack()
        self.table = frame(right)
        self.table.pack(fill="x",pady=7)
        self.status = label(right,"",9,color=MUTED,wraplength=530)
        self.status.pack(anchor="w")
        self.detail = label(right,"",9,color=INK,wraplength=530)
        self.detail.pack(anchor="w",pady=3)
        foot = frame(win,WHITE,padx=16,pady=8)
        foot.pack(fill="x")
        self.use = button(foot,"선택안 미리보기",self.preview,LIME,DARK)
        self.use.pack(side="right")
        button(foot,"취소",self.close,DARK,INK).pack(side="right",padx=6)
        self.compare_btn = button(foot,"동선 비교",self.compare,DARK,"#ffbd77")
        self.compare_btn.pack(side="right",padx=4)
        label(foot,"발·몸통·머리 3개 높이 평균   /   회색은 현재 위치",9,color=MUTED).pack(side="left")
        self.selection = tk.IntVar(win,0)
        for var in self.params+[self.fixed]:
            var.trace_add("write",self.invalidate)
        self.goal.bind("<<ComboboxSelected>>",self.invalidate)
        self.revision = 0
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        self.start()

    def invalidate(self,*args):
        self.revision += 1
        self.result = None
        self.use.configure(state="disabled")
        self.compare_btn.configure(state="disabled")
        self.detail.configure(text="")
        self.status.configure(text="입력한 조건으로 다시 계산하세요.",fg=MUTED)
        for child in self.table.winfo_children():
            child.destroy()
        self.map.delete("all")

    def start(self):
        if self.timer is not None:
            return
        self.invalidate()
        p = self.planner
        try:
            lens = zoom_lens(p.rows,int(p.slider.get())) if p.rows else None
            raw = [v.get() for v in self.params]
            count = int(raw[0])
            floor,height = map(float,raw[1:3])
            bounds = ([[self.cfg[k]]*2 for k in "xyz"] if self.fixed.get() else
                      np.array(raw[3:],float).reshape(3,2))
        except (ValueError,TypeError,OverflowError,KeyError):
            self.status.configure(text="인원은 정수로, 거리와 높이는 숫자로 입력하세요.",fg="#ff94a7")
            return
        goal,rev = self.goal.get(),self.revision
        self.current_options = (goal,raw,self.fixed.get())
        self.run.configure(state="disabled")
        self.status.configure(text="후보를 탐색하고 가림을 계산하고 있습니다…")
        cfg,front,cancel,mail = self.cfg,p.front,self.cancel,self.mail
        def compute():
            try:
                result = recommend(cfg,bounds,count,floor,height,goal,front,lens,cancel)
            except ValueError as exc:
                result = str(exc)
            except Exception:
                result = "계산할 수 없습니다. 렌즈와 설치 범위를 확인하세요."
            mail.put((rev,result))
        self.worker = threading.Thread(target=compute,daemon=True)
        self.worker.start()
        self.timer = self.win.after(40,self.poll)

    def poll(self):
        self.timer = None
        try:
            rev,result = self.mail.get_nowait()
        except queue.Empty:
            self.timer = self.win.after(40,self.poll)
            return
        self.run.configure(state="normal")
        if rev!=self.revision or result is None:
            return
        if isinstance(result,str):
            self.status.configure(text=result,fg="#ff94a7")
            return
        self.result = result
        base,picks,n,feet = result
        for j,title in enumerate(("배치","점수","사각","겹침","전신","양쪽 전신","화면 높이")):
            label(self.table,title,9,True,MUTED).grid(row=0,column=j,pady=3)
            self.table.columnconfigure(j,weight=1)
        for i,r in enumerate([base]+picks):
            if i:
                tk.Radiobutton(self.table,text=f"후보 {i}",variable=self.selection,value=i-1,
                    command=self.choose,bg=DARK,fg=LIME,selectcolor=WHITE,activebackground=DARK,
                    activeforeground=INK).grid(row=i+1,column=0)
            else:
                label(self.table,"현재",9,True).grid(row=1,column=0)
            for j,text in enumerate([f"{r.score:.1f}",f"{r.blind:.1f}%",f"{r.overlap:.1f}%",
                                     f"{r.full}/{len(feet)}",f"{r.dual}/{len(feet)}",f"{r.size:.1f}%"],1):
                label(self.table,text,9,i==1,LIME if i==1 else INK).grid(row=i+1,column=j,pady=3)
        self.status.configure(text=f"{n}개 후보  ·  전신은 한 대 이상에서 보이는 인원, 화면 높이는 Canon 기준입니다.")
        self.selection.set(0)
        self.use.configure(state="normal")
        self.compare_btn.configure(state="normal")
        self.choose()

    def choose(self):
        if not self.result:
            return
        base,picks,n,feet = self.result
        r = picks[self.selection.get()]
        cfg = r.config
        delta = r.score-base.score
        self.detail.configure(text=("X {x:.2f}    Y {y:.2f}    Z {z:.2f} m     팬 {pan:+.2f}°    틸트 {tilt:+.2f}°".format(**cfg)
            +f"\n현재 대비 {delta:+.1f}점   ·   "+("점수 개선 없음" if delta<.05 else "고정된 인물 배치 기준 · 현장 확인 필요")))
        self.draw(cfg,feet)

    def draw(self,cfg,feet):
        canvas = self.map
        canvas.delete("all")
        center = np.array([cfg["center_x"],cfg["center_z"]])
        half = np.array([cfg["width"],cfg["depth"]])/2
        points = np.array([[0,0],[cfg["x"],cfg["z"]],[self.cfg["x"],self.cfg["z"]],center-half,center+half])
        scale = min(np.array([405,128])/np.maximum(np.ptp(points,axis=0),.1))
        def xy(a):
            return (a-(points.min(0)+points.max(0))/2)*scale+[268,97]
        canvas.create_rectangle(*xy(center-half),*xy(center+half),fill="#183343",outline="#478598")
        for pt in feet:
            x,y = xy(pt[[0,2]])
            canvas.create_oval(x-3,y-3,x+3,y+3,fill="#81e7b0",outline="")
        for i,color,name in [(2,"#808a9a",""),(0,"#56d9ff","ZED"),(1,"#ffc06e","CR-N300")]:
            x,y = xy(points[i])
            if i==1:
                a = np.radians(cfg["yaw"]+cfg["pan"])
                end = xy(points[i]+np.array([np.sin(a),-np.cos(a)])*np.linalg.norm(points[i]-center))
                canvas.create_line(x,y,*end,fill=color,arrow=tk.LAST,dash=(5,3))
            canvas.create_oval(x-6,y-6,x+6,y+6,fill=color,outline="")
            canvas.create_text(x+12,y,text=name,anchor="w",fill=color,font=(FONT,9,"bold"))

    def compare(self):
        if self.result:
            from .motion_compare_ui import CompareWindow
            return CompareWindow(self)

    def preview(self):
        if not self.result:
            return
        p = self.planner
        r = self.result[1][self.selection.get()]
        p.remember()
        p.options = self.current_options
        for k in ("x","y","z","pan","tilt"):
            p.params[k].set(str(r.config[k]))
        p.view(32,40)
        self.close()

    def close(self):
        self.cancel.set()
        if self.timer is not None:
            self.win.after_cancel(self.timer)
        self.win.destroy()
        self.planner.win.grab_set()
