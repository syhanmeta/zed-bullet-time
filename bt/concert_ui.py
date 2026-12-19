"""Operator controls for stage scanning and audience participation."""
from pathlib import Path
import ipaddress
import json
import socket
import tempfile
import tkinter as tk
from tkinter import ttk,filedialog
import uuid
import webbrowser

from .concert import Room
from .studio import label,frame,button,DARK,WHITE,MUTED,INK

PINK = "#ff689e"


class Concert:
    def __init__(self,app):
        self.app = app
        self.broadcasting = self.stopping = False
        self.room = self.folder = self.workspace = self.music = None
        self.track_name = ""
        self.surround = self.ue_audio = False
        self.keys = []
        self.page = frame(app.root)
        header = frame(self.page)
        header.pack(fill="x",pady=(0,14))
        label(header,"가상 콘서트",20,True).pack(side="left")
        self.state = label(header,"공연 준비",11,True,PINK)
        self.live = button(header,"실시간 3D 송출",self.live_options,PINK,DARK)
        self.live.pack(side="right")
        self.state.pack(side="right",padx=14)
        left = frame(self.page,WHITE,padx=20,pady=16)
        left.pack(side="left",fill="both",expand=True,padx=(0,14))
        right = frame(self.page,WHITE,padx=22,pady=16)
        right.pack(side="right",fill="both")
        options = frame(left)
        options.pack(fill="x")
        label(options,"01   무대 스캔",13,True).pack(side="left")
        self.enhance = tk.BooleanVar(self.page,value=False)
        self.detail_toggle = tk.Checkbutton(options,text="인물 고밀도 · 스캔 / 송출",variable=self.enhance,
                                            bg=WHITE,fg=INK,selectcolor=DARK,activebackground=WHITE,activeforeground=PINK)
        self.detail_toggle.pack(side="right")
        self.people = tk.BooleanVar(self.page,value=False)
        self.people_toggle = tk.Checkbutton(options,text="AI 인물 분리",variable=self.people,
                                            bg=WHITE,fg=INK,selectcolor=DARK)
        self.people_toggle.pack(side="right")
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
        self.ready.pack(fill="x",pady=(4,6))
        self.settings = button(right,"음원 동기화 · UE 내보내기",self.options,DARK,INK,pady=5)
        self.settings.pack(fill="x",pady=(0,6))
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
        self.live.configure(text="UE 수신 명령 복사" if self.broadcasting else "실시간 3D 송출",
                            state="normal" if (self.broadcasting and self.link.get() and not self.stopping)
                            or (not busy and not self.room) else "disabled")
        for b in (self.pick,self.capture,self.sample,self.scan_button,self.detail_toggle,self.people_toggle):
            b.configure(state="disabled" if busy or self.room else "normal")
        if self.source.current()<0:
            self.scan_button.configure(state="disabled")
        self.source.configure(state="disabled" if busy or self.room else "readonly")
        self.host.configure(state="disabled" if self.room or self.broadcasting else "readonly")
        self.entry.configure(state="disabled" if self.room or self.broadcasting else "normal")
        self.settings.configure(state="normal" if self.prepared and not busy and not self.room else "disabled")
        self.launch.configure(state="normal" if self.prepared and not busy and not self.room else "disabled")
        for b in (self.enter,self.copy):
            b.configure(state="normal" if self.link.get() and not self.stopping else "disabled")
        self.end.configure(text="송출 종료" if self.broadcasting else "관람방 종료",
                           state="normal" if (self.room or self.broadcasting) and not self.stopping else "disabled")
        if self.broadcasting:
            self.launch.configure(text="3D 송출 중")
        else:
            self.launch.configure(text="관람방 열기")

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
            self.take = self.app.library/key
            self.info = info
            self.prepared = True
            angle = "360°" if info["surround"] else "정면 ±25°"
            self.ready.configure(text=f"{Path(key).name}  ·  {angle}\n유효 {info['valid']}/{info['count']} 프레임  ·  추적 {len(info['tracks'])}명")
            self.controls()
        self.app.start(["concert","--take",str(self.app.library/key),"--out",str(folder)]+
                       (["--detail"] if self.enhance.get() else [])+(["--people"] if self.people.get() else []),done)

    def release(self):
        if self.workspace:
            self.workspace.cleanup()
            self.workspace = None
        self.folder = self.music = None
        self.track_name = ""
        self.settings.configure(text="음원 동기화 · UE 내보내기")

    def demo(self):
        self.release()
        self.prepared = True
        self.info = dict(duration=24,tracks={})
        self.ready.configure(text="3인 가상 무대 데모  ·  360°  ·  24초 반복")
        self.settings.configure(text="♫ 기본 음악 · 음원 동기화")
        self.controls()

    def options(self):
        win = tk.Toplevel(self.page,bg=WHITE)
        win.title("Orbit Concert · 공연 설정")
        win.transient(self.app.root)
        panel = frame(win,WHITE,padx=24,pady=20)
        panel.pack()
        label(panel,"음원 동기화",14,True,PINK).pack(fill="x")
        default = "기본 데모 음악" if self.folder is None else "음원 없음"
        label(panel,f"{self.info['duration']:.2f}초 공연  ·  {self.track_name or default}",10,True,wraplength=390).pack(fill="x",pady=8)
        label(panel,"양수는 음악을 늦추고, 음수는 곡의 앞부분을 건너뜁니다.\n짧은 곡은 끝에 무음이 들어갑니다. 음원은 관객에게 전송됩니다.",9,color=MUTED).pack(fill="x")
        row = frame(panel)
        row.pack(fill="x",pady=10)
        label(row,"음원 지연 (ms)").pack(side="left")
        offset = tk.StringVar(value="0")
        ttk.Entry(row,textvariable=offset,width=10).pack(side="right")
        def attach():
            try:
                n = int(offset.get())
                if not -600000<=n<self.info["duration"]*1000:
                    raise ValueError()
            except ValueError:
                offset.set("0")
                self.app.status.set("음원 지연은 -600000ms 이상, 공연 길이 미만의 정수입니다.")
                return
            path = filedialog.askopenfilename(parent=win,filetypes=[("Music","*.wav *.mp3 *.flac *.ogg *.m4a")])
            if not path: return
            win.destroy()
            if not self.workspace:
                self.workspace = tempfile.TemporaryDirectory(prefix="orbit-music-")
            dest = Path(self.workspace.name)/(uuid.uuid4().hex+".wav")
            def done():
                self.music = dest
                self.track_name = f"{Path(path).name}  {n:+d}ms"
                self.settings.configure(text=f"♫ 음원 적용 {n:+d}ms  ·  설정")
            self.app.start(["concert-audio","--source",path,"--out",str(dest),"--offset",str(n),
                            "--duration",str(self.info["duration"])],done)
        def reset():
            self.music = None
            self.track_name = ""
            self.settings.configure(text="음원 동기화 · UE 내보내기" if self.folder else "♫ 기본 음악 · 음원 동기화")
            win.destroy()
        button(panel,"음원 선택 및 적용",attach,PINK,DARK).pack(fill="x")
        button(panel,"기본값 복원",reset,WHITE,MUTED).pack(fill="x")
        if self.folder:
            label(panel,"Unreal Engine 5.8",13,True,PINK).pack(fill="x",pady=(14,5))
            choices = [("정면","front",None),("객석 2층","balcony",None),("무대 위","above",None)]
            choices.extend(("멤버 "+k+" 팔로우","follow",k) for k in self.info["tracks"])
            combo = ttk.Combobox(panel,state="readonly",values=[v[0] for v in choices])
            combo.current(0)
            combo.pack(fill="x",pady=6)
            def export():
                _,view,member = choices[combo.current()]
                win.destroy()
                self.export(view,member)
            button(panel,"현재 음원과 카메라로 UE 패키지 생성",export,DARK,INK).pack(fill="x")
            label(panel,"별도 UE 프로젝트에서 가져오세요. 새 레벨이 열립니다.",9,color=MUTED).pack(fill="x",pady=5)
        win.grab_set()

    def export(self,view,member):
        out = self.app.library/"renders"/("Concert_"+uuid.uuid4().hex[:10])
        args = ["concert-ue","--take",str(self.take),"--stage",str(self.folder),
                "--out",str(out),"--view",view]
        if member is not None: args += ["--member",str(member)]
        if self.music: args += ["--music",str(self.music)]
        def done():
            self.app.append('UE 5.8  ·  py "'+(out/"import_concert.py").as_posix()+'"')
            self.app.status.set("UE 패키지 생성 완료 · 작업 기록에서 가져오기 명령을 확인하세요.")
            webbrowser.open(out.as_uri())
        self.app.start(args,done)

    def ue_panel(self):
        url = self.link.get()
        win = tk.Toplevel(self.page,bg=WHITE)
        win.title("Orbit Concert · UE 5.8")
        win.transient(self.app.root)
        panel = frame(win,WHITE,padx=24,pady=18)
        panel.pack()
        label(panel,"UE 5.8  ·  가상 공연장",15,True,PINK).pack(anchor="w")
        views = {"무대 정면":"front","객석 2층":"balcony"}
        if self.surround:
            views.update({"무대 측면":"wing","무대 후면":"back","자동 회전 · 12초":"orbit"})
        views["원본 전체 · 무대 끄기"] = "raw"
        label(panel,"시작 시점",10,True).pack(anchor="w",pady=(16,4))
        choice = ttk.Combobox(panel,state="readonly",values=list(views),width=36)
        choice.pack(fill="x")
        choice.current(0)
        label(panel,"공연자 영역 반경 (m)",10,True).pack(anchor="w",pady=(14,0))
        radius = tk.Scale(panel,from_=.4,to=4,resolution=.1,orient="horizontal",
                          bg=WHITE,fg=INK,highlightthickness=0,length=340)
        radius.set(1.4)
        radius.pack(fill="x")
        choice.bind("<<ComboboxSelected>>",lambda _:radius.configure(
            state="disabled" if views[choice.get()]=="raw" else "normal"))
        label(panel,"빈 레벨의 원점에 임시 무대를 만듭니다.\n수동 시점은 우클릭 + WASD · 같은 명령으로 종료"+
              ("" if self.surround else "\n단방향 입력은 뒤쪽 정보가 없습니다."),10,color=MUTED).pack(anchor="w",pady=14)
        spatial = tk.BooleanVar(win,value=False)
        if self.ue_audio:
            tk.Checkbutton(panel,text="UE 공간 음향 · Windows 스테레오",variable=spatial,
                           bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w",pady=6)
        def copy():
            script = Path(__file__).resolve().parents[1]/"unreal/concert_cloud.py"
            command = f'py "{script.as_posix()}" "{url}" {views[choice.get()]} {radius.get():.1f}'
            if spatial.get():
                command += " spatial"
            win.destroy()
            if self.broadcasting and url==self.link.get():
                self.page.clipboard_clear()
                self.page.clipboard_append(command)
                self.app.status.set("UE 5.8 출력 로그 콘솔에 붙여넣으세요. LiDAR Point Cloud 플러그인이 필요합니다.")
        button(panel,"UE 수신 명령 복사",copy,PINK,DARK).pack(fill="x")
        win.grab_set()

    def live_options(self):
        if self.broadcasting:
            self.ue_panel()
            return
        win = tk.Toplevel(self.page,bg=WHITE)
        win.title("Orbit Concert · 실시간 3D 송출")
        win.transient(self.app.root)
        panel = frame(win,WHITE,padx=24,pady=18)
        panel.pack()
        label(panel,"실시간 3D 송출",15,True,PINK).pack(fill="x")
        label(panel,"접속 범위   ·   "+self.host.get(),10,True).pack(fill="x",pady=8)
        label(panel,"송출을 시작하면 관객에게 3D 무대가 전달됩니다.\n입력 장치를 선택하면 관람방에 소리가 송출됩니다.",
              10,color=MUTED).pack(fill="x")
        track = tk.BooleanVar(value=self.people.get())
        tk.Checkbutton(panel,text="ZED 신체 추적 · 멤버 팔로우",variable=track,
                       state="disabled" if self.people.get() else "normal",
                       bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w",pady=(14,5))
        label(panel,"공연 음향",10,True).pack(anchor="w",pady=(8,3))
        inputs = ttk.Combobox(panel,values=["소리 없음","테스트 음악"],state="readonly")
        inputs.pack(fill="x")
        inputs.current(0)
        def discover():
            from .live_sound import devices
            import subprocess
            try:
                names = devices()
                inputs.configure(values=["소리 없음","테스트 음악"]+names)
                inputs.current(0)
                status.configure(text=f"입력 {len(names)}개 · 장치를 목록에서 선택하세요")
            except (OSError,subprocess.SubprocessError):
                status.configure(text="장치 검색 실패 · FFmpeg 설치를 확인하세요")
        button(panel,"Windows 입력 장치 찾기",discover,DARK,INK).pack(fill="x",pady=4)
        status = label(panel,"UE 수신 설정에서 공간 음향도 선택할 수 있습니다.",10,color=MUTED)
        status.pack(anchor="w")
        delay = tk.Scale(panel,from_=-150,to=150,resolution=10,orient="horizontal",
                         label="소리 지연 (ms)",bg=WHITE,fg=INK,highlightthickness=0)
        delay.pack(fill="x",pady=(0,10))
        def begin(key):
            follow = track.get()
            extra = ["--test-audio"] if inputs.current()==1 else (
                ["--audio-device="+inputs.get()] if inputs.current()>1 else [])
            if extra:
                extra += ["--audio-offset",str(delay.get())]
            win.destroy()
            self.broadcast(key,follow,extra)
        button(panel,"ZED 2i 생중계 시작",lambda:begin(None),PINK,DARK).pack(fill="x")
        key = self.selected()
        label(panel,"리허설 입력   ·   "+(Path(key).name if key else "테이크를 선택하세요"),
              10,True,wraplength=365).pack(fill="x",pady=(18,5))
        trial = button(panel,"저장 테이크로 송출 리허설",lambda:begin(key),DARK,PINK)
        trial.pack(fill="x")
        if not key: trial.configure(state="disabled")
        win.grab_set()

    def broadcast(self,key,track=False,audio_args=()):
        if self.room or self.app.proc or self.app.live_proc: return
        host = "127.0.0.1" if self.host.current()==0 else self.host.get()
        args = ["concert-live","--host",host,"--title="+self.title.get()]
        args.extend(audio_args)
        if self.people.get():
            args.append("--people")
        if self.enhance.get():
            args += ["--detail"]
        if key:
            args += ["--take",str(self.app.library/key)]
        elif track:
            args += ["--track"]
        self.broadcasting = True
        self.state.configure(text="입력 준비 중")
        self.app.start(args)
        if not self.app.proc:
            self.finished()

    def progress(self,info):
        if not self.broadcasting or self.stopping: return
        if info["kind"]=="ready":
            self.surround = info.get("surround",False)
            self.ue_audio = info.get("audio",False)
            self.link.set(info["url"])
            self.state.configure(text="●   "+("리허설" if info["source"]=="rehearsal" else "ZED LIVE"))
            self.controls()
            self.visit()
        elif info["kind"]=="stats":
            suffix = {"lost":"  ·  음향 입력 끊김","on":"  ·  음향 ON","waiting":"  ·  음향 대기"}.get(info.get("sound"),"")
            self.detail.configure(text="{fps} fps   ·   {points:,}점   ·   추적 {people}명   ·   변환 {ms} ms".format(**info)+suffix)

    def finished(self):
        self.link.set("")
        self.broadcasting = self.stopping = False
        self.state.configure(text="공연 준비")
        self.refresh()

    def open(self):
        if not self.prepared or self.room: return
        try:
            self.room = Room(self.folder,self.title.get(),"127.0.0.1" if self.host.current()==0 else self.host.get(),
                             audio=self.music.read_bytes() if self.music else None)
        except (OSError,ValueError) as exc:
            self.app.status.set(str(exc))
            return
        self.link.set(self.room.url)
        self.state.configure(text="●   관람방 운영 중")
        self.controls()
        self.visit()

    def visit(self):
        if self.link.get(): webbrowser.open(self.link.get())

    def invite(self):
        if self.link.get():
            self.page.clipboard_clear()
            self.page.clipboard_append(self.link.get())
            self.app.status.set("초대 링크를 복사했습니다.")

    def stop(self):
        if self.broadcasting and self.app.proc:
            self.stopping = True
            self.state.configure(text="송출 종료 중")
            self.controls()
            try:
                self.app.proc.stdin.write("q\n")
                self.app.proc.stdin.flush()
            except (OSError,ValueError):
                pass
            return
        if self.room:
            self.room.close()
            self.room = None
            self.link.set("")
            self.state.configure(text="공연 준비")
            self.controls()
