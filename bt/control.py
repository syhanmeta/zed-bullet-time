"""Local operator console for capture, replay, processing and preview."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import uuid
import webbrowser
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]


class Console:
    def __init__(self, root, capture_dir=None):
        import tkinter as tk
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText

        self.root = root
        self.library = capture_dir or Path.home() / "BulletTime" / "captures"
        self.imported = set()
        self.library.mkdir(exist_ok=True, parents=True)
        self.proc = self.server = None
        self.events = queue.Queue()
        self.buttons = []
        self.replay = False
        root.title("Bullet Time · 통합 컨트롤")
        root.geometry("840x640")
        root.minsize(680, 520)
        base = ttk.Frame(root, padding=18)
        base.pack(fill="both", expand=True)
        top = ttk.Frame(base)
        top.pack(fill="x")
        ttk.Label(top, text="불릿타임 컨트롤", font=("Malgun Gothic", 18, "bold")).pack(side="left")
        self.button(top, "장치 진단", lambda: self.start(["doctor"]))
        capture = ttk.LabelFrame(base, text="촬영", padding=10)
        capture.pack(fill="x", pady=8)
        opts = ttk.Frame(capture)
        opts.pack(fill="x")
        ttk.Label(opts, text="촬영 / 버퍼 길이 (초)").pack(side="left")
        self.seconds = tk.StringVar(value="3")
        ttk.Spinbox(opts, from_=1, to=60, textvariable=self.seconds, width=4).pack(side="left", padx=5)
        self.rig = tk.BooleanVar()
        ttk.Checkbutton(opts, text="멀티 ZED 리그", variable=self.rig).pack(side="left")
        self.calib = tk.StringVar()
        ttk.Entry(opts, textvariable=self.calib, width=28).pack(side="left", padx=4)
        self.button(opts, "캘리브레이션 파일", self.choose_calib)
        quality = ttk.Frame(capture)
        quality.pack(fill="x", pady=(6,0))
        ttk.Label(quality,text="ZED 해상도").pack(side="left")
        self.resolution = tk.StringVar(value="HD720")
        ttk.Combobox(quality, textvariable=self.resolution, values=("VGA","HD720","HD1080","HD2K"), width=9, state="readonly").pack(side="left", padx=5)
        row = ttk.Frame(capture)
        row.pack(fill="x", pady=(8,0))
        for label, mode in [("합성 촬영","mock"),("ZED 촬영","capture"),("리플레이 시작","replay")]:
            self.button(row, label, lambda m=mode: self.capture(m))
        self.save_button = ttk.Button(row, text="최근 구간 저장", command=lambda: self.signal("\n"))
        self.stop_button = ttk.Button(row, text="리플레이 종료", command=lambda: self.signal("q\n"))
        for b in (self.save_button, self.stop_button):
            b.pack(side="left", padx=3)
        takes = ttk.LabelFrame(base, text="테이크 · 처리", padding=10)
        takes.pack(fill="x")
        self.take = tk.StringVar()
        self.combo = ttk.Combobox(takes, textvariable=self.take, state="readonly")
        self.combo.pack(fill="x")
        open_row = ttk.Frame(takes)
        open_row.pack(fill="x")
        self.button(open_row, "테이크 폴더 열기", self.choose_take)
        line = ttk.Frame(takes)
        line.pack(fill="x", pady=8)
        ttk.Label(line, text="정지 프레임 (빈칸은 중앙)").pack(side="left")
        self.freeze = tk.StringVar()
        ttk.Entry(line, width=6, textvariable=self.freeze).pack(side="left", padx=6)
        self.ai = tk.BooleanVar()
        ttk.Checkbutton(line, variable=self.ai, text="MP4에 AI 결과 사용").pack(side="left")
        row = ttk.Frame(takes)
        row.pack(fill="x")
        for label, mode in [("불릿타임 보기","web"),("AI 채우기","ai"),("MP4 저장","video"),("Unreal 내보내기","ue")]:
            self.button(row, label, lambda m=mode: self.process(m))
        self.status = tk.StringVar(value="준비")
        ttk.Label(base, textvariable=self.status).pack(anchor="w", pady=8)
        self.log = ScrolledText(base, height=12, state="disabled", wrap="word", background="#18222b", foreground="#e2eef5")
        self.log.pack(fill="both", expand=True)
        self.refresh()
        self.controls()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.poll)

    def button(self, row, label, fn):
        from tkinter import ttk
        b = ttk.Button(row, text=label, command=fn)
        b.pack(side="left", padx=3)
        self.buttons.append(b)

    def choose_calib(self):
        from tkinter import filedialog
        p = filedialog.askopenfilename(filetypes=[("ZED360", "*.json")])
        if p:
            self.calib.set(p)

    def choose_take(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(initialdir=str(ROOT / "captures"))
        if folder:
            path = Path(folder)
            if not (path / "take.json").is_file():
                self.status.set("take.json이 있는 폴더를 선택하세요.")
                return
            self.imported.add(path)
            self.refresh(str(path))

    def refresh(self, preferred=None):
        files = list(self.library.glob("*/take.json")) + list(self.library.glob("*/*/take.json"))
        names = [str(p.parent.relative_to(self.library)) for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)]
        names.extend(str(p) for p in sorted(self.imported))
        self.combo["values"] = names
        self.take.set(preferred if preferred in names else self.take.get() if self.take.get() in names else next(iter(names), ""))

    def controls(self):
        for b in self.buttons:
            b.configure(state="disabled" if self.proc else "normal")
        for b in (self.save_button, self.stop_button):
            b.configure(state="normal" if self.proc and self.replay else "disabled")

    def capture(self, mode):
        try:
            seconds = int(self.seconds.get())
            if not 1 <= seconds <= 60:
                raise ValueError()
        except ValueError:
            self.status.set("촬영 길이는 1~60초 사이 정수입니다.")
            return
        name = mode + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:5]
        path = self.library / name
        if mode == "mock":
            args = ["mock","--width","320","--height","180","--out",str(path),"--frames",str(30*seconds),"--cameras","4" if self.rig.get() else "1"]
        else:
            args = ["capture","--out",str(path),"--resolution",self.resolution.get(),
                    "--fps","15" if self.resolution.get() in ("HD2K","VGA") else "30"]
            if self.rig.get():
                if not Path(self.calib.get()).is_file():
                    self.status.set("멀티 ZED 촬영에는 ZED360 JSON 파일이 필요합니다.")
                    return
                args += ["--serials","all","--calib",self.calib.get()]
            args += ["--replay-buffer",str(seconds)] if mode == "replay" else ["--stream-save","--seconds",str(seconds)]
        def selected():
            saved = sorted(path.glob("*/take.json"))
            self.refresh(str(saved[-1].parent.relative_to(self.library)) if mode == "replay" and saved else name)
        self.start(args, selected, mode == "replay")

    def process(self, mode):
        from .bundle import Take
        path = self.library / self.take.get()
        try:
            count = Take.load(path).frame_count
            frame = int(self.freeze.get()) if self.freeze.get().strip() else count // 2
            if not 0 <= frame < count:
                raise ValueError("정지 프레임 범위: 0~%d" % (count-1))
        except (ValueError, OSError, KeyError) as exc:
            self.status.set("테이크와 정지 프레임을 확인하세요. " + str(exc))
            return
        args = {"web":["export-web"],"ai":["comfy","inpaint","--backend","auto"],"ue":["export-unreal"],"video":["export-video"]}[mode]
        args += ["--take",str(path),"--freeze",str(frame)]
        if mode == "video":
            args += ["--out",str(path / ("replay_%s.mp4" % uuid.uuid4().hex[:8]))]
            if self.ai.get():
                args += ["--use-ai"]
        self.start(args, lambda: self.preview(path) if mode == "web" else None)

    def preview(self, path):
        from .preview import start_server
        assets = path / "web" / "operator-viewer"
        assets.mkdir(exist_ok=True)
        for source in (ROOT / "viewer").iterdir():
            if source.is_file():
                shutil.copyfile(source, assets / source.name)
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.server, self.port = start_server(path, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        address = "http://127.0.0.1:%d/web/operator-viewer/index.html?take=../manifest.json" % self.port
        self.append(address)
        webbrowser.open(address)

    def start(self, args, done=None, replay=False):
        if self.proc:
            return
        self.append("> bt " + subprocess.list2cmdline(args))
        try:
            proc = subprocess.Popen([sys.executable,"-u","-m","bt"]+args, cwd=str(ROOT),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except OSError as exc:
            self.status.set(str(exc))
            return
        self.proc, self.replay = proc, replay
        self.status.set("실행 중 · " + args[0])
        self.controls()
        def reader():
            with proc.stdout:
                for line in proc.stdout:
                    self.events.put(("log",line.rstrip()))
            self.events.put(("end",(proc.wait(),done)))
        threading.Thread(target=reader, daemon=True).start()

    def append(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", msg+"\n")
        if int(self.log.index("end-1c").split(".")[0]) > 1200:
            self.log.delete("1.0","201.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def signal(self, command):
        if self.proc and self.replay:
            try:
                self.proc.stdin.write(command)
                self.proc.stdin.flush()
                if command.startswith("q"):
                    self.replay = False
                    self.controls()
                    self.status.set("저장 완료 대기 중")
            except OSError as exc:
                self.append(str(exc))

    def poll(self):
        for _ in range(150):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.append(value)
            else:
                code, done = value
                self.proc.stdin.close()
                self.proc = None
                self.replay = False
                self.controls()
                self.status.set("완료" if code == 0 else "실패 · 아래 로그를 확인하세요")
                if not code and done:
                    try:
                        done()
                    except Exception as exc:
                        self.status.set(str(exc))
        self.root.after(80,self.poll)

    def close(self):
        if self.proc:
            if self.replay:
                self.signal("q\n")
            self.status.set("작업 종료 후 창을 닫을 수 있습니다.")
            return
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.root.destroy()


def main(args=None):
    import tkinter as tk
    root = tk.Tk()
    Console(root)
    root.mainloop()
    return 0


def register(subparsers):
    subparsers.add_parser("control", help="open the local operator console").set_defaults(func=main)
