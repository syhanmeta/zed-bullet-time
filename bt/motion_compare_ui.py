"""Modal comparison inside the offline placement planner."""
import math
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .motion_compare import compare_options, save_summary, front_clearance
from .motion_review import HZ, TYPES, PATHS
from .rig_plan import zoom_lens
from .studio import frame, label, button, WHITE, INK, DARK, LIME, MUTED

GOLD = "#ffbd77"


class CompareWindow:
    def __init__(self, search):
        self.search = search
        p = search.planner
        self.front = p.front
        self.lens = zoom_lens(p.rows,int(p.slider.get())) if p.rows else None
        base,picks,_,_ = search.result
        self.configs = [base.config]+[r.config for r in picks]
        self.timer = self.cancel = self.results = None
        self.win = win = tk.Toplevel(search.win,bg=DARK)
        win.title("Orbit Studio   /   배치별 동선 비교")
        win.transient(search.win)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        top = frame(win,WHITE,padx=16,pady=12)
        top.pack(fill="x")
        label(top,"배치별 동선 비교",14,True,LIME).pack(side="left")
        self.path = ttk.Combobox(top,state="readonly",values=PATHS,width=13)
        self.path.current(0)
        self.path.pack(side="right")
        self.path.bind("<<ComboboxSelected>>",self.start)
        label(top,"10초  ·  모의 입력",10,True,GOLD).pack(side="right",padx=8)
        panel = frame(win,padx=16,pady=12)
        panel.pack(fill="x")
        self.person = ttk.Combobox(panel,state="readonly",values=("두 명 모두","P1","P2"),width=10)
        self.method = ttk.Combobox(panel,state="readonly",values=TYPES,width=12)
        self.person.current(0)
        self.method.current(2)
        for c in (self.person,self.method):
            c.pack(side="left",padx=4)
            c.bind("<<ComboboxSelected>>",self.start)
        delay,speed = p.response or (250,30)
        self.delay,self.speed = tk.StringVar(win,str(delay)),tk.StringVar(win,str(speed))
        for title,var in (("지연 ms",self.delay),("속도 °/s",self.speed)):
            label(panel,title,9).pack(side="left",padx=5)
            ttk.Entry(panel,width=7,textvariable=var).pack(side="left")
            var.trace_add("write",self.invalidate)
        button(panel,"다시 비교",self.start,WHITE,LIME,9,5).pack(side="left",padx=8)
        self.status = label(win,"",10,True,INK)
        self.status.pack(fill="x",padx=18,pady=(2,8))
        self.table = frame(win,WHITE,padx=12,pady=10)
        self.table.pack(fill="x",padx=16)
        self.choice = tk.IntVar(win,0)
        self.detail = label(win,"",10,color=INK)
        self.detail.pack(fill="x",padx=18,pady=8)
        self.diagnosis = label(win,"",9,color=GOLD)
        self.diagnosis.pack(fill="x",padx=18,pady=(0,6))
        label(win,"양쪽 전신이 보인 시점 수  /  31개    ·    초록은 전신, 분홍은 가림·잘림    ·    이동은 현재 설치점과의 거리",
              9,color=MUTED).pack(fill="x",padx=18)
        label(win,"정적 추천 인원과 별개로 키 1.75 m 두 명, 바닥 Y −1.45 m를 사용합니다. 선택 시 3D 미리보기만 변경됩니다.",
              9,color=MUTED).pack(fill="x",padx=18,pady=(4,12))
        footer = frame(win,WHITE,padx=14,pady=8)
        footer.pack(fill="x")
        self.export = button(footer,"비교표 CSV",self.save,DARK,INK)
        self.export.pack(side="left")
        self.open = button(footer,"선택 배치 리허설",self.rehearse,LIME,DARK)
        self.open.pack(side="right")
        button(footer,"돌아가기",self.close,DARK,INK).pack(side="right",padx=6)
        self.start()

    def invalidate(self,*args):
        if self.cancel is not None:
            self.cancel.set()
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        self.results = None
        for child in self.table.winfo_children():
            child.destroy()
        self.open.configure(state="disabled")
        self.export.configure(state="disabled")
        self.status.configure(text="조건을 변경했습니다. 다시 비교를 누르세요.")
        self.detail.configure(text="")
        self.diagnosis.configure(text="")

    def start(self,event=None):
        self.invalidate()
        try:
            delay,speed = float(self.delay.get()),float(self.speed.get())
            if not 0<=delay<=3000 or not .1<=speed<=180:
                raise ValueError()
        except ValueError:
            self.status.configure(text="지연 0~3000 ms, 속도 0.1~180°/s 범위로 입력하세요.")
            return
        opts = self.opts = (self.person.current(),delay,speed,self.method.current())
        mail = self.mail = queue.Queue()
        cancel = self.cancel = threading.Event()
        configs = [dict(cfg,path_index=self.path.current()) for cfg in self.configs]
        args = configs,self.front,self.lens
        self.status.configure(text="같은 동선에서 배치별 시야를 비교하고 있습니다…")
        def work():
            try:
                mail.put(compare_options(*args,*opts,cancel))
            except Exception:
                mail.put(None)
        self.worker = threading.Thread(target=work,daemon=True)
        self.worker.start()
        self.timer = self.win.after(40,self.poll)

    def poll(self):
        self.timer = None
        try:
            results = self.mail.get_nowait()
        except queue.Empty:
            self.timer = self.win.after(40,self.poll)
            return
        if not results:
            self.status.configure(text="계산하지 못했습니다. 배치와 렌즈 설정을 확인하세요.")
            return
        self.results = results
        mode = self.opts[-1]
        for col,title in enumerate(("배치",*TYPES,"최장 누락","이동","10초 동선")):
            self.table.columnconfigure(col,weight=1)
            label(self.table,title,9,True,GOLD if col==mode+1 else MUTED).grid(row=0,column=col,padx=6,pady=5)
        for j,row in enumerate(results,1):
            name = "현재" if not row.index else f"후보 {row.index}"
            tk.Radiobutton(self.table,text=name,variable=self.choice,value=j-1,command=self.select,
                           bg=WHITE,fg=LIME,selectcolor=DARK,activebackground=WHITE,
                           activeforeground=INK).grid(row=j,column=0,sticky="w",pady=5)
            for k,value in enumerate((*row.counts,f"{row.longest:.2f} s",f"{row.travel:.2f} m")):
                label(self.table,str(value),10,k==mode,GOLD if k==mode else INK).grid(row=j,column=k+1)
            strip = tk.Canvas(self.table,width=len(row.flags),height=14,bg=DARK,highlightthickness=0)
            strip.grid(row=j,column=6,padx=5)
            for i,ok in enumerate(row.flags):
                strip.create_line(i,0,i,14,fill="#48b995" if ok else "#c06577")
        self.open.configure(state="normal")
        self.export.configure(state="normal")
        self.choice.set(0)
        top = results[0]
        base = next(r for r in results if r.index==0)
        gain = top.counts[mode]-base.counts[mode]
        self.status.configure(text=f"{TYPES[mode]} 기준    ·    1위 {top.counts[mode]}/{top.total}    ·    현재 대비 {gain:+d}개 시점")
        self.select()

    def select(self):
        row = self.results[self.choice.get()]
        gap = "누락 없음" if row.first_bad is None else f"첫 누락 {row.first_bad/HZ:.2f}초"
        self.detail.configure(text=("X {x:.2f}   Y {y:.2f}   Z {z:.2f} m      팬 {pan:+.2f}°   틸트 {tilt:+.2f}°".format(**row.config)
                                    +"     ·     "+gap))

        distance = front_clearance(row.config,self.front,self.opts[0])
        note = f"누락 횟수 (121회 중)   ZED {row.front_misses}   /   Canon {row.rear_misses}"
        if distance is not None and distance>0:
            note += f"    ·    정면 화각 확보에 약 {math.ceil(distance*100)/100:.2f} m 추가 거리 필요"
        elif row.front_misses:
            note += "    ·    정면 인물 겹침 확인"
        self.diagnosis.configure(text=note)

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.win,defaultextension=".csv",
                                            initialfile="orbit-placements.csv",filetypes=[("CSV","*.csv")])
        if path:
            try:
                save_summary(path,self.results,*self.opts)
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def rehearse(self):
        row = self.results[self.choice.get()]
        selected,delay,speed,mode = self.opts
        s = self.search
        self.close()
        if row.index:
            s.selection.set(row.index-1)
            s.preview()
        else:
            s.close()
        demo = s.planner.rehearse()
        if demo:
            demo.delay.set(str(delay))
            demo.speed.set(str(speed))
            demo.mode.set(selected)
            demo.path.current(row.config["path_index"])
            demo.view.current(mode)
            demo.restart()
            demo.seek(row.first_bad or 0)
        return demo

    def close(self):
        self.invalidate()
        self.win.destroy()
        self.search.win.grab_set()
