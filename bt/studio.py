"""Desktop studio layout and take contact sheet."""
import math
from pathlib import Path
from time import monotonic
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from PIL import Image, ImageTk

PAPER = "#111316"
WHITE = "#1c1f24"
INK = "#edf0f6"
MUTED = "#adb4c0"
LIME = "#bca8ff"
LINE = "#363a42"
DARK = "#090b0e"
FONT = "Malgun Gothic"


def label(parent, text, size=10, bold=False, color=INK, **kwargs):
    return tk.Label(parent, text=text, anchor="w", bg=parent["bg"], fg=color,
                    font=(FONT, size, "bold" if bold else "normal"), **kwargs)


def frame(parent, color=None, **kwargs):
    return tk.Frame(parent, bg=color or parent["bg"], **kwargs)


def button(parent, text, command, bg=WHITE, fg=INK, padx=13, pady=7):
    b = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, relief="flat",
                  borderwidth=0, highlightthickness=0, activebackground="#6651ad",
                  activeforeground="white", cursor="hand2", padx=padx, pady=pady,
                  font=(FONT, 10, "bold"), disabledforeground="#78808e")
    b.bind("<Enter>", lambda e: b.configure(bg="#635699") if b["state"] == "normal" else None)
    b.bind("<Leave>", lambda e: b.configure(bg=bg))
    return b


class Studio:
    def __init__(self, app):
        self.app = app
        root = app.root
        root.title("Orbit Studio · 3D 재생성")
        root.geometry("1140x740")
        self.clip = None
        self.play_timer = None
        self.current = 0
        self.camera = 0
        self.thumbs = []
        self.names = []
        style = ttk.Style(root)
        style.theme_use("clam")
        for key in ("TCombobox","TSpinbox","TEntry"):
            style.configure(key,fieldbackground="#292e36",foreground=INK,arrowcolor=INK,
                            background="#292e36",bordercolor=LINE,lightcolor=LINE,darkcolor=LINE,
                            padding=5,insertcolor=INK)
            style.map(key,fieldbackground=[("readonly","#292e36")],
                      selectbackground=[("readonly","#292e36")],selectforeground=[("readonly",INK)])
        root.option_add("*TCombobox*Listbox.background","#292e36")
        root.option_add("*TCombobox*Listbox.foreground",INK)
        root.option_add("*TCombobox*Listbox.selectBackground","#625299")
        root.minsize(1000, 680)
        root.configure(bg=PAPER)
        self.still = self.photo = None
        self.details = ""
        self.processing = []
        self.preferences = None

        mast = frame(root, WHITE, height=66)
        mast.pack(fill="x")
        logo = tk.Canvas(mast, width=44, height=44, bg=WHITE, highlightthickness=0)
        logo.pack(side="left", padx=(24,8), pady=10)
        for offset in (0,6,12):
            logo.create_oval(3+offset,9,28+offset,34,outline=LIME,width=2)
        tk.Label(mast,text="Orbit Studio",font=("Segoe UI",19,"bold"),bg=WHITE,fg=INK).pack(side="left")
        self.tabs = []
        for i,title in enumerate(("3D 재생성","가상 콘서트")):
            tab = button(mast,title,lambda n=i:self.switch(n),DARK,INK)
            tab.pack(side="left",padx=(24 if not i else 4,0))
            self.tabs.append(tab)
        self.tools = mast = frame(mast,WHITE)
        mast.pack(side="right")
        from .training_studio import open_studio
        button(mast,"AI 학습",lambda:open_studio(app),DARK,LIME).pack(side="right",padx=4)
        button(mast,"하이라이트",app.open_library,DARK,LIME).pack(side="right",padx=4)
        from .canon_ui import settings
        rear = self.action(mast,"후면 통합",lambda:app.process("rear-fusion"),DARK,LIME)
        rear.pack(side="right",padx=4)
        self.rear_button = rear
        self.processing.append(rear)
        self.action(mast,"CR-N300",lambda:settings(app),DARK,LIME).pack(side="right",padx=6)
        self.action(mast,"장치 진단",lambda:app.start(["doctor"]),WHITE,INK).pack(side="right",padx=20)
        self.rebuild = body = frame(root)
        body.pack(fill="both", expand=True, padx=24, pady=(18,12))
        body.columnconfigure(0,weight=1)
        body.rowconfigure(0,weight=1)
        left = frame(body)
        left.grid(row=0,column=0,sticky="nsew",padx=(0,16))
        top = frame(left)
        top.pack(fill="x",pady=(0,8))
        label(top,"테이크",11,True).pack(side="left",padx=(0,10))
        app.take = tk.StringVar()
        app.combo = ttk.Combobox(top,state="readonly",font=(FONT,10),width=22)
        app.combo.pack(side="left",fill="x",expand=True)
        app.combo.bind("<<ComboboxSelected>>",lambda _:app.take.set(self.names[app.combo.current()]))
        self.action(top,"테이크 검사",self.review,WHITE,LIME).pack(side="left",padx=3)
        self.action(top,"폴더 열기  ↗",app.choose_take,PAPER).pack(side="left",padx=6)
        self.angles = ttk.Combobox(top,state="readonly",width=10)
        self.angles.pack(side="right")
        self.angles.bind("<<ComboboxSelected>>",lambda _:self.switch_camera())
        self.canvas = tk.Canvas(left,bg=DARK,highlightthickness=0,width=330,height=170)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",lambda e:self.draw())
        transport = frame(left,WHITE)
        transport.pack(fill="x")
        self.clock = label(transport,"",10,True,LIME)
        self.clock.pack(side="left",padx=12)
        button(transport,"◀",lambda:self.seek(self.current-1)).pack(side="left")
        self.play_button = button(transport,"재생",self.play)
        self.play_button.pack(side="left")
        button(transport,"▶",lambda:self.seek(self.current+1)).pack(side="left")
        self.pin = button(transport,"정지점 지정",self.mark,"#393150",LIME)
        self.pin.pack(side="right",padx=6)
        layers = self.action(transport,"객체 분리 β",lambda:app.process("object-layers"),WHITE,LIME)
        self.single_actions = [layers]
        layers.pack(side="right")
        self.processing.append(layers)
        self.position = label(transport,"",9,color=MUTED)
        self.position.pack(side="right",padx=5)
        self.strip = tk.Canvas(left, height=76,width=100,bg=WHITE,highlightthickness=0,cursor="hand2")
        self.strip.pack(fill="x",pady=(2,12))
        self.strip.bind("<Configure>",lambda _:self.draw_strip())
        for event in ("<Button-1>","<B1-Motion>"):
            self.strip.bind(event,self.scrub)
        self.canvas.bind("<Button-1>",lambda _:self.play())
        root.bind("<space>",lambda e:self.shortcut(e,self.play))
        root.bind("<Left>",lambda e:self.shortcut(e,lambda:self.seek(self.current-1)))
        root.bind("<Right>",lambda e:self.shortcut(e,lambda:self.seek(self.current+1)))
        root.bind("<Key-f>",lambda e:self.shortcut(e,self.mark))
        tools = frame(left,WHITE)
        tools.pack(fill="x")
        for text,mode in (("불릿타임 보기  ↗","web"),("AI 채우기","ai"),("MP4 저장","video"),("3D 통합","fusion"),("Unreal 출력","ue"),("UE 렌더","render-fusion"),("AI 리그 β","virtual-rig")):
            b = self.action(tools,text,lambda m=mode:app.process(m),LIME if mode=="web" else WHITE,DARK if mode=="web" else INK)
            if mode=="virtual-rig":
                self.single_actions.append(b)
            b.configure(padx=6)
            b.pack(side="left",expand=True,fill="x",ipady=4)
            self.processing.append(b)

        rail = frame(body,WHITE,padx=16,pady=16)
        rail.grid(row=0,column=1,sticky="ns")
        from .camera_profiles import PROFILES,configure_capture,choose_render
        label(rail,"촬영 구성",12,True).pack(fill="x")
        self.profile = ttk.Combobox(rail,values=PROFILES,width=24,state="readonly")
        self.profile.current(0)
        self.profile.pack(fill="x",pady=(3,0))
        self.profile.bind("<<ComboboxSelected>>",lambda _:configure_capture(app,self.profile.get()))
        app.seconds = tk.StringVar(value="3")
        app.resolution = tk.StringVar(value="HD720")
        app.camera_fps = tk.StringVar(value="30")
        app.calib = tk.StringVar()
        app.rig = tk.BooleanVar()
        app.ue_preview = tk.BooleanVar()
        app.track_body = tk.BooleanVar()
        app.freeze = tk.StringVar()
        app.ai = tk.BooleanVar()
        app.front_depth = tk.BooleanVar()
        app.temporal = tk.BooleanVar()
        app.expand_rig = tk.BooleanVar()
        app.quality_passes = tk.StringVar(value="0")
        settings = frame(rail)
        settings.pack(fill="x",pady=(12,14))
        label(settings,"촬영 길이 (초)",9,color=MUTED).pack(side="left")
        ttk.Spinbox(settings,from_=1,to=60,width=4,textvariable=app.seconds).pack(side="right")
        formats = frame(rail)
        formats.pack(fill="x",pady=(0,10))
        ttk.Combobox(formats,textvariable=app.resolution,width=9,values=("VGA","HD720","HD1080","HD2K"),state="readonly").pack(side="left",expand=True,fill="x")
        label(formats," fps ",9,color=MUTED).pack(side="right")
        fps = ttk.Combobox(formats,textvariable=app.camera_fps,width=4,state="readonly")
        fps.pack(side="right",padx=(6,0))
        def rates(*_):
            choices = {"HD720":("15","30","60"),"HD1080":("15","30"),
                       "HD2K":("15",),"VGA":("15","30","60")}[app.resolution.get()]
            fps.configure(values=choices)
            app.camera_fps.set("15" if app.resolution.get() in ("HD2K","VGA") else "30")
        app.resolution.trace_add("write",rates)
        rates()
        first_capture = len(app.buttons)
        self.direct_capture = self.action(rail,"●   ZED 촬영",lambda:app.capture("capture"),"#ff786f",DARK)
        self.direct_capture.pack(fill="x",ipady=3)
        self.action(rail,"합성 장면으로 연습",lambda:app.capture("mock"),"#2b3038").pack(fill="x",pady=(6,12))
        frame(rail,LINE,height=1).pack(fill="x")
        label(rail,"인스턴트 리플레이",11,True).pack(fill="x",pady=(10,5))
        self.action(rail,"LIVE DIRECTOR · 시작",lambda:app.capture("replay"),"#2b3038").pack(fill="x")
        self.capture_buttons = app.buttons[first_capture:]
        self.auto = tk.BooleanVar(value=True)
        tk.Checkbutton(rail,text="저장 후 자동 불릿타임",variable=self.auto,bg=WHITE,fg=INK,
                       selectcolor=DARK,activebackground=WHITE,activeforeground=LIME).pack(anchor="w")
        self.show_live = button(mast,"LIVE 모니터",lambda:app.monitor.window.deiconify(),WHITE,LIME)
        self.show_live.pack(side="right")
        replay = frame(rail)
        replay.pack(fill="x",pady=4)
        app.save_button = button(replay,"최근 구간 저장",lambda:app.signal("\n"),padx=6)
        app.stop_button = button(replay,"종료",lambda:app.signal("q\n"),padx=8)
        app.save_button.pack(side="left")
        app.stop_button.pack(side="right")
        frame(rail,LINE,height=1).pack(fill="x",pady=8)
        self.mark_label=label(rail,"정지점   중앙",10,True,LIME)
        self.mark_label.pack(fill="x")
        render = self.action(rail,"카메라별 렌더  ↗",lambda:choose_render(app),LIME,DARK)
        render.pack(fill="x",pady=6)
        self.processing.append(render)
        app.freeze.trace_add("write",lambda *_:self.update_mark())
        button(rail,"촬영 · 출력 설정",self.options,bg=WHITE).pack(side="bottom",fill="x")

        self.footer = footer = frame(root,"#1c1f24")
        footer.pack(fill="x")
        app.status = tk.StringVar(value="촬영 준비")
        label(footer,"",9,textvariable=app.status,wraplength=610).pack(side="left",padx=24,pady=7)
        self.logwin=tk.Toplevel(root)
        self.logwin.withdraw()
        self.logwin.title("Orbit Studio · 작업 기록")
        self.logwin.geometry("750x330")
        self.logwin.protocol("WM_DELETE_WINDOW",self.logwin.withdraw)
        app.log=ScrolledText(self.logwin,state="disabled",bg=DARK,fg=INK,font=("Consolas",10),wrap="word",padx=12,pady=12)
        app.log.pack(fill="both",expand=True)
        button(footer,"작업 기록  ↗",self.logwin.deiconify,bg="#1c1f24").pack(side="right",padx=12)
        from .concert_ui import Concert
        self.concert = Concert(app)
        self.mode = 0
        self.tabs[0].configure(bg=LIME,fg=DARK)
        self.tabs[0].bind("<Leave>",lambda _:self.tabs[0].configure(bg=LIME))
        app.take.trace_add("write",lambda *_:self.selection())

    def switch(self,n):
        if n==self.mode:
            return
        if self.app.live_proc or self.concert.broadcasting:
            self.app.status.set("LIVE 종료 후 메뉴를 전환하세요.")
            return
        self.mode = n
        self.pause()
        for i,b in enumerate(self.tabs):
            color = ("#ff679f" if i else LIME) if i==n else DARK
            b.configure(bg=color,fg=DARK if i==n else INK)
            b.bind("<Leave>",lambda _,w=b,c=color:w.configure(bg=c))
        if n:
            self.rebuild.pack_forget()
            self.tools.pack_forget()
            self.concert.page.pack(before=self.footer,fill="both",expand=True,padx=24,pady=16)
            self.concert.refresh()
        else:
            self.concert.page.pack_forget()
            self.tools.pack(side="right")
            self.rebuild.pack(before=self.footer,fill="both",expand=True,padx=24,pady=(18,12))
        self.app.root.title("Orbit Studio · "+self.tabs[n]["text"])

    def action(self,parent,text,fn,bg=WHITE,fg=INK):
        b=button(parent,text,fn,bg,fg)
        self.app.buttons.append(b)
        return b

    def set_takes(self,names):
        self.names=names
        self.concert.names(names)
        self.app.combo["values"]=[Path(n).name for n in names]

    def selection(self):
        from .bundle import Take
        self.pause()
        a=self.app
        self.clip=self.still=None
        self.thumbs=[]
        self.details=""
        self.camera=0
        self.clock.configure(text="")
        self.position.configure(text="")
        self.draw_strip()
        self.angles.set("")
        self.angles["values"]=()
        a.freeze.set("")
        a.ai.set(False)
        a.front_depth.set(False)
        a.temporal.set(False)
        a.expand_rig.set(False)
        if a.take.get():
            a.combo.current(self.names.index(a.take.get()))
            try:
                take=Take.load(a.library / a.take.get())
                if not take.cameras or not take.frame_count:
                    raise ValueError("Empty take")
                self.clip=take
                self.angles["values"]=["CAM %02d"%(i+1) for i in range(len(take.cameras))]
                self.angles.current(0)
                marker = take.extra.get("capture", {}).get("event_frame")
                if isinstance(marker, int) and 0 <= marker < take.frame_count:
                    a.freeze.set(str(marker))
                self.current=int(a.freeze.get() or take.frame_count//2)
                self.switch_camera()
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                self.details="미리보기를 읽을 수 없습니다."
        self.update_mark()
        self.draw()
        a.controls()

    def review(self):
        if not self.clip:
            self.app.status.set("검사할 테이크를 먼저 선택하세요.")
            return
        from .take_review_ui import Review
        return Review(self)

    def switch_camera(self):
        self.pause()
        if not self.clip: return
        self.canvas.focus_set()
        self.camera=self.angles.current()
        cam=self.clip.cameras[self.camera]
        self.details="%d × %d     /     %g fps     /     %d 프레임"%(cam.width,cam.height,self.clip.fps,self.clip.frame_count)
        self.thumbs=[]
        for i in range(10):
            try:
                image=self.read(round(i*(self.clip.frame_count-1)/9))
                image.thumbnail((148,60))
            except (OSError,ValueError):
                image=None
            self.thumbs.append(image)
        self.seek(self.current)
        self.draw_strip()

    def read(self,index):
        path=self.clip.frame_path(self.clip.cameras[self.camera].id,index,"rgb")
        with Image.open(path) as image:
            return image.convert("RGB")

    def shortcut(self,event,fn):
        if self.mode: return
        if event.widget.winfo_class() in ("TEntry","TSpinbox","Button","Text","TCombobox"): return
        fn()
        return "break"

    def seek(self,index,playing=False):
        if not playing: self.pause()
        if not self.clip: return
        self.current=max(0,min(index,self.clip.frame_count-1))
        try:
            self.still=self.read(self.current)
        except (OSError,ValueError):
            self.still=None
            self.app.status.set("프레임을 읽을 수 없습니다.")
            self.pause()
        ms=round(1000*self.current/max(1,self.clip.fps))
        self.clock.configure(text="%02d:%02d.%03d"%(ms//60000,ms//1000%60,ms%1000))
        self.position.configure(text="F %04d"%self.current)
        self.draw()
        self.cursor()

    def pause(self):
        if self.play_timer is not None:
            self.app.root.after_cancel(self.play_timer)
            self.play_timer=None
        self.play_button.configure(text="재생")

    def play(self):
        if not self.clip: return
        if self.play_timer is not None:
            self.pause()
            return
        fps=max(1,self.clip.fps)
        first=0 if self.current==self.clip.frame_count-1 else self.current
        start=monotonic()
        self.play_button.configure(text="정지")
        def tick():
            index=first+int((monotonic()-start)*fps)
            self.seek(index,True)
            if self.current==self.clip.frame_count-1 or self.still is None:
                self.pause()
            else:
                self.play_timer=self.app.root.after(max(1,round(1000/fps)),tick)
        tick()

    def mark(self):
        if self.clip:
            self.pause()
            self.app.freeze.set(str(self.current))

    def update_mark(self):
        text=self.app.freeze.get().strip()
        from .camera_profiles import DUAL,recorded
        self.has_rear = False
        if self.clip:
            try:
                index = int(text or self.clip.frame_count//2)
                self.has_rear = DUAL in recorded(self.clip,index)
            except (ValueError,TypeError):
                pass
        self.rear_button.configure(state="normal" if self.has_rear and not self.app.proc else "disabled")
        self.mark_label.configure(text="정지점    "+(text or "중앙"))
        self.cursor()

    def scrub(self,event):
        if self.clip:
            self.canvas.focus_set()
            self.seek(round(event.x*(self.clip.frame_count-1)/max(1,self.strip.winfo_width()-1)))

    def draw_strip(self):
        c=self.strip
        c.delete("all")
        self.tiles=[]
        w=c.winfo_width()/10
        for i,img in enumerate(self.thumbs):
            if img:
                tile=ImageTk.PhotoImage(img.resize((max(1,int(w)-1),46)))
                self.tiles.append(tile)
                c.create_image(i*w,16,image=tile,anchor="nw")
        self.cursor()

    def cursor(self):
        c=self.strip
        c.delete("marker")
        if not self.clip: return
        scale=(c.winfo_width()-2)/max(1,self.clip.frame_count-1)
        try:
            pin=int(self.app.freeze.get().strip() or self.clip.frame_count//2)
            c.create_polygon(pin*scale-6,3,pin*scale+6,3,pin*scale,14,fill=LIME,tags="marker")
        except ValueError:
            pass
        x=self.current*scale+1
        c.create_line(x,14,x,67,width=2,fill="white",tags="marker")

    def draw(self):
        c=self.canvas
        w,h=c.winfo_width(),c.winfo_height()
        if min(w,h)<5: return
        c.delete("all")
        if self.still is not None:
            img=self.still.copy()
            scale=min(w/img.width,max(1,h-36)/img.height)
            img=img.resize((max(1,int(img.width*scale)),max(1,int(img.height*scale))))
            self.photo=ImageTk.PhotoImage(img)
            c.create_image(w/2,(h-32)/2,image=self.photo)
        else:
            # Perspective rings form a continuous orbit in the empty monitor.
            for i in range(34):
                t=i/33
                theta=-.65+.93*t
                cx=w*(.44+.23*t)
                cy=h*(.48-.09*t)
                rx=min(w*.33,h*.59)
                ry=rx*(.28+.13*t)
                coords=[]
                for j in range(91):
                    q=j*math.tau/90
                    x,y=rx*math.cos(q),ry*math.sin(q)
                    coords.extend((cx+x*math.cos(theta)-y*math.sin(theta),cy+x*math.sin(theta)+y*math.cos(theta)))
                color="#%02x%02x%02x"%(int(57+124*t),int(56+100*t),int(85+165*t))
                c.create_line(coords,fill=color,width=1)
        c.create_rectangle(0,h-34,w,h,outline="",fill="#14161b")
        c.create_text(14,h-17,text=self.details or "촬영하거나 기존 테이크를 열어보세요.",anchor="w",fill="#afb6c2",font=(FONT,9))

    def options(self):
        if self.preferences and self.preferences.winfo_exists():
            self.preferences.lift()
            return
        a=self.app
        win=self.preferences=tk.Toplevel(a.root)
        win.title("촬영 · 출력 설정")
        win.transient(a.root)
        panel=frame(win,WHITE,padx=20,pady=16)
        panel.pack(fill="both",expand=True)
        label(panel,"촬영 설정",14,True).pack(fill="x")
        label(panel,"ZED 해상도",9,color=MUTED).pack(fill="x",pady=(8,2))
        ttk.Combobox(panel,textvariable=a.resolution,values=("VGA","HD720","HD1080","HD2K"),state="readonly").pack(fill="x")
        def copy_receiver(camera=False):
            path = Path(__file__).resolve().parents[1]/"unreal/orbit_live.py"
            win.clipboard_clear()
            win.clipboard_append('py "'+path.as_posix()+'"'+(" --camera" if camera else ""))
            a.status.set("UE 출력 로그에서 실행하세요. 임시 카메라를 만들고 종료 시 제거합니다." if camera else "UE 출력 로그의 콘솔에 붙여넣으세요. 다시 실행하면 연결을 종료합니다.")
        row = frame(panel)
        row.pack(fill="x",pady=4)
        tk.Checkbutton(row,text="LIVE · UE 5.8 동기 영상 전송",variable=a.ue_preview,bg=WHITE,fg=INK,selectcolor=DARK).pack(side="left")
        button(row,"UE 수신 명령 복사",copy_receiver,DARK,LIME).pack(side="right")
        lensrow = frame(panel)
        lensrow.pack(fill="x",pady=2)
        def lens_caption():
            count = len(getattr(a,"ue_lens_paths",()))
            lensbtn.configure(text=f"UE 렌즈 {count}개 해제" if count else "UE 후면 렌즈 JSON")
            camera_btn.configure(state="normal" if count else "disabled")
        def choose_lens():
            if getattr(a,"ue_lens_paths",None):
                a.ue_lens_paths = ()
            else:
                from .ue_lens import load_profiles
                from tkinter import filedialog, messagebox
                paths = filedialog.askopenfilenames(parent=win,filetypes=[("Lens JSON","*.json")])
                if not paths:
                    return
                try:
                    load_profiles(paths)
                    if sum(len(x) for x in paths)>4500:
                        raise ValueError("paths")
                except (OSError,ValueError,TypeError,IndexError,KeyError,OverflowError):
                    messagebox.showerror("UE 렌즈","해상도·ID·줌·초점과 파일 경로 길이를 확인하세요.",parent=win)
                    return
                a.ue_lens_paths = tuple(paths)
            lens_caption()
        lensbtn = button(lensrow,"",choose_lens,DARK,INK,9,4)
        lensbtn.pack(side="left")
        camera_btn = button(lensrow,"임시 카메라 수신 명령 복사",lambda:copy_receiver(True),DARK,LIME,9,4)
        camera_btn.pack(side="right")
        lens_caption()
        tk.Checkbutton(panel,text="LIVE · 관절 추적 360° (BODY_18)",variable=a.track_body,bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w")
        label(panel,"리그 캘리브레이션 (ZED360 JSON)",9,color=MUTED).pack(fill="x")
        row=frame(panel)
        row.pack(fill="x")
        ttk.Entry(row,textvariable=a.calib,width=32).pack(side="left",fill="x",expand=True)
        button(row,"찾기",a.choose_calib).pack(side="right")
        label(panel,"출력 설정",14,True).pack(fill="x",pady=(14,4))
        label(panel,"정지 프레임 (비워 두면 중앙)",9,color=MUTED).pack(fill="x")
        ttk.Entry(panel,textvariable=a.freeze).pack(fill="x",pady=4)
        tk.Checkbutton(panel,text="고정 카메라 · 앞뒤 8프레임 깊이 통합",variable=a.temporal,bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w")
        tk.Checkbutton(panel,text="AI 리그 β · ±30° → ±45° 2단계 복원",variable=a.expand_rig,bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w")
        quality = frame(panel)
        quality.pack(fill="x",pady=4)
        label(quality,"AI 리그 보정 횟수 (0 = 끔)",9,color=MUTED).pack(side="left")
        ttk.Combobox(quality,textvariable=a.quality_passes,values=("0","1","2","3"),
                     width=4,state="readonly").pack(side="right")
        def refine_saved():
            win.destroy()
            a.process("refine-rig")
        button(panel,"저장된 리그만 보정 (최소 1회)",refine_saved,WHITE,INK).pack(fill="x")
        tk.Checkbutton(panel,text="3D 통합에 정면 MoGe 사용 (4 mm)",variable=a.front_depth,bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w")
        tk.Checkbutton(panel,text="MP4에 AI 결과 사용",variable=a.ai,bg=WHITE,fg=INK,selectcolor=DARK).pack(anchor="w")
        button(panel,"완료",win.destroy,LIME,DARK).pack(fill="x",pady=(12,0))
