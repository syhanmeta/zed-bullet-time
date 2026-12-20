"""Select common light regions from two previews without changing PTZ or live timing."""
import base64
import io
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image,ImageTk

from .optical_sync import DURATION, estimate, simulation, save_csv, summarize
from .studio import frame, label, button, DARK, WHITE, LIME, INK, MUTED

BLUE = "#6edaff"
GOLD = "#ffc06e"


class LightPanel:
    def __init__(self, monitor):
        self.monitor = monitor
        self.app = monitor.app
        self.config = self.app.canon_config
        self.original = self.config["delay"] if "delay" in self.config else 0.
        self.win = self.timer = self.started = self.token = self.result = None
        self.boxes = [None,None]
        self.bounds = [None,None]
        self.serial = 0
        self.history = []

    def open(self):
        if self.win is not None:
            self.win.lift()
            return
        self.win = win = tk.Toplevel(self.monitor.window,bg=DARK)
        win.title("Orbit Studio   /   영상 시차 측정")
        win.protocol("WM_DELETE_WINDOW",self.close)
        head = frame(win,WHITE,padx=14,pady=12)
        head.pack(fill="x")
        label(head,"영상 시차 측정",14,True,LIME).pack(side="left")
        label(head,f"현재 후면 보정   {self.original:+.1f} ms",10,True,INK).pack(side="right")
        label(win,"① 두 화면에서 같은 표시등을 드래그로 지정하세요. 측정 중에는 카메라와 조명을 고정하세요.",
              10,color=INK).pack(fill="x",padx=16,pady=(10,2))
        label(win,"② 측정 시작 후 2초부터 10초까지 표시등을 4~5번 켰다 끄세요. 켜는 길이와 간격을 매번 다르게 두세요.",
              10,color=INK).pack(fill="x",padx=16,pady=(0,8))
        views = frame(win)
        views.pack(padx=12)
        self.canvases = []
        for i,title in enumerate(("ZED   /   정면","CR-N300   /   후면")):
            cell = frame(views)
            cell.pack(side="left",padx=4)
            label(cell,title,10,True,(BLUE,GOLD)[i]).pack(fill="x",pady=4)
            c = tk.Canvas(cell,width=386,height=218,bg="#080c13",highlightthickness=0,cursor="crosshair")
            c.pack()
            c.bind("<Button-1>",lambda e,n=i:self.press(n,e))
            c.bind("<B1-Motion>",lambda e,n=i:self.drag(n,e))
            self.canvases.append(c)
        self.chart = tk.Canvas(win,width=780,height=92,highlightthickness=0,bg="#121926")
        self.chart.pack(pady=10)
        self.repeat = label(win,"반복 측정은 최근 3회 중앙값을 사용합니다.",9,color=GOLD)
        self.repeat.pack(fill="x",padx=16)
        self.status = label(win,"두 영상의 표시등을 선택하세요.",11,True,LIME)
        self.status.pack(fill="x",padx=16)
        self.detail = label(win,"후면이 늦으면 양수입니다. FreeD 지연은 별도로 확인하세요.",9,color=MUTED)
        self.detail.pack(fill="x",padx=16,pady=6)
        bar = frame(win,WHITE,padx=12,pady=9)
        bar.pack(fill="x")
        self.run = button(bar,f"{DURATION}초 측정 시작",self.start,LIME,DARK)
        self.run.pack(side="left")
        button(bar,"초기화",self.reset,DARK,INK).pack(side="left",padx=6)
        button(bar,"기록 CSV",self.export,DARK,INK).pack(side="left",padx=4)
        self.apply = button(bar,"다음 LIVE에 적용",self.commit,DARK,GOLD)
        self.apply.pack(side="right")
        self.apply.configure(state="disabled")
        self.anchor = None
        self.show(self.monitor.director.packet)
        self.watch()

    def press(self,i,event):
        if self.started is not None or not self.bounds[i]:
            return
        x,y,w,h = self.bounds[i]
        self.anchor = None
        if x<=event.x<=x+w and y<=event.y<=y+h:
            self.anchor = (i,event.x,event.y)

    def drag(self,i,event):
        if self.started is not None or not self.bounds[i] or not self.anchor or self.anchor[0]!=i:
            return
        x,y,w,h = self.bounds[i]
        _,a,b = self.anchor
        u,v = min(x+w,max(x,event.x)),min(y+h,max(y,event.y))
        if abs(a-u)<6 or abs(b-v)<6:
            return
        self.clear_history()
        self.boxes[i] = [(min(a,u)-x)/w,(min(b,v)-y)/h,(max(a,u)-x)/w,(max(b,v)-y)/h]
        self.apply.configure(state="disabled")
        self.result = None
        self.status.configure(text="두 영역이 선택됐습니다." if all(self.boxes) else "다른 화면에서도 표시등을 선택하세요.")
        self.draw_box(i)

    def draw_box(self,i):
        c = self.canvases[i]
        c.delete("roi")
        if self.boxes[i] and self.bounds[i]:
            x,y,w,h = self.bounds[i]
            a,b,r,d = self.boxes[i]
            c.create_rectangle(x+a*w,y+b*h,x+r*w,y+d*h,outline=(BLUE,GOLD)[i],width=2,tags="roi")

    def start(self):
        packet = self.monitor.director.packet
        if not all(self.boxes) or not all(self.bounds) or not packet or time.monotonic()-packet["clock"]>.5:
            self.status.configure(text="두 영상의 수신과 표시등 영역을 확인하세요.")
            return
        if (packet["canon"].get("pose_sync") or {}).get("state")=="running":
            self.status.configure(text="FreeD 영상 정렬을 먼저 마치세요.")
            return
        if self.monitor.tracking.enabled or packet["canon"].get("mode","fixed")!="fixed":
            self.status.configure(text="PTZ 추적을 종료하고 구도를 고정하세요.")
            return
        self.serial += 1
        self.token = str(self.serial)
        self.anchor = None
        self.started = time.monotonic()
        self.result = None
        self.apply.configure(state="disabled")
        self.run.configure(state="disabled")
        self.status.configure(text="측정 요청 중")
        self.detail.configure(text="진행 표시를 확인하고 표시등을 켰다 끄세요.")
        self.chart.delete("all")
        coords = " ".join("%.6f"%v for box in self.boxes for v in box)
        self.app.signal(f"light {self.token} {coords}\n")

    def finish(self,message):
        self.started = None
        self.run.configure(state="normal")
        self.app.signal("light stop\n")
        self.status.configure(text=message)
        self.detail.configure(text="카메라와 공통 표시등을 확인한 뒤 재측정하세요.")

    def show(self,packet):
        if self.win is None or not packet or "canon" not in packet:
            return
        info = packet["canon"]
        for i,data in enumerate((packet["views"][0]["image"],info.get("image"))):
            c = self.canvases[i]
            c.delete("all")
            if not data:
                self.bounds[i] = None
                c.create_text(190,108,text="영상 대기",fill=MUTED)
                continue
            with Image.open(io.BytesIO(base64.b64decode(data))) as im:
                scale = min(386/im.width,218/im.height)
                w,h = max(1,int(im.width*scale)),max(1,int(im.height*scale))
                c.photo = ImageTk.PhotoImage(im.resize((w,h),Image.BILINEAR))
            self.bounds[i] = ((386-w)/2,(218-h)/2,w,h)
            c.create_image(193,109,image=c.photo)
            self.draw_box(i)
        if self.started is None:
            return
        if info.get("mode","fixed")!="fixed" or self.monitor.tracking.enabled:
            self.finish("PTZ 구도가 변경되어 측정을 중단했습니다.")
            return
        data = info.get("light")
        if not data or data["token"]!=self.token:
            return
        if data["state"]=="running":
            t = data["seconds"]
            self.status.configure(text=f"측정 중   {t:04.1f} / {DURATION}초    ·    "+"정면 %d장    후면 %d장"%tuple(data["counts"]))
            for k,value in enumerate(data["values"]):
                x = t/DURATION*777
                self.chart.create_rectangle(x,90-value*.33,x+3,91,fill=(BLUE,GOLD)[k],outline="",stipple="gray50")
        elif data["state"]=="error":
            self.finish(data["message"])
        elif data["state"]=="done":
            self.finish(f"추천 후면 지연   {data['delay_ms']:+.1f} ms    ·    일치한 밝기 변화 {data['matched']}개")
            self.history.append(data)
            value,spread,stable = summarize(self.history)
            self.repeat.configure(text=f"성공 {len(self.history)}회   ·   최근 {min(len(self.history),3)}회 중앙값 {value:+.1f} ms   ·   범위 폭 {spread:.1f} ms")
            if not stable:
                self.status.configure(text="측정값 편차가 큽니다. 동일한 구도로 다시 측정하세요.")
                return
            self.result = value
            self.detail.configure(text=("잔차 P90 %.1f ms   /   정면·후면 프레임 간격 %.1f · %.1f ms   /   처리 누락 %d장   ·   현재 LIVE 유지"%
                (data["residual_p90_ms"],*data["period_ms"],data["drops"])))
            self.apply.configure(state="normal")

    def export(self):
        if not self.history:
            self.status.configure(text="저장할 측정 결과가 없습니다.")
            return
        path = filedialog.asksaveasfilename(parent=self.win,initialfile="orbit-optical.csv",
                                            defaultextension=".csv",filetypes=[("CSV","*.csv")])
        if path:
            try:
                save_csv(path,self.history)
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def clear_history(self):
        self.history.clear()
        self.repeat.configure(text="반복 측정은 최근 3회 중앙값을 사용합니다.")

    def commit(self):
        if self.result is None:
            return
        if self.app.canon_config is not self.config:
            self.status.configure(text="카메라 설정이 변경되었습니다. 다시 연결해 측정하세요.")
            return
        self.config["delay"] = self.result
        self.app.canon_saved = self.config
        self.apply.configure(state="disabled")
        self.status.configure(text=f"다음 LIVE의 후면 지연을 {self.result:+.1f} ms로 설정했습니다.")

    def reset(self):
        if self.started is not None:
            self.finish("측정 취소")
        self.clear_history()
        self.result = self.anchor = None
        self.boxes = [None,None]
        self.chart.delete("all")
        for i in range(2):
            self.draw_box(i)
        self.apply.configure(state="disabled")
        self.status.configure(text="두 영상의 표시등을 선택하세요.")
        self.detail.configure(text="이미 적용한 후면 지연 설정은 유지됩니다.")

    def watch(self):
        if self.started is not None and time.monotonic()-self.started>DURATION+3:
            self.finish("측정 응답이 없습니다.")
        self.timer = self.win.after(250,self.watch)

    def close(self):
        if self.win is not None:
            self.reset()
            self.win.after_cancel(self.timer)
            self.win.destroy()
            self.win = None


class Simulator:
    def __init__(self,parent):
        self.parent = parent
        self.win = win = tk.Toplevel(parent,bg=DARK)
        win.title("Orbit Studio   /   영상 시차 모의 시험")
        win.transient(parent)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        top = frame(win,WHITE,padx=16,pady=12)
        top.pack(fill="x")
        label(top,"영상 시차   /   모의 시험",14,True,LIME).pack(side="left")
        label(top,"합성 입력   ·   설정 변경 없음",9,color=GOLD).pack(side="right")
        row = frame(win)
        row.pack(padx=12,pady=12)
        self.values = []
        for name,val in (("ZED fps","30"),("Canon fps","29.97"),("후면 지연 ms","120")):
            label(row,name,9).pack(side="left",padx=5)
            v = tk.StringVar(win,val)
            self.values.append(v)
            ttk.Entry(row,textvariable=v,width=8).pack(side="left",padx=3)
        button(row,"실행",self.run,LIME,DARK,10,4).pack(side="left",padx=8)
        self.periodic = tk.BooleanVar(win,False)
        tk.Checkbutton(win,text="동일 주기 반복으로 실패 상황 시험",variable=self.periodic,
                       command=self.run,bg=DARK,fg=INK,selectcolor=WHITE,activebackground=DARK,
                       activeforeground=LIME).pack(anchor="w",padx=12)
        self.canvas = tk.Canvas(win,width=620,height=174,bg="#121926",highlightthickness=0)
        self.canvas.pack(padx=14,pady=10)
        self.status = label(win,"",11,True,LIME)
        self.status.pack(fill="x",padx=14,pady=4)
        label(win,"실제 촬영에서는 두 카메라가 볼 수 있는 한 개의 표시등을 사용하세요.",9,color=MUTED).pack(fill="x",padx=14)
        button(win,"닫기",self.close,WHITE,INK).pack(anchor="e",padx=12,pady=8)
        self.run()

    def run(self):
        c = self.canvas
        c.delete("all")
        try:
            a,b,lag = [float(v.get()) for v in self.values]
        except ValueError:
            self.status.configure(text="FPS와 지연에 숫자를 입력하세요.",fg=GOLD)
            return
        try:
            rows = simulation(a,b,lag,self.periodic.get())
            for i,series in enumerate(rows):
                color = (BLUE,GOLD)[i]
                base = 72+70*i
                c.create_text(8,base-25,anchor="w",text=("ZED","Canon")[i],fill=color)
                c.create_line(*[(64+t*45,base-value*.26) for t,value in series],fill=color,width=2)
            for i in range(0,13,2):
                c.create_text(64+i*45,159,text=f"{i}s",fill=MUTED)
            data = estimate(*rows)
            ms = data["delay_ms"]
            self.status.configure(text=f"추정 {ms:+.1f} ms   ·   입력 대비 {ms-lag:+.1f} ms   ·   일치한 변화 {data['matched']}개",fg=LIME)
        except ValueError as exc:
            self.status.configure(text=str(exc),fg=GOLD)

    def close(self):
        self.win.destroy()
        self.parent.grab_set()
