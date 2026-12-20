"""Non-modal highlight desk for a second display."""
import os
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
