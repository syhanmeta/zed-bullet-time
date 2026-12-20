"""Dedicated offline training workspace."""
from concurrent.futures import ThreadPoolExecutor
import json
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import ImageTk

from .studio import button, frame, label, DARK, WHITE, LIME, INK, MUTED
from .training_review import Review, LABELS, import_media, compare


def open_studio(app):
    win = getattr(app,"training_studio",None)
    if win and win.winfo_exists():
        win.lift()
    else:
        app.training_studio = Workspace(app.root,app.library/"training")


class Workspace(tk.Toplevel):
    def __init__(self, parent, root):
        super().__init__(parent,bg=DARK,padx=16,pady=12)
        self.title("Orbit Studio   /   AI Training Studio")
        self.geometry("1120x710")
        self.root_dir = root
        self.session = self.timer = None
        self.busy = False
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.protocol("WM_DELETE_WINDOW",self.close)
        top = frame(self)
        top.pack(fill="x")
        button(top,"평가 기록",self.history).pack(side="right",padx=3)
        label(top,"AI Training Studio",17,True,LIME).pack(side="left")
        for text,cmd in [("새로고침",self.refresh),("이미지 폴더",lambda:self.add(False)),
                         ("영상 가져오기",lambda:self.add(True))]:
            button(top,text,cmd).pack(side="right",padx=3)
        self.status = label(self,"권한 있는 자료만 사용하세요 · 로컬 저장",10,color=LIME)
        self.status.pack(side="bottom",fill="x",pady=6)
        rail = frame(self,WHITE,padx=12,pady=10)
        rail.pack(side="left",fill="y",pady=10)
        label(rail,"수집 세션",11,True).pack(anchor="w")
        self.sessions = ttk.Combobox(rail,width=31,state="readonly")
        self.sessions.pack(pady=6)
        self.sessions.bind("<<ComboboxSelected>>",lambda e:self.load())
        label(rail,"경기 ID  ·  같은 경기는 같은 값으로",9,color=MUTED).pack(anchor="w")
        self.game = ttk.Entry(rail)
        self.game.pack(fill="x",pady=4)
        button(rail,"경기 ID 저장",lambda:self.edit(None)).pack(fill="x")
        label(rail,"하이라이트  /  정점으로 이동",10,True).pack(anchor="w",pady=(16,4))
        self.events = tk.Listbox(rail,bg=DARK,fg=INK,selectbackground="#625293",
                                relief="flat",font=("Malgun Gothic",10),height=6,exportselection=False)
        self.events.pack(fill="both",expand=True)
        self.events.bind("<<ListboxSelect>>",self.select)
        button(rail,"손상 · 중복 검사",self.audit).pack(fill="x")
        button(rail,"검수본 내보내기",self.export).pack(fill="x",pady=5)
        button(rail,"이 경기로 평가 · 모델 학습 비교",self.train,LIME,DARK).pack(fill="x")
        main = frame(self)
        main.pack(side="left",fill="both",expand=True,padx=(14,0),pady=10)
        self.stats = label(main,"",10,color=INK,justify="left")
        self.stats.pack(fill="x")
        actions = frame(main)
        actions.pack(side="bottom",fill="x")
        label(actions,"현재 정점 등록 / 수정",10,True,LIME).pack(side="left")
        for k,v in LABELS.items():
            button(actions,v,lambda key=k:self.edit(key),padx=8).pack(side="left",padx=2)
        bar = frame(main)
        bar.pack(side="bottom",fill="x",pady=8)
        for text,cmd in [("◀",lambda:self.seek(self.i-1)),("재생 / 정지",self.play),
                         ("▶",lambda:self.seek(self.i+1)),("전후 1초",self.clip)]:
            button(bar,text,lambda f=cmd:self.ready() and f(),padx=9).pack(side="left",padx=2)
        self.info = label(bar,"",9,color=LIME)
        self.info.pack(side="left",padx=6)
        self.position = tk.DoubleVar(self)
        self.scale = ttk.Scale(main,variable=self.position,from_=0,to=1,command=lambda n:self.ready() and self.seek(round(float(n))))
        self.scale.pack(side="bottom",fill="x",pady=5)
        self.screen = tk.Label(main,bg="#050608",fg=MUTED,text="세션을 선택하거나 영상과 사진을 가져오세요")
        self.screen.pack(fill="both",expand=True,pady=8)
        self.refresh()

    def ready(self):
        return self.session is not None and not self.busy

    def close(self):
        self.stop()
        if self.busy:
            self.status.configure(text="처리 완료 후 닫아 주세요")
            return
        self.pool.shutdown(wait=False)
        self.destroy()

    def run(self,task,done):
        if self.busy:
            return
        self.stop()
        self.busy = True
        self.sessions.configure(state="disabled")
        self.status.configure(text="처리 중 …")
        result = self.pool.submit(task)

        def poll():
            if not result.done():
                self.after(60,poll)
                return
            self.busy = False
            self.sessions.configure(state="readonly")
            self.status.configure(text="")
            try:
                done(result.result())
            except Exception as exc:
                self.status.configure(text="확인 필요 · "+str(exc))
        poll()

    def add(self,video):
        if self.busy:
            return
        path = (filedialog.askopenfilename if video else filedialog.askdirectory)(parent=self)
        if not path:
            return
        start = simpledialog.askinteger("5fps · 최대 5분","시작 초",parent=self,minvalue=0,initialvalue=0) if video else 0
        if start is not None:
            from pathlib import Path
            self.run(lambda:import_media(self.root_dir,Path(path),start),self.refresh)

    def refresh(self,folder=None):
        if self.busy:
            return
        names = sorted((p.parent.name for p in self.root_dir.glob("*/samples.jsonl")),reverse=True)
        self.sessions.configure(values=names)
        if names:
            self.sessions.set(folder.name if folder else self.sessions.get() if self.sessions.get() in names else names[0])
            self.load()

    def load(self):
        path = self.root_dir/self.sessions.get()
        self.session = None
        self.events.delete(0,"end")
        self.screen.configure(image="",text="종료된 세션을 선택하세요")
        self.game.delete(0,"end")
        self.stats.configure(text="")
        self.info.configure(text="")
        self.run(lambda:Review(path),self.show)

    def show(self,session):
        self.session = session
        self.game.insert(0,session.data["game"])
        self.scale.configure(to=len(session.rows)-1)
        self.list_events()
        self.status.configure(text=session.header.get("source",session.folder.name)+"  ·  "+str(session.end.get("reason") or ""))
        self.update_idletasks()
        self.seek(0)

    def list_events(self):
        s = self.session
        self.stats.configure(text=s.quality())
        self.events.delete(0,"end")
        self.indices = sorted(s.labels)
        for i in self.indices:
            original = "/".join(r["event"]["kind"] for r in s.original.get(i,[]))
            self.events.insert("end","%7.2fs   %s → %s"%(s.times[i]-s.times[0],original or "수동",LABELS[s.labels[i]]))

    def select(self,event=None):
        if self.ready() and self.events.curselection():
            self.seek(self.indices[self.events.curselection()[0]])

    def seek(self,i):
        self.stop()
        s = self.session
        self.i = i = max(0,min(i,len(s.rows)-1))
        self.position.set(i)
        self.info.configure(text="#%d   %.2fs   %s   %s"%(s.rows[i]["seq"],s.times[i]-s.times[0],
                            LABELS.get(s.labels.get(i),"—"),s.rows[i].get("source","")))
        try:
            im = s.image(i)
            im.thumbnail((max(300,self.screen.winfo_width()),max(180,self.screen.winfo_height())))
            self.photo = ImageTk.PhotoImage(im,master=self)
            self.screen.configure(image=self.photo,text="")
        except OSError as exc:
            self.screen.configure(image="",text=str(exc))

    def stop(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def advance(self,i,end,peak=None):
        self.seek(i)
        if i+1<end:
            delay = self.session.times[i+1]-self.session.times[i]
            self.timer = self.after(max(15,min(1000,round(delay*1000))),self.advance,i+1,end,peak)
        elif peak is not None:
            self.timer = self.after(200,self.seek,peak)

    def play(self):
        if self.timer is not None:
            self.stop()
        else:
            end = len(self.session.rows)
            self.advance(self.i if self.i+1<end else 0,end)

    def clip(self):
        self.advance(*self.session.bounds(self.i),peak=self.i)

    def edit(self,key):
        if self.ready():
            self.stop()
            try:
                self.session.edit(self.game.get(),self.i if key else None,key)
            except (ValueError,OSError) as exc:
                self.status.configure(text=str(exc))
                return
            self.list_events()
            self.seek(self.i)
            self.status.configure(text="저장 완료 · "+str(self.session.path))

    def audit(self):
        if self.ready():
            self.run(self.session.audit,lambda msg:self.status.configure(text=msg))

    def export(self):
        if self.ready():
            self.run(self.session.export,lambda n:self.status.configure(
                text="%d건 · %s"%(n,self.session.folder/"studio-confirmed.jsonl")))

    def train(self):
        if self.ready():
            game = self.session.data["game"]
            if self.session.raw is None or game != self.game.get().strip():
                self.status.configure(text="평가 경기 ID를 먼저 저장하세요")
                return
            if not messagebox.askokcancel("경기 분리 확인",game+" 평가 · 다른 경기의 Studio 저장 세션 학습\n같은 경기의 ID를 모두 저장했나요?",parent=self):
                return
            self.run(lambda:compare(self.root_dir,game),lambda r:self.status.configure(
                text="정점 분류  ·  학습 %d / 평가 %d  ·  평균 중심 %.1f%%   최근접 %.1f%%  ·  training/run-*"%
                (r["train"],r["test"],100*r["scores"]["centroid"],100*r["scores"]["1NN"])))

    def history(self):
        from tkinter.scrolledtext import ScrolledText
        report = tk.Toplevel(self,bg=DARK)
        report.title("정점 분류 평가 기록  /  실제 → 예측")
        box = ScrolledText(report,bg=DARK,fg=INK,font=("Malgun Gothic",11),width=72,height=24,padx=16,pady=12)
        box.pack(fill="both",expand=True)
        paths = sorted(self.root_dir.glob("run-*/metrics.json"),key=lambda p:p.stat().st_mtime,reverse=True)
        if not paths:
            box.insert("end","아직 평가 기록이 없습니다.")
        for path in paths:
            try:
                r = json.loads(path.read_text(encoding="utf8"))
                stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                box.insert("end","%s    %s    %s\n학습 %d장  /  평가 %d장\n"%(
                    stamp,path.parent.name,r["game"],r["train"],r["test"]))
                for model,score in r["scores"].items():
                    box.insert("end","%s    %.1f%%\n"%(model,score*100))
                    for pair,n in r["confusion"][model].items():
                        box.insert("end","    %s    %d\n"%(pair,n))
                box.insert("end","\n")
            except (OSError,ValueError,KeyError,TypeError,AttributeError):
                box.insert("end","읽기 실패 · "+str(path)+"\n")
        box.configure(state="disabled")
        return report
