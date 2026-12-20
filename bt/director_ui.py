"""Live Director side panel for Orbit Studio."""
from collections import deque
from queue import Empty
import time
import tkinter as tk
from tkinter import ttk

from .director import Analyst, PRESETS
from .director_worker import Detector
from .studio import frame, label, button, DARK, WHITE, MUTED, LIME

KINDS = {"shot":"슛","block":"블록","jump":"점프", "dunk":"덩크", "spike":"스파이크", "manual":"수동"}


class Director:
    def __init__(self, monitor):
        self.monitor, self.app = monitor,monitor.app
        self.worker = self.rim = self.packet = self.start = None
        self.suggestions = deque(maxlen=6)
        self.requested = deque(maxlen=16)
        self.tracks, self.ball, self.updated = [],None,0
        self.training = self.last_training = None
        self.observation = {}
        panel = frame(monitor.window, WHITE, padx=14,pady=12)
        panel.pack(side="right",fill="y",padx=6,pady=4)
        label(panel,"LIVE DIRECTOR",14,True,LIME).pack(fill="x")
        label(panel,"01   경기 분석  ·  CAM 01",9,True,MUTED).pack(fill="x",pady=(12,5))

        def combo(values):
            c = ttk.Combobox(panel,state="readonly",values=values,width=28)
            c.current(0)
            c.pack(fill="x",pady=2)
            c.bind("<<ComboboxSelected>>",self.reset)
            return c

        self.mode = combo(("AI Assist  ·  후보 승인","Manual  ·  수동","Auto  ·  자동 저장"))
        self.sport = combo(("농구  /  림 지정","배구  /  스파이크","댄스  /  점프"))
        self.court = tk.BooleanVar(master=panel)
        tk.Checkbutton(panel,text="농구  ·  분할 분석 + 공 추적 (실험)",variable=self.court,
                       bg=WHITE,fg=LIME,selectcolor=DARK,command=self.reset).pack(anchor="w")
        self.info = label(panel,"모델 준비 중",9,color=LIME)
        self.info.pack(fill="x",pady=(6,2))
        self.hint = label(panel,"첫 화면에서 림을 가로로 드래그",9,color=MUTED)
        self.hint.pack(fill="x")
        label(panel,"02   하이라이트 후보",9,True,MUTED).pack(fill="x",pady=(14,5))
        self.list = tk.Listbox(panel,height=5,bg=DARK,fg=LIME,selectbackground="#544f75",
                               selectforeground="white",borderwidth=0,highlightthickness=0,
                               font=("Malgun Gothic",10),exportselection=False)
        self.list.pack(fill="x")
        review = frame(panel,WHITE)
        review.pack(fill="x",pady=4)
        button(review,"선택한 순간 저장",self.approve,LIME,DARK,padx=6).pack(side="left",fill="x",expand=True)
        from .training_ui import open_panel
        self.training_button = button(review,"학습 수집",lambda:open_panel(self),DARK,LIME,padx=6)
        self.training_button.pack(side="right",padx=(4,0))
        label(panel,"03   저장할 때 실행",9,True,MUTED).pack(fill="x",pady=(10,4))
        from .camera_profiles import DUAL,SINGLE,MULTI,LABELS,outputs
        profile = DUAL if self.app.canon_config else MULTI if self.app.rig.get() else SINGLE
        self.modes = outputs(profile,getattr(self.app,"live_body",False),live=True)
        self.output = combo(tuple(LABELS[m] for m in self.modes))
        self.output.unbind("<<ComboboxSelected>>")
        self.output.current(0 if self.app.ui.auto.get() else self.modes.index("save"))
        self.jobs = label(panel,"대기 없음",9,color=MUTED,wraplength=235)
        self.jobs.pack(fill="x",pady=6)
        self.last_clip = button(panel,"최근 MP4 재생  ↗",self.play,LIME,DARK)
        self.last_clip.pack(fill="x",pady=(0,5))
        self.last_clip.configure(state="normal" if self.app.last_clip else "disabled")
        row = frame(panel)
        row.pack(fill="x")
        for protocol in ("Spout","NDI"):
            button(row,protocol+" 송출",lambda p=protocol:self.app.broadcast(p),DARK,LIME).pack(
                side="left",expand=True,fill="x")
        label(panel,"완료된 MP4 선택 후 1회 송출",9,color=MUTED).pack(fill="x")
        self.reset()
        self.event_timer = monitor.window.after(20,self.check_events)
        monitor.window.bind("<Destroy>",self.stop_events,add="+")

    def stop_events(self,event):
        if event.widget is self.monitor.window:
            self.monitor.window.after_cancel(self.event_timer)
            self.stop_training()

    def stop_training(self):
        if self.training:
            self.last_training = self.training
            self.training = None
            self.last_training.close()

    def check_events(self):
        # Events are uncommon and have their own FIFO. Don't wait for the
        # next 80 ms preview poll or run any model work on the Tk thread.
        if getattr(self,"training",None) and (self.training.error or self.training.reason):
            self.training_button.configure(text="수집 오류" if self.training.error else "학습 수집")
            self.app.append("학습 데이터 수집 중단 · "+(self.training.error or self.training.reason))
            self.stop_training()
        if self.packet and self.worker and hasattr(self.worker,"events"):
            self.drain_events()
        self.event_timer = self.monitor.window.after(20,self.check_events)

    def drain_events(self):
        while True:
            try:
                t,event = self.worker.events.get_nowait()
            except Empty:
                return
            if t>=self.since:
                self.suggest(event)

    def play(self):
        import webbrowser
        if self.app.last_clip and self.app.last_clip.is_file():
            webbrowser.open(self.app.last_clip.resolve().as_uri())

    def reset(self,*args):
        if getattr(self.monitor,"tracking",None):
            self.monitor.tracking.clear()
        if getattr(self.monitor, "guide", None):
            self.monitor.guide.reset()
        self.updated = 0
        self.observation = {}
        self.detected_seq = -1
        self.suggestions.clear()
        self.list.delete(0,"end")
        self.analyst = Analyst(tuple(PRESETS)[self.sport.current()],self.rim)
        self.since = time.monotonic()
        self.tracks,self.ball = [],None
        court = self.court.get() and self.sport.current()==0
        if self.worker and getattr(self.worker,"court",False)!=court:
            self.close()
        if self.mode.current()==1:
            self.close()
            self.info.configure(text="수동 저장  ·  F8")
        elif not self.worker:
            try:
                self.worker = Detector(court=True) if court else Detector()
                self.info.configure(text="모델 준비 중")
            except OSError:
                self.info.configure(text="분석 환경 없음  ·  F8 사용 가능")
        if getattr(self.app,"live_proc",None):
            self.app.signal("analysis on\n" if self.worker else "analysis off\n")
        if self.worker and hasattr(self.worker,"analyst"):
            self.worker.analyst = self.analyst
        self.hint.configure(text=("림 지정 완료" if self.rim else "CAM 01에서 림을 가로로 드래그")
                            if self.sport.current()==0 else "고정된 카메라를 사용하세요")

    def close(self):
        if self.worker:
            self.worker.close()
            self.worker = None

    def approve(self):
        if self.list.curselection():
            self.mark(self.suggestions[self.list.curselection()[0]],operator=True)

    def mark(self,event=None,operator=False):
        operator = operator or event is None
        if not self.packet or not self.app.replay:
            return
        p = self.packet
        output = self.modes[self.output.current()]
        if output in ("hybrid","dual-ue") and not self.app.canon_config:
            self.monitor.message.configure(text="CR-N300 설정 후 LIVE를 시작하세요.")
            return
        if output=="pose" and not self.app.live_body:
            self.monitor.message.configure(text="촬영 설정에서 관절 추적을 켜고 LIVE를 다시 시작하세요.")
            return
        if output=="orbit" and len(p["views"])<2:
            self.monitor.message.configure(text="360°는 멀티캠이 필요합니다. 다른 출력을 선택하세요.")
            return
        if output=="rig" and len(p["views"])!=1:
            self.monitor.message.configure(text="AI 리그는 단일 카메라 전용입니다.")
            return
        if not event and self.mode.current()==0 and self.suggestions:
            last = self.suggestions[0]
            if time.monotonic()-last["time"] < 2.5 and last["seq"]>p["seq"]-p["filled"]:
                event = last
        seq,kind = (event["seq"],event["kind"]) if event else (0,"manual")
        if event and seq<=p["seq"]-p["filled"]:
            self.monitor.message.configure(text="후보가 버퍼에서 만료되었습니다.")
            return
        if seq and seq in self.requested:
            self.monitor.message.configure(text="이미 요청한 후보입니다.")
            return
        if seq:
            self.requested.append(seq)
        line = "mark %d %s %s %s"%(seq,output,kind,self.analyst.sport)
        if event:
            line += " " + " ".join("%.6f"%v for v in event["box"])
            if "importance" in event:
                line += " %d %d"%(event["importance"],event["framing"])
        self.app.signal(line+"\n")
        if self.training:
            action = "operator_request" if operator else "auto_request"
            self.training.note(action if event else "manual",event or dict(
                seq=p["seq"],time=p["clock"],kind="manual"),self.analyst.sport)

    def calibrate(self,e):
        if self.start is None or self.sport.current()!=0:
            return
        x,y,w,h = self.bounds
        a,b = self.start
        self.start = None
        if not (x<=min(a,e.x)<max(a,e.x)<=x+w and y<=min(b,e.y)<=max(b,e.y)<=y+h):
            return
        if 8<=abs(e.x-a)<=w*.5:
            self.rim = (((e.x+a)/2-x)/w,((e.y+b)/2-y)/h,abs(e.x-a)/w)
            self.reset()

    def show(self,p,c):
        if not self.packet:
            c.bind("<Button-1>",lambda e:setattr(self,"start",(e.x,e.y)))
            c.bind("<ButtonRelease-1>",self.calibrate)
        self.packet = p
        if self.training and (not self.worker or not getattr(self.app,"live_proc",None)):
            self.training.frame(p)
        w,h = c.photo.width(),c.photo.height()
        x,y = (c.winfo_width()-w)/2,(c.winfo_height()-h)/2
        self.bounds = (x,y,w,h)
        if self.worker:
            if not getattr(self.app,"live_proc",None):
                self.worker.submit(p)
        self.drain()
        if self.rim and self.sport.current()==0:
            a,b,r = self.rim
            c.create_oval(x+(a-r/2)*w,y+b*h-4,x+(a+r/2)*w,y+b*h+4,outline="#ff9868",width=3)
        if p["clock"]-self.updated<.45:
            for key,title,color in (("predicted","공 예측","#53cfee"),("hoop","골대 추정","#d0a5ff")):
                from .court import visible_prediction
                pos = (visible_prediction(self.observation,p["clock"]) if key=="predicted"
                       else self.observation.get(key))
                if pos and not (key=="hoop" and self.rim):
                    u,v = x+pos[0]*w,y+pos[1]*h
                    c.create_oval(u-10,v-10,u+10,v+10,dash=(4,3),outline=color,width=2)
                    c.create_text(u,v-12,text=title,fill=color,anchor="s")
            for ident,box in self.tracks+([("BALL",self.ball)] if self.ball else []):
                a,b,r,d = box[:4]
                color = "#ffb685" if ident=="BALL" else "#77ecbe"
                c.create_rectangle(x+a*w,y+b*h,x+r*w,y+d*h,outline=color,width=2)
                c.create_text(x+a*w,y+b*h,text=str(ident),fill=color,anchor="sw")
        self.jobs.configure(text="대기 %d건   %s"%(len(self.app.auto_queue),self.app.status.get()))

    def drain(self):
        p = self.packet
        if p and self.worker:
            if hasattr(self.worker,"events"):
                self.drain_events()
            while self.worker:
                try:
                    result = self.worker.results.get_nowait()
                except Empty:
                    break
                if result is None:
                    self.close()
                    if getattr(self.app,"live_proc",None):
                        self.app.signal("analysis off\n")
                    self.info.configure(text="모델 실행 실패  ·  F8 사용 가능")
                    break
                seq,t,row = result
                if t<self.since:
                    continue
                result = row if isinstance(row,tuple) else self.analyst.update(seq,t,**row)
                tracks,ball,event = result[:3]
                if p["clock"]-t>.75 and not event:
                    continue
                self.observation = result[3] if len(result)>3 else {}
                self.tracks,self.ball = tracks,ball
                self.detected_seq = seq
                self.updated = t
                status = "사람 %d    공 %s    지연 %.0f ms"%(
                    len(self.tracks),"감지" if self.ball else "예측" if self.observation.get("predicted") else "—",(time.monotonic()-t)*1000)
                if hasattr(self.worker,"performance"):
                    hz,p95,replaced = self.worker.performance()
                    status += "\n분석 %.1f Hz · P95 %.0f ms · 교체 %d"%(hz,p95,replaced)
                self.info.configure(text=status)
                if event:
                    self.suggest(event)

    def suggest(self,event):
        if self.training:
            self.training.note("candidate",event,self.analyst.sport)
        self.suggestions.appendleft(event)
        self.list.insert(0," #%d  %s  중요 %d · 구도 %d"%(event["seq"],KINDS[event["kind"]],event["importance"],event["framing"]))
        self.list.delete(6,"end")
        if not self.list.curselection():
            self.list.selection_set(0)
        if self.mode.current()==2 and self.app.replay:
            if getattr(self.worker,"court",False) and event["kind"]=="jump":
                self.monitor.message.configure(text="농구 분할 분석 · 일반 점프는 후보 승인 후 저장합니다.")
                return
            self.mark(event)
