"""Local, passive FreeD diagnostics for Live Director."""
from tkinter import filedialog, messagebox
import tkinter as tk
import time

from .ptz_feedback import Log
from .studio import frame, label, button, DARK, WHITE, INK, LIME, MUTED

PINK = "#ffa0a0"
BLUE = "#65d3ff"
GOLD = "#ffc06e"
MESSAGES = {
    "waiting":"FreeD D1 수신 대기",
    "off":"CR-N300 설정에서 FreeD 포트와 제어 주소를 확인하세요.",
    "bind error":"UDP 포트를 열지 못했습니다. 다른 수신 프로그램을 확인하세요.",
    "stale":"수신 지연   ·   현재 각도 보류",
    "idle":"수신 중   ·   비교할 각도 명령 없음",
    "pending":"명령 후 첫 움직임 대기",
    "following":"연속 추적   ·   가장 최근에 전송한 각도와 비교",
    "moving":"이동 확인   ·   목표 도달 대기",
    "baseline":"이동 직전 정지 구간 부족   ·   응답 시간 제외",
    "small":"이동량 2° 미만   ·   응답 시간 제외",
    "gap":"FreeD 수신 간격 또는 ID 변경   ·   응답 시간 제외",
    "reverse":"반대 방향 움직임   ·   팬·틸트 부호 확인",
    "undersampled":"한 수신 구간 안에 이동 완료   ·   속도 계산 보류",
    "settled":"도달 확인   ·   0.5° 이내로 0.2초 유지",
    "timeout":"10초 이내 도달 미확인   ·   영상과 각도 설정 확인",
    "drift":"도달 후 다시 이탈   ·   영상 확인",
}


class Feedback:
    def __init__(self,parent,app):
        self.parent,self.app = parent,app
        from .pose_sync_ui import PosePanel
        self.pose = PosePanel(parent,app)
        self.log = Log()
        self.win = self.timer = self.result = None

    def open(self):
        if self.win is not None:
            self.win.lift()
            return
        self.win = win = tk.Toplevel(self.parent,bg=DARK)
        win.title("Orbit Studio   /   FreeD 진단")
        win.protocol("WM_DELETE_WINDOW",self.close)
        top = frame(win,WHITE,padx=14,pady=10)
        top.pack(fill="x")
        label(top,"FreeD   /   구동 진단",13,True,LIME).pack(side="left")
        button(top,"영상 정렬",self.pose.open,DARK,GOLD,10,5).pack(side="left",padx=8)
        button(top,"CSV 저장",self.save,DARK,LIME,10,5).pack(side="right")
        button(top,"기록 초기화",self.clear,DARK,INK,10,5).pack(side="right",padx=6)
        self.status = label(win,"",11,True,INK)
        self.status.pack(fill="x",padx=16,pady=(12,4))
        self.summary = label(win,"",9,color=MUTED)
        self.summary.pack(fill="x",padx=16)
        grid = frame(win,WHITE,padx=10,pady=9)
        grid.pack(fill="x",padx=16,pady=10)
        self.cells = {}
        for j,title in enumerate(("축","전송 명령","FreeD 수신","수신 − 명령")):
            grid.columnconfigure(j,weight=1)
            label(grid,title,9,True,MUTED).grid(row=0,column=j,pady=3)
        for i,(key,title,color) in enumerate((("pan","팬",BLUE),("tilt","틸트",GOLD)),1):
            label(grid,title,11,True,color).grid(row=i,column=0)
            for j,k in enumerate(("target_"+key,key,key+"_error"),1):
                cell = label(grid,"—",11,True,color,width=12)
                cell.grid(row=i,column=j,pady=4)
                self.cells[k] = cell
        self.graph = tk.Canvas(win,bg="#111824",width=580,height=142,highlightthickness=0)
        self.graph.pack(padx=16)
        self.metrics = label(win,"",10,True,INK)
        self.metrics.pack(fill="x",padx=16,pady=9)
        bottom = frame(win)
        bottom.pack(fill="x",padx=14,pady=(0,12))
        label(bottom,"수동 이동 시 PC 수신 시각 기준   ·   실제 영상 지연과 다를 수 있음",9,color=MUTED).pack(side="left")
        self.use = button(bottom,"리허설에 사용",self.use_result,WHITE,LIME,9,5)
        self.use.pack(side="right")
        self.refresh()

    def close(self):
        self.pose.close()
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        if self.win is not None:
            self.win.destroy()
            self.win = None

    def clear(self):
        self.log = Log()
        self.result = None
        self.paint({})

    def save(self):
        if not self.log.rows:
            messagebox.showinfo("FreeD","저장할 수신 기록이 없습니다.",parent=self.win)
            return
        path = filedialog.asksaveasfilename(parent=self.win,defaultextension=".csv",
                                            initialfile="orbit-freed.csv",filetypes=[("CSV","*.csv")])
        if path:
            try:
                self.log.save(path)
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def add(self,packet):
        self.pose.add(packet)
        info = packet["canon"]
        sample = info.get("feedback") or dict(state=info.get("freed_state","off"))
        self.log.add(packet["clock"],sample)

    def use_result(self):
        if self.result:
            self.app.rehearsal_response = self.result
            self.use.configure(text="리허설 기본값 저장",state="disabled")

    def refresh(self):
        row = self.log.rows[-1] if self.log.rows else {}
        if row and time.monotonic()-self.log.start-row["seconds"]>=.5:
            row = {"state":"stale"}
        self.paint(row)
        self.timer = self.win.after(160,self.refresh)

    def paint(self,row):
        state = row.get("state","waiting")
        self.status.configure(text=MESSAGES.get(state,MESSAGES["waiting"]),
                              fg=PINK if state in ("gap","stale","reverse","timeout","drift") else LIME)
        self.summary.configure(text="ID {}     {} Hz     수신 후 {} ms    /    최근 10초 오차    ·    기록 {}개".format(
            row.get("camera_id","—"),row.get("fps","—"),row.get("age_ms","—"),len(self.log.rows)))
        for key,cell in self.cells.items():
            cell.configure(text=f"{row[key]:+.2f}°" if key in row else "—")
        self.metrics.configure(text="반응 {} ms       도달 {} ms       주축 평균 {} °/s".format(
            row.get("response_ms","—"),row.get("arrival_ms","—"),row.get("speed","—")))
        ready = state=="settled" and 0<=row.get("response_ms",-1)<=3000 and .1<=row.get("speed",0)<=180
        self.result = (row["response_ms"],row["speed"]) if ready else None
        saved = self.result and self.result==getattr(self.app,"rehearsal_response",None)
        self.use.configure(state="normal" if ready and not saved else "disabled",
                           text="리허설 기본값 저장됨" if saved else "리허설에 사용")
        self.plot()

    def plot(self):
        c = self.graph
        c.delete("all")
        end = self.log.rows[-1]["seconds"] if self.log.rows else 0
        rows = [r for r in self.log.rows if r["seconds"]>=end-10]
        keys = ("pan_error","tilt_error")
        limit = max([1]+[abs(r.get(k,0)) for r in rows for k in keys])
        for value in (limit,0,-limit):
            y = 71-56*value/limit
            c.create_line(56,y,570,y,fill="#38475c")
            c.create_text(49,y,anchor="e",text=f"{value:.1f}°",fill=MUTED)
        for key,color in zip(keys,(BLUE,GOLD)):
            last = None
            for row in rows:
                if key not in row:
                    last = None
                    continue
                t = row["seconds"]
                point = (570-(end-t)*51.4,71-56*row[key]/limit)
                if last and t-last[0]<.5:
                    c.create_line(*last[1],*point,width=2,fill=color)
                else:
                    x,y = point
                    c.create_oval(x-2,y-2,x+2,y+2,fill=color,outline="")
                last = t,point
