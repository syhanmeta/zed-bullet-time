"""Opt-in Canon monitoring. No motion until a visible player is selected and tracking enabled."""
import tkinter as tk
from tkinter import ttk, filedialog

from .canon import validate
from .studio import DARK, WHITE, INK, LIME, MUTED, button, frame, label


def settings(app):
    if app.live_proc:
        app.status.set("촬영을 종료한 뒤 CR-N300 설정을 변경하세요.")
        return
    win = tk.Toplevel(app.root,bg=WHITE)
    win.title("Orbit Studio  /  Canon CR-N300")
    win.transient(app.root)
    body = frame(win,WHITE,padx=22,pady=16)
    body.pack()
    fields = {}
    label(body,"HYBRID CAMERA    /    CR-N300",14,True,LIME).pack(fill="x")
    label(body,"ZED 한 대와 후면 영상 연결  ·  설정은 이번 실행에만 사용",9,color=MUTED).pack(fill="x",pady=6)

    def entry(key,title,default=""):
        row = frame(body)
        row.pack(fill="x",pady=2)
        label(row,title,width=21).pack(side="left")
        var = tk.StringVar(win,str((app.canon_config or app.canon_saved or {}).get(key,default)))
        fields[key] = var
        ttk.Entry(row,textvariable=var,width=35,show="*" if key in ("password","source") else "").pack(side="right")

    def choose():
        path = filedialog.askopenfilename(parent=win,filetypes=[("Video","*.mp4 *.mov *.mkv")])
        if path:
            fields["source"].set(path)
            fields["host"].set("")
    entry("source","RTSP 주소 (입력 숨김)")
    button(body,"테스트 영상 선택  ·  반복 재생",choose,DARK,LIME).pack(fill="x")
    entry("delay","후면 지연 보정 (ms)",0)
    entry("tolerance","매칭 허용 오차 (ms)",40)
    label(body,"XC 제어  ·  영상만 사용할 때는 IP를 비워두세요.",10,True,LIME).pack(fill="x",pady=(12,4))
    entry("host","카메라 IPv4")
    entry("freed_port","FreeD UDP (0 = 끔)",0)
    entry("freed_delay","FreeD 지연 ±1000 ms",0)
    entry("user","XC 사용자")
    entry("password","XC 비밀번호")
    label(body,"수평 정립 설치  ·  ZED가 원점, 오른쪽 +X, 위 +Y, 전방 −Z",9,color=MUTED).pack(fill="x",pady=5)
    for k,title,default in (("x","카메라 X (m)",0),("y","카메라 Y (m)",0),
                            ("z","카메라 Z (m)",-6),("yaw","팬 0° 방향 (°)",180)):
        entry(k,title,default)
    label(body,"기본값은 예시입니다. 실측 후 각도 미리보기를 확인하세요.",9,color=MUTED).pack(fill="x")
    error = label(body,"",9,color="#ffaf88")
    error.pack(fill="x")
    def apply(enabled):
        try:
            app.canon_config = validate({k:v.get() for k,v in fields.items()}) if enabled else None
        except (ValueError,OSError):
            error.configure(text="영상 주소, IP, 설치 좌표 및 허용 오차(1~100ms)를 확인하세요.")
            return
        from .camera_profiles import DUAL,SINGLE,configure_capture
        app.canon_saved = app.canon_config
        configure_capture(app,DUAL if enabled else SINGLE)
        app.status.set("CR-N300 준비 · LIVE DIRECTOR를 시작하세요." if enabled else "CR-N300 해제")
        win.destroy()
    row = frame(body)
    row.pack(fill="x")
    button(row,"연결 해제",lambda:apply(False),DARK,INK).pack(side="left")
    button(row,"다음 LIVE에 적용",lambda:apply(True),LIME,DARK).pack(side="right")
    win.grab_set()


class Tracking:
    def __init__(self,monitor,bar):
        self.monitor = monitor
        self.selected = None
        self.enabled = False
        self.last = -1
        self.bound = False
        self.text = label(bar,"CAM 01에서 사람을 우클릭",9,color=LIME)
        self.text.pack(side="left",padx=6)
        self.toggle = button(bar,"추적 켜기",self.switch,DARK,LIME)
        self.toggle.pack(side="right")
        if not monitor.app.canon_config.get("host"):
            self.toggle.configure(state="disabled",text="각도 미리보기")

    def switch(self):
        if not self.enabled and self.selected is None:
            self.text.configure(text="먼저 CAM 01에서 선수를 우클릭하세요.")
            return
        if not self.enabled:
            packet = self.monitor.director.packet
            if not packet["canon"]["image"] or packet["canon"]["target"] is None:
                self.text.configure(text="후면 영상과 예상 각도를 확인하세요.")
                return
        self.enabled = not self.enabled
        self.monitor.app.signal("ptz on\n" if self.enabled else "ptz off\n")
        self.toggle.configure(text="추적 끄기" if self.enabled else "추적 켜기")

    def clear(self):
        if self.enabled:
            self.switch()
        self.selected = None
        self.monitor.app.signal("ptz hold\n")

    def select(self,event):
        d = self.monitor.director
        x,y,w,h = d.bounds
        u,v = (event.x-x)/w,(event.y-y)/h
        self.clear()
        candidates = [(box[4],i) for i,box in d.tracks if box[0]<=u<=box[2] and box[1]<=v<=box[3]]
        if candidates:
            self.selected = max(candidates)[1]
            self.last = -1

    def update(self,packet,canvas):
        d = self.monitor.director
        info = packet["canon"]
        if not self.bound:
            canvas.bind("<Button-3>",self.select)
            self.bound = True
        if self.enabled and info["control"] in ("XC error","limit"):
            self.enabled = False
            self.toggle.configure(text="추적 켜기")
        if self.selected is None:
            self.text.configure(text="CAM 01에서 사람을 우클릭")
            return
        box = dict(d.tracks).get(self.selected)
        if not box or packet["clock"]-d.updated>.45:
            self.clear()
            self.text.configure(text="대상 소실 · 재선택")
            return
        if self.last!=d.detected_seq:
            self.last = d.detected_seq
            self.monitor.app.signal("aim %d %s\n"%(self.last," ".join("%.6f"%n for n in box[:4])))
        x,y,w,h = d.bounds
        canvas.create_rectangle(x+box[0]*w,y+box[1]*h,x+box[2]*w,y+box[3]*h,outline=LIME,width=4)
        target = info["target"]
        status = "P%d   "%self.selected+("팬 %.1f°  틸트 %.1f°"%tuple(target) if target else "깊이·범위 확인")
        self.text.configure(text=status+"   "+info["control"])
