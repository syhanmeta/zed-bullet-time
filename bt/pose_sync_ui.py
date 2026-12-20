"""Read-only motion alignment, separate from actuator response measurements."""
import csv
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from .studio import frame, label, button, DARK, WHITE, INK, MUTED, LIME

BLUE = "#65d3ff"
GOLD = "#ffc06e"


class PosePanel:
    def __init__(self,parent,app):
        self.parent,self.app = parent,app
        self.cfg = getattr(app,"canon_config",None)
        self.win = self.result = self.started = self.timer = self.last = None
        self.token = 0

    def open(self):
        if self.win is not None:
            self.win.lift()
            return
        self.win = win = tk.Toplevel(self.parent,bg=DARK)
        win.title("Orbit Studio   /   FreeD 영상 정렬")
        win.protocol("WM_DELETE_WINDOW",self.close)
        head = frame(win,WHITE,padx=14,pady=10)
        head.pack(fill="x")
        label(head,"FreeD   /   영상 정렬",13,True,LIME).pack(side="left")
        label(head,"12초   ·   모터 명령 없음",10,True,GOLD).pack(side="right")
        for text in ("① 표시등으로 영상 시차를 먼저 확인하세요. 줌·초점·틸트를 고정합니다.",
                     "② 무늬가 있는 정지 배경을 향해 측정 시작 후 운영자가 직접 팬을 좌우로 움직입니다.",
                     "③ 시작부터 끝까지 속도와 전환 간격을 다르게 합니다. 대상 추적 모드는 꺼두세요."):
            label(win,text,10,color=INK).pack(fill="x",padx=16,pady=(6,0))
        key = frame(win)
        key.pack(fill="x",padx=16,pady=(12,4))
        label(key,"● 영상 이동량",9,True,BLUE).pack(side="left")
        label(key,"● 정렬한 팬 변화량",9,True,GOLD).pack(side="left",padx=12)
        label(key,"320×180 기준  ·  px",9,color=MUTED).pack(side="right")
        self.chart = tk.Canvas(win,width=640,height=185,highlightthickness=0,bg="#111824")
        self.chart.pack(padx=16)
        self.status = label(win,"영상과 FreeD 수신 상태를 확인하세요.",11,True,LIME)
        self.status.pack(fill="x",padx=16,pady=8)
        self.detail = label(win,"구동 반응 시간과 영상 정렬 지연은 별도 값입니다.",9,color=MUTED)
        self.detail.pack(fill="x",padx=16,pady=(0,10))
        bar = frame(win,WHITE,padx=12,pady=8)
        bar.pack(fill="x")
        self.run = button(bar,"측정 시작",self.start,LIME,DARK)
        self.run.pack(side="left")
        button(bar,"취소",self.cancel,DARK,INK).pack(side="left",padx=4)
        self.save = button(bar,"곡선 CSV",self.export,DARK,INK)
        self.save.pack(side="left")
        self.apply = button(bar,"다음 LIVE에 적용",self.commit,DARK,GOLD)
        self.apply.pack(side="right")
        self.apply.configure(state="disabled")
        self.save.configure(state="disabled")
        self.watch()

    def start(self):
        if (not self.last or time.monotonic()-self.last["clock"]>.5
                or not self.last["canon"].get("freed") or not self.last["canon"].get("image")):
            self.status.configure(text="후면 영상과 FreeD를 모두 연결하세요.")
            return
        if self.last["canon"].get("mode") not in ("fixed","manual"):
            self.status.configure(text="ZED·Canon 추적을 끄고 고정 또는 수동 모드를 선택하세요.")
            return
        if (self.last["canon"].get("light") or {}).get("state")=="running":
            self.status.configure(text="표시등 측정을 먼저 마치세요.")
            return
        self.token += 1
        self.started = time.monotonic()
        self.result = None
        self.run.configure(state="disabled")
        self.apply.configure(state="disabled")
        self.save.configure(state="disabled")
        self.chart.delete("all")
        self.status.configure(text="수신 대기 중")
        self.detail.configure(text="카메라 방향을 바꿀 때 주변과 화면을 확인하세요.")
        self.app.signal(f"align {self.token}\n")

    def cancel(self):
        if self.started is not None:
            self.started = None
            self.app.signal("align stop\n")
            self.run.configure(state="normal")
            self.status.configure(text="측정 취소")
            self.detail.configure(text="측정 취소는 PTZ 정지 명령을 전송하지 않습니다.")

    def add(self,packet):
        self.last = packet
        if self.started is None:
            return
        info = packet["canon"]
        if info.get("mode") not in ("fixed","manual"):
            self.cancel()
            self.status.configure(text="모드 변경으로 측정을 중지했습니다.")
            return
        data = info.get("pose_sync")
        if not data or data["token"]!=str(self.token):
            return
        if data["state"]=="running":
            self.status.configure(text="측정 중   %.1f / 12초     유효 구간 %d개"%(data["seconds"],data["pairs"]))
            return
        self.cancel()
        if data["state"]!="done":
            self.status.configure(text=data["message"])
            self.detail.configure(text="보정값을 바꾸지 않았습니다.")
            return
        self.result = data
        self.plot(data["graph"])
        self.save.configure(state="normal")
        value = self.proposed()
        if value is None:
            self.status.configure(text="설정이 변경됐거나 ±1000 ms를 벗어났습니다.")
            return
        self.apply.configure(state="normal")
        self.status.configure(text=f"추천 FreeD 지연 {value:+.1f} ms   ·   영상 대비 {data['relative_ms']:+.1f} ms")
        self.detail.configure(text=("상관계수 %.3f   ·   이동 오차 P90 %.2f px   ·   전반/후반 차이 %d ms   ·   %d구간"%
            (data["correlation"],data["error_p90_px"],abs(data["sections_ms"][0]-data["sections_ms"][1]),data["pairs"])))

    def proposed(self):
        if not self.result or not self.cfg or self.cfg is not self.app.canon_config:
            return None
        value = self.cfg["delay"]+self.result["relative_ms"]
        return round(value,1) if abs(value)<=1000 else None

    def commit(self):
        value = self.proposed()
        if value is not None:
            self.cfg["freed_delay"] = value
            self.app.canon_saved = self.cfg
            self.status.configure(text=f"다음 LIVE에 FreeD 지연 {value:+.1f} ms를 사용합니다.")
            self.apply.configure(state="disabled")

    def plot(self,rows):
        c = self.chart
        c.delete("all")
        scale = max(abs(n) for row in rows for n in row[1:])
        for y,val in ((18,scale),(93,0),(168,-scale)):
            c.create_line(48,y,625,y,fill="#3c4760")
            c.create_text(43,y,anchor="e",text=f"{val:+.1f}",fill=MUTED)
        for k,color in ((2,GOLD),(1,BLUE)):
            c.create_line(*[(48+577*r[0]/rows[-1][0],93-75*r[k]/scale) for r in rows],
                          width=k,fill=color)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.win,initialfile="orbit-pose.csv",
                                            filetypes=[("CSV","*.csv")],defaultextension=".csv")
        if path:
            try:
                with open(path,"w",encoding="utf-8-sig",newline="") as f:
                    out = csv.writer(f)
                    out.writerow(["relative_s","observed_px","predicted_px","d1_minus_video_ms","correlation"])
                    for row in self.result["graph"]:
                        out.writerow([*row,self.result["relative_ms"],self.result["correlation"]])
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def watch(self):
        if self.started is not None and time.monotonic()-self.started>15:
            self.cancel()
            self.status.configure(text="수신이 지연됐습니다. 연결을 확인하세요.")
        self.timer = self.win.after(250,self.watch)

    def close(self):
        if self.win is not None:
            self.cancel()
            self.win.after_cancel(self.timer)
            self.win.destroy()
            self.win = self.result = None
