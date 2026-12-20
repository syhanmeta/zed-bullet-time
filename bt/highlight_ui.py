"""Non-modal highlight desk for a second display."""
import os
import json
import io
import queue
import subprocess
import threading
from PIL import Image,ImageTk
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

from .studio import frame,button,label,WHITE,DARK,LIME,INK,MUTED,FONT


class Panel:
    def __init__(self,app):
        self.app,self.lib = app,app.highlights
        self.win = w = tk.Toplevel(app.root,bg=DARK)
        w.title("Orbit Studio   /   하이라이트")
        w.geometry("990x670")
        w.minsize(900,640)
        bar = frame(w,WHITE,padx=16,pady=14)
        bar.pack(fill="x")
        label(bar,"하이라이트",16,True,LIME).pack(side="left")
        button(bar,"UE 5.8 연결 명령 복사",self.copy,DARK,LIME).pack(side="right")
        button(bar,"경기 리허설",self.rehearse,LIME,DARK).pack(side="right",padx=6)
        button(bar,"MP4 등록",self.add,DARK,INK).pack(side="right",padx=6)
        button(bar,"이전 렌더 찾기",self.find,DARK,INK).pack(side="right")
        tools = frame(w,padx=16,pady=12)
        tools.pack(fill="x")
        self.filters = ["전체","송출 준비","송출 완료","★ 즐겨찾기"]
        self.filter = ttk.Combobox(tools,state="readonly",values=self.filters,width=14)
        self.filter.current(0)
        self.filter.pack(side="left")
        self.filter.bind("<<ComboboxSelected>>",lambda e:self.refresh())
        label(tools,"경기 · 제목 · 이벤트 검색",9,color=MUTED).pack(side="left",padx=10)
        self.search = ttk.Entry(tools,width=28)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>",lambda e:self.refresh())
        self.count = label(tools,"",10,True,LIME)
        self.count.pack(side="right")
        self.note = label(w,"송출 완료는 로컬 송신 프로그램의 정상 종료 기준입니다.",9,color=MUTED)
        self.note.pack(side="bottom",fill="x",padx=16,pady=9)
        area = frame(w)
        area.pack(fill="both",expand=True,padx=16)
        side = frame(area,WHITE,padx=14,pady=12)
        side.pack(side="right",fill="y",padx=(12,0))
        self.preview = tk.Canvas(side,width=224,height=126,bg=DARK,highlightthickness=0)
        self.preview.pack(pady=(0,8))
        self.images = queue.Queue()
        self.loading = False
        self.fields = {}
        for name,title in (("game","경기"),("title","제목 · 선수"),("event","이벤트")):
            label(side,title,9,color=MUTED).pack(anchor="w")
            field = ttk.Entry(side,width=28)
            field.pack(fill="x",pady=(2,7))
            self.fields[name] = field
        self.star = tk.BooleanVar(w)
        tk.Checkbutton(side,text="즐겨찾기",variable=self.star,bg=WHITE,fg=LIME,
            selectcolor=DARK,activebackground=WHITE,activeforeground=INK).pack(anchor="w")
        button(side,"정보 저장",self.save,DARK,INK).pack(fill="x",pady=6)
        button(side,"▶  미리보기",self.play,LIME,DARK).pack(fill="x")
        button(side,"원본 테이크 열기",self.restore,DARK,INK).pack(fill="x",pady=6)
        row = frame(side,WHITE)
        row.pack(fill="x")
        for p in ("NDI","Spout"):
            button(row,p+" 송출",lambda protocol=p:self.send(protocol),DARK,"#ffac96",6).pack(side="left",expand=True,fill="x")
        style = ttk.Style(w)
        style.layout("HL.Treeview.Heading",[
            ("Treeheading.cell",{"sticky":"nswe"}),
            ("Treeheading.padding",{"sticky":"nswe","children":[
                ("Treeheading.text",{"sticky":"we"})]})])
        style.configure("HL.Treeview.Heading",foreground=INK,background="#363741",padding=(0,7))
        style.configure("HL.Treeview",rowheight=34,background=WHITE,fieldbackground=WHITE,
                        foreground=INK,font=(FONT,10))
        style.map("HL.Treeview",background=[("selected","#514078")],foreground=[("selected","white")])
        columns = ("경기","시각","제목","출력","상태","횟수")
        self.table = table = ttk.Treeview(area,show="headings",columns=columns,selectmode="browse",style="HL.Treeview")
        for col,size in zip(columns,(102,72,188,70,97,48)):
            table.heading(col,text=col)
            table.column(col,width=size,minwidth=40,anchor="w")
        scroll = ttk.Scrollbar(area,command=table.yview)
        scroll.pack(side="right",fill="y")
        table.configure(yscrollcommand=scroll.set)
        table.pack(fill="both",expand=True)
        table.bind("<<TreeviewSelect>>",self.selected)
        table.bind("<Double-1>",lambda e:self.play())
        self.active = self.version = None
        self.poll()

    def poll(self):
        version = (self.lib.db.stat().st_mtime_ns,self.app.air)
        if version!=self.version:
            self.version = version
            self.refresh()
        if self.app.air or getattr(self,"was_air",False):
            self.note.configure(text=self.app.status.get())
        self.was_air = bool(self.app.air)
        self.win.after(700,self.poll)

    def refresh(self):
        rows = self.lib.rows(self.search.get(),("all","ready","aired","favorite")[self.filter.current()])
        self.items = {r["id"]:r for r in rows}
        table = self.table
        for key in table.get_children():
            if key not in self.items:
                table.delete(key)
        for i,r in enumerate(rows):
            key = r["id"]
            state = "송출 완료" if r["plays"] else "준비"
            if self.app.air and self.app.air[0]==key:
                state = "송출 처리 중"
            elif not self.lib.playable(r).is_file():
                state = "파일 없음"
            values = (r["game"],time.strftime("%H:%M:%S",time.localtime(r["created"])),
                      ("★ " if r["favorite"] else "")+r["title"],r["mode"],state,r["plays"])
            if table.exists(key):
                table.item(key,values=values)
            else:
                table.insert("",i,iid=key,values=values)
        self.count.configure(text=f"{len(rows)}개   ·   송출 {sum(r['plays'] for r in rows)}회")
        if not table.selection() and rows:
            table.selection_set(rows[0]["id"])
        self.selected()

    def selected(self,event=None):
        key = next(iter(self.table.selection()),None)
        if key==self.active:
            return
        self.active = key
        self.request_image()
        row = self.items.get(key,{})
        for name,field in self.fields.items():
            field.delete(0,"end")
            field.insert(0,row.get(name,""))
        self.star.set(bool(row.get("favorite")))

    def request_image(self):
        self.preview.delete("all")
        self.preview.create_text(112,63,text="ORBIT   /   REPLAY",fill=MUTED)
        if self.loading or not self.active:
            return
        self.loading = True
        key = self.active
        path = self.lib.playable(self.items[key])
        def read():
            data = None
            try:
                data = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(path),
                    "-frames:v","1","-vf","scale=224:126:force_original_aspect_ratio=decrease",
                    "-f","image2pipe","-vcodec","png","-"],timeout=4,stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            except (OSError,subprocess.SubprocessError):
                pass
            self.images.put((key,data))
        threading.Thread(target=read,daemon=True).start()
        self.win.after(75,self.receive_image)

    def receive_image(self):
        try:
            key,data = self.images.get_nowait()
        except queue.Empty:
            self.win.after(75,self.receive_image)
            return
        self.loading = False
        if key!=self.active:
            self.request_image()
        elif data:
            with Image.open(io.BytesIO(data)) as im:
                self.photo = ImageTk.PhotoImage(im,master=self.win)
            self.preview.delete("all")
            self.preview.create_image(112,63,image=self.photo)

    def save(self):
        if self.active:
            try:
                self.lib.update(self.active,**{k:f.get() for k,f in self.fields.items()},favorite=self.star.get())
                self.refresh()
                self.note.configure(text="정보를 저장했습니다.")
            except Exception as exc:
                self.note.configure(text=str(exc))

    def play(self):
        if self.active:
            try:
                os.startfile(str(self.lib.playable(self.items[self.active])))
            except OSError as exc:
                self.note.configure(text=str(exc))

    def send(self,protocol):
        if self.active and messagebox.askyesno("송출 확인",f"{self.items[self.active]['title']} 영상을 {protocol}로 1회 송출할까요?",parent=self.win):
            self.app.broadcast(protocol,self.lib.playable(self.items[self.active]))
            self.note.configure(text=self.app.status.get())

    def restore(self):
        if not self.active or self.app.proc:
            return
        r = self.items[self.active]
        source = Path(r["source"])
        if not r["source"] or not (source/"take.json").is_file():
            self.note.configure(text="원본 테이크를 찾지 못했습니다.")
            return
        try:
            name = str(source.relative_to(self.app.library.resolve()))
        except ValueError:
            name = str(source)
        if name not in self.app.ui.names:
            self.app.imported.add(source)
            name = str(source)
        self.app.refresh(name)
        if r["frame"] is not None and self.app.ui.clip and r["frame"]<self.app.ui.clip.frame_count:
            self.app.ui.seek(r["frame"])
            self.app.ui.mark()
        self.app.root.lift()

    def rehearse(self):
        if self.app.proc or getattr(self.app,"live_proc",None):
            self.note.configure(text="진행 중인 작업과 LIVE를 종료한 뒤 실행하세요.")
            return
        path = filedialog.askopenfilename(parent=self.win,filetypes=[("MP4","*.mp4")])
        if not path:
            return
        try:
            data = subprocess.check_output(["ffmpeg","-v","error","-protocol_whitelist","file,pipe",
                "-i",path,"-frames:v","1","-vf","scale=720:400:force_original_aspect_ratio=decrease",
                "-f","image2pipe","-vcodec","png","pipe:1"],timeout=8)
            image = Image.open(io.BytesIO(data))
        except (OSError,subprocess.SubprocessError):
            self.note.configure(text="영상 첫 화면을 읽을 수 없습니다. FFmpeg를 확인하세요.")
            return
        dialog = tk.Toplevel(self.win,bg=DARK)
        dialog.title("Orbit Studio   /   경기 리허설")
        label(dialog,"경기 리허설    ·    "+Path(path).name,13,True,LIME).pack(pady=10)
        canvas = tk.Canvas(dialog,width=image.width,height=image.height,highlightthickness=0)
        canvas.photo = ImageTk.PhotoImage(image,master=dialog)
        canvas.create_image(0,0,image=canvas.photo,anchor="nw")
        canvas.pack(padx=12)
        hint = label(dialog,"농구는 림 양 끝을 드래그하세요. 지정하지 않으면 점프만 감지합니다.",10,color=MUTED)
        hint.pack(pady=6)
        bar = frame(dialog)
        bar.pack(fill="x",padx=12,pady=10)
        sport = ttk.Combobox(bar,values=("농구","배구","댄스"),state="readonly",width=10)
        sport.current(0)
        sport.pack(side="left")
        court = tk.BooleanVar(master=dialog)
        tk.Checkbutton(bar,text="농구 분할 분석 + 공 추적 (실험)",variable=court,
                       bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left",padx=6)
        from .court_zone import ZonePicker
        picker = ZonePicker(canvas,hint)
        options = frame(dialog)
        options.pack(fill="x",padx=12,pady=(0,8))
        dynamic = tk.BooleanVar(master=dialog)
        pose = tk.BooleanVar(master=dialog)
        roles = tk.BooleanVar(master=dialog)
        sideline = tk.BooleanVar(master=dialog)
        teams = tk.BooleanVar(master=dialog)
        reid = tk.BooleanVar(master=dialog)
        recover = tk.BooleanVar(master=dialog)
        def enable_court():
            sport.current(0)
            court.set(True)
        def start_zone():
            dynamic.set(False)
            enable_court()
            picker.start()
        def select_pose():
            if pose.get():
                enable_court()
            else:
                sideline.set(False)
                teams.set(False)
                reid.set(False)
                recover.set(False)
        def select_reid():
            if reid.get():
                teams.set(True)
                select_tracking()
        def select_tracking():
            if not teams.get():
                reid.set(False)
            if sideline.get() or teams.get() or recover.get():
                pose.set(True)
                enable_court()
        tk.Checkbutton(options,text="관절 · 이동 추적",variable=pose,
                       command=select_pose,
                       bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        tk.Checkbutton(options,text="심판 제외 (실험)",variable=roles,
                       command=lambda: enable_court() if roles.get() else None,
                       bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left",padx=4)
        tk.Checkbutton(options,text="관중·벤치 제외 (실험)",variable=sideline,
                       command=select_tracking,bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        tk.Checkbutton(options,text="유니폼 팀 구분 (실험)",variable=teams,
                       command=select_tracking,bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        zone_bar = frame(dialog)
        zone_bar.pack(fill="x",padx=12,pady=(0,8))
        tk.Checkbutton(zone_bar,text="가림 후 ID 복원 (실험)",variable=reid,
                       command=select_reid,bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        tk.Checkbutton(zone_bar,text="선수 누락 복구 (실험)",variable=recover,
                       command=select_tracking,bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        def apply_zone(coords):
            start_zone()
            for x,y in zip(coords[::2],coords[1::2]):
                picker.add(x*image.width,y*image.height,image.width,image.height)
            hint.configure(text="추천 경계 적용 · 선수 발이 잘리면 영역을 해제하거나 네 점을 다시 지정하세요.")

        def detect_line():
            from .court_line import far_line,line_zone
            line = far_line(image)
            if line is None:
                hint.configure(text="목재 코트 경계가 불분명합니다. 기존 영역을 유지합니다. 필요하면 네 점을 지정하세요.")
                return
            coords = line_zone(line)
            preview = tk.Toplevel(dialog,bg=DARK)
            preview.title("Orbit Studio   /   첫 화면 경계 확인")
            preview.transient(dialog)
            label(preview,"고정 카메라 전용   ·   노란 점선은 추정 경계, 녹색 실선 아래가 분석 영역입니다.",10,color=INK).pack(pady=10)
            view = tk.Canvas(preview,width=image.width,height=image.height,highlightthickness=0)
            view.pack(padx=12)
            view.create_image(0,0,image=canvas.photo,anchor="nw")
            view.create_line(0,line[0]*image.height,image.width,line[1]*image.height,
                             width=2,fill="#ffcd60",dash=(6,4))
            view.create_line(0,coords[1]*image.height,image.width,coords[3]*image.height,
                             width=3,fill="#74e7bb")
            actions = frame(preview)
            actions.pack(fill="x",padx=12,pady=12)

            def close(accept=False):
                preview.destroy()
                dialog.grab_set()
                if accept:
                    apply_zone(coords)

            preview.protocol("WM_DELETE_WINDOW",close)
            preview.bind("<Escape>",lambda e:close())
            button(actions,"취소",close,DARK,INK).pack(side="left")
            button(actions,"분석 영역 적용",lambda:close(True),LIME,DARK).pack(side="right")
            preview.grab_set()

        def suggest_zone():
            from .court_suggest import load_zone
            source = filedialog.askopenfilename(parent=dialog,
                title="같은 고정 영상의 전체 화면 관절 분석 결과 선택",
                filetypes=[("Orbit Studio","tracks.jsonl")])
            if not source:
                return
            try:
                coords = load_zone(Path(source),Path(path))
            except (OSError,KeyError,TypeError,AttributeError,ValueError) as exc:
                hint.configure(text=str(exc)[:78] if type(exc) is ValueError else
                               "분석 파일을 확인하세요. tracks.jsonl이 필요합니다.")
                return
            if not messagebox.askyesno("고정 카메라 전용",
                    "같은 고정 영상인지 확인하세요. 화면 상단 %d%%를 제외할까요?\n"
                    "다른 영상이나 이동 카메라에서는 선수가 잘릴 수 있습니다."%
                    round(coords[1]*100),parent=dialog):
                return
            apply_zone(coords)
        line_bar = frame(dialog)
        line_bar.pack(fill="x",padx=12,pady=(0,8))
        def select_dynamic():
            if not dynamic.get():
                hint.configure(text="자동 추적 해제 · 전체 화면을 분석합니다.")
                return
            if (picker.coords or picker.active) and not messagebox.askyesno(
                    "영역 전환","기존 고정 영역을 해제하고 자동 추적으로 전환할까요?",parent=dialog):
                dynamic.set(False)
                return
            enable_court()
            picker.clear()
            hint.configure(text="목재 코트 상단을 추적합니다. 경계가 불분명하면 전체 화면을 사용합니다.")
        tk.Checkbutton(line_bar,text="동적 경계 추적 (실험)",variable=dynamic,
                       command=select_dynamic,bg=DARK,fg=LIME,selectcolor=WHITE).pack(side="left")
        button(line_bar,"첫 화면 라인 감지",detect_line,DARK,LIME).pack(side="left")
        button(line_bar,"영역 추천",suggest_zone,DARK,INK).pack(side="left",padx=4)
        button(line_bar,"코트 4점 지정",start_zone,DARK,INK).pack(side="left",padx=4)
        def clear_zone():
            dynamic.set(False)
            picker.clear()
        button(line_bar,"영역 해제",clear_zone,DARK,INK).pack(side="left")
        rim = []

        def select(e):
            if picker.active:
                picker.add(e.x,e.y,image.width,image.height)
                return
            a,b = canvas.start
            w,h = image.size
            if 8<=abs(e.x-a)<=w*.5 and 0<=e.x<=w and 0<=e.y<h:
                rim[:] = [(a+e.x)/(2*w),(b+e.y)/(2*h),abs(a-e.x)/w]
                canvas.delete("rim")
                canvas.create_oval(a,(b+e.y)/2-4,e.x,(b+e.y)/2+4,tags="rim",outline=LIME,width=3)
                hint.configure(text="림 지정 완료  ·  고정된 카메라 영상에서 사용하세요.")

        canvas.bind("<Button-1>",lambda e:setattr(canvas,"start",(e.x,e.y)))
        canvas.bind("<ButtonRelease-1>",select)

        def launch():
            if self.app.proc or self.app.live_proc:
                hint.configure(text="작업 종료 후 다시 시도하세요.")
                return
            if picker.active:
                hint.configure(text="네 모서리를 모두 지정하거나 영역을 해제하세요.")
                return
            if (pose.get() or roles.get() or dynamic.get() or picker.coords) and (not court.get() or sport.current()!=0):
                hint.configure(text="관절·심판·영역 설정에는 농구 분할 분석이 필요합니다.")
                return
            if court.get() and sport.current()==0:
                from .director_worker import court_weights,role_weights
                if roles.get() and not role_weights().is_file():
                    hint.configure(text="심판 분류기 파일이 없습니다. BT_ROLE_WEIGHTS를 확인하세요.")
                    return
                if not court_weights().is_file():
                    hint.configure(text="CourtNet 파일을 찾지 못했습니다. BT_COURT_WEIGHTS를 확인하세요.")
                    return
            out = self.lib.folder/"Rehearsals"/str(time.time_ns())
            args = ["rehearse","--video",path,"--out",str(out),"--clips","--audio",
                    "--sport",("basketball","volleyball","dance")[sport.current()]]
            if court.get() and sport.current()==0:
                args.append("--court")
                if pose.get():
                    args.append("--pose")
                if roles.get():
                    args.append("--roles")
                if teams.get():
                    args.append("--teams")
                if reid.get():
                    args.append("--reid")
                if recover.get():
                    args.append("--recover-players")
                if sideline.get():
                    args.append("--sideline")
                if dynamic.get():
                    args.append("--dynamic-court")
                if picker.coords:
                    args += ["--zone"]+list(map(str,picker.coords))
            if rim and sport.current()==0:
                args += ["--rim"]+list(map(str,rim))

            def complete():
                clips = sorted(out.glob("*/highlight.mp4"))
                for clip in clips:
                    self.lib.register(clip)
                self.app.append(str(out/"report.json"))
                if any(flag in args for flag in ("--teams","--recover-players","--dynamic-court")) and (out/"report.json").is_file():
                    report = json.loads((out/"report.json").read_text(encoding="utf8"))
                    if "--dynamic-court" in args:
                        stats = report["dynamic_court"]
                        self.app.append("동적 경계 적용 %d장 · 전체 화면 %d장"%
                                        (stats["active"],report["samples"]-stats["active"]))
                    if "--recover-players" in args:
                        self.app.append("선수 관측 복구 %d건"%report["recovered_players"])
                    if "--teams" in args:
                        counts = report.get("teams",{}).get("observations",{})
                        self.app.append("유니폼 관측 수 · A팀 %d · B팀 %d · 미분류 %d"%
                                        tuple(counts.get(k,0) for k in ("A","B","unknown")))
                    if "--reid" in args:
                        self.app.append("가림 후 ID 재연결 %d건"%
                                        report["teams"]["reconnections"])
                if self.win.winfo_exists():
                    self.refresh()
                    self.note.configure(text="리허설 완료 · 후보 %d건 등록"%len(clips))

            dialog.destroy()
            self.app.start(args,complete)

        def annotate():
            from .court_labels import LabelDesk
            dialog.destroy()
            LabelDesk(self.win,path,self.lib.folder)

        button(bar,"정답 표시",annotate,DARK,INK).pack(side="left")
        button(bar,"분석 후 후보 클립 등록",launch,LIME,DARK).pack(side="right")
        dialog.grab_set()

    def add(self):
        path = filedialog.askopenfilename(parent=self.win,filetypes=[("MP4","*.mp4")])
        if path:
            try:
                self.lib.register(path)
                self.refresh()
            except Exception as exc:
                self.note.configure(text=str(exc))

    def find(self):
        self.note.configure(text="기존 렌더 %d개 확인 · 중복 경로 제외"%self.lib.recover())
        self.refresh()

    def copy(self):
        script = Path(__file__).resolve().parents[1]/"unreal/highlight_library.py"
        self.win.clipboard_clear()
        self.win.clipboard_append('py "'+script.as_posix()+'" "'+self.lib.folder.as_posix()+'"')
        self.note.configure(text="UE 5.8 출력 로그 콘솔에서 실행하세요. 다시 실행하면 동기화가 종료됩니다.")
