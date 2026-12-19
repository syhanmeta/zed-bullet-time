"""Operator controls for stage scanning and audience participation."""
from pathlib import Path
import ipaddress
import json
import socket
import tempfile
import tkinter as tk
from tkinter import ttk
import uuid
import webbrowser

from .concert import Room
from .studio import label,frame,button,DARK,WHITE,MUTED,INK

PINK = "#ff689e"


class Concert:
    def __init__(self,app):
        self.app = app
        self.room = self.folder = self.workspace = None
        self.keys = []
        self.page = frame(app.root)
        header = frame(self.page)
        header.pack(fill="x",pady=(0,14))
        label(header,"가상 콘서트",20,True).pack(side="left")
        self.state = label(header,"공연 준비",11,True,PINK)
        self.state.pack(side="right")
        left = frame(self.page,WHITE,padx=20,pady=16)
        left.pack(side="left",fill="both",expand=True,padx=(0,14))
        right = frame(self.page,WHITE,padx=22,pady=16)
        right.pack(side="right",fill="both")
        label(left,"01   무대 스캔",13,True).pack(fill="x")
        row = frame(left)
        row.pack(fill="x",pady=12)
        self.source = ttk.Combobox(row,state="readonly",width=24)
        self.source.pack(side="left",fill="x",expand=True)
        self.source.bind("<<ComboboxSelected>>",lambda _:self.source_changed())
        self.pick = button(row,"테이크 열기",self.choose,DARK,INK)
        self.pick.pack(side="left",padx=(8,0))
        self.art = tk.Canvas(left,bg="#10101b",height=200,highlightthickness=0)
        self.art.pack(fill="both",expand=True)
        self.art.bind("<Configure>",lambda _:self.draw())
        self.detail = label(left,"",10,color=MUTED)
        self.detail.pack(fill="x",pady=10)
        self.scan_button = button(left,"선택한 테이크로 3D 스캔",self.scan,PINK,DARK)
        self.scan_button.pack(fill="x")
        row = frame(left)
        row.pack(fill="x",pady=(8,0))
        self.capture = button(row,"ZED 2i · 5초 촬영 후 스캔",self.record,DARK,INK)
        self.capture.pack(side="left",expand=True,fill="x")
        self.sample = button(row,"3인 가상 무대 데모",self.demo,DARK,PINK)
        self.sample.pack(side="left",padx=(6,0),expand=True,fill="x")
        label(right,"02   가상 카메라 참여",13,True).pack(fill="x")
        label(right,"공연명",10,color=MUTED).pack(fill="x",pady=(16,4))
        self.title = tk.StringVar(value="Orbit  /  Afterglow")
        self.entry = ttk.Entry(right,textvariable=self.title,width=37)
        self.entry.pack(fill="x")
        label(right,"관객 접속 범위",10,color=MUTED).pack(fill="x",pady=(12,4))
        self.host = ttk.Combobox(right,state="readonly")
        addresses = ["이 PC에서만"]
        try:
            addresses.extend(sorted({a for a in socket.gethostbyname_ex(socket.gethostname())[2] if any(ipaddress.ip_address(a) in ipaddress.ip_network(block) for block in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))}))
        except OSError:
            pass
        self.host.configure(values=addresses)
        self.host.current(0)
        self.host.pack(fill="x")
        label(right,"다른 기기는 신뢰하는 사설망의 IP를 선택하세요.\n링크를 가진 사람은 공연 데이터를 받을 수 있습니다.",9,color=MUTED).pack(fill="x",pady=8)
        self.ready = label(right,"먼저 무대를 준비하세요.",10,True,PINK,wraplength=320)
        self.ready.pack(fill="x",pady=12)
        self.launch = button(right,"관람방 열기",self.open,PINK,DARK)
        self.launch.pack(fill="x")
        self.link = tk.StringVar()
        ttk.Entry(right,textvariable=self.link,state="readonly").pack(fill="x",pady=8)
        row = frame(right)
        row.pack(fill="x")
        self.copy = button(row,"초대 링크 복사",self.invite,DARK,INK)
        self.copy.pack(side="left",expand=True,fill="x")
        self.enter = button(row,"관객 화면 ↗",self.visit,DARK,INK)
        self.enter.pack(side="left",expand=True,fill="x",padx=(8,0))
        self.end = button(right,"관람방 종료",self.stop,WHITE,PINK)
        self.end.pack(fill="x",pady=6)
        self.prepared = False
        self.controls()

    def controls(self):
        busy = bool(self.app.proc or self.app.live_proc)
        for b in (self.pick,self.capture,self.sample,self.scan_button):
            b.configure(state="disabled" if busy or self.room else "normal")
        if self.source.current()<0:
            self.scan_button.configure(state="disabled")
        self.source.configure(state="disabled" if busy or self.room else "readonly")
        self.host.configure(state="disabled" if self.room else "readonly")
        self.entry.configure(state="disabled" if self.room else "normal")
        self.launch.configure(state="normal" if self.prepared and not busy and not self.room else "disabled")
        for b in (self.enter,self.copy,self.end):
            b.configure(state="normal" if self.room else "disabled")

    def names(self,names):
        previous = self.selected()
        self.keys = list(names)
        self.source.configure(values=[Path(n).name for n in names])
        if names:
            self.source.current(names.index(previous) if previous in names else 0)
        else:
            self.source.set("")
        self.refresh()

    def selected(self):
        i = self.source.current()
        return self.keys[i] if 0<=i<len(self.keys) else None

    def source_changed(self):
        if self.prepared and not self.room:
            self.prepared = False
            self.ready.configure(text="선택한 테이크를 스캔하세요.")
        self.refresh()

    def choose(self):
        self.app.choose_take()
        if self.app.take.get() in self.keys:
            self.source.current(self.keys.index(self.app.take.get()))
            self.source_changed()

    def refresh(self):
        from .bundle import Take
        self.detail.configure(text="RGB-D 테이크를 열거나 데모를 선택하세요.")
        if self.selected():
            try:
                t = Take.load(self.app.library/self.selected())
                self.detail.configure(text=f"ZED {len(t.cameras)}대    ·    {t.frame_count} 프레임    ·    {t.fps:g} fps    ·    {t.frame_count/t.fps:.1f}초")
            except (OSError,KeyError,ValueError,TypeError,ZeroDivisionError):
                self.detail.configure(text="테이크를 읽을 수 없습니다.")
        self.controls()
        self.draw()

    def draw(self):
        c = self.art
        c.delete("all")
        w,h = c.winfo_width(),c.winfo_height()
        if w<10: return
        x,y = w/2,h*.49
        for k in (1,.74,.48):
            a,b = w*.4*k,h*.35*k
            c.create_oval(x-a,y-b,x+a,y+b,outline="#39324e",dash=(4,6))
        c.create_polygon(x-w*.2,y+12,x-w*.15,y-20,x+w*.15,y-20,x+w*.2,y+12,fill="#30213b",outline=PINK)
        for dx in (-.1,0,.1):
            cx = x+w*dx
            c.create_oval(cx-5,y-9,cx+5,y+1,fill="#ffacd3",outline="")
        for dx,dy in ((0,.35),(-.39,0),(.39,0),(0,-.35)):
            a,b = x+w*dx,y+h*dy
            c.create_oval(a-5,b-5,a+5,b+5,fill=PINK if dy>0 else "#797590",outline="")
        c.create_text(15,15,anchor="nw",text="STAGE   /   가상 카메라 배치 예시",fill=MUTED)
        c.create_text(x,h-15,text="객석   ·   정면   ·   상공   ·   팔로우",fill=INK)

    def record(self):
        name = "concert_"+uuid.uuid4().hex[:10]
        def captured():
            self.app.refresh(name)
            self.source.current(self.keys.index(name))
            self.refresh()
            self.scan()
        self.app.start(["capture","--out",str(self.app.library/name),"--resolution","HD720",
                        "--fps","30","--body","BODY_18","--stream-save","--seconds","5"],captured)

    def scan(self):
        key = self.selected()
        if not key: return
        self.release()
        self.workspace = tempfile.TemporaryDirectory(prefix="orbit-concert-")
        folder = Path(self.workspace.name)/"stage"
        self.prepared = False
        self.ready.configure(text="스캔이 완료되면 관람방을 열 수 있습니다.")
        def done():
            info = json.loads((folder/"stage.json").read_text(encoding="utf8"))
            self.folder = folder
            self.prepared = True
            angle = "360°" if info["surround"] else "정면 ±25°"
            self.ready.configure(text=f"{Path(key).name}  ·  {angle}\n유효 {info['valid']}/{info['count']} 프레임  ·  추적 {len(info['tracks'])}명")
            self.controls()
        self.app.start(["concert","--take",str(self.app.library/key),"--out",str(folder)],done)

    def release(self):
        if self.workspace:
            self.workspace.cleanup()
            self.workspace = None
        self.folder = None

    def demo(self):
        self.release()
        self.prepared = True
        self.ready.configure(text="3인 가상 무대 데모  ·  360°  ·  24초 반복")
        self.controls()

    def open(self):
        if not self.prepared or self.room: return
        try:
            self.room = Room(self.folder,self.title.get(),"127.0.0.1" if self.host.current()==0 else self.host.get())
        except (OSError,ValueError) as exc:
            self.app.status.set(str(exc))
            return
        self.link.set(self.room.url)
        self.state.configure(text="●   관람방 운영 중")
        self.controls()
        self.visit()

    def visit(self):
        if self.room: webbrowser.open(self.room.url)

    def invite(self):
        if self.room:
            self.page.clipboard_clear()
            self.page.clipboard_append(self.room.url)
            self.app.status.set("초대 링크를 복사했습니다.")

    def stop(self):
        if self.room:
            self.room.close()
            self.room = None
            self.link.set("")
            self.state.configure(text="공연 준비")
            self.controls()
