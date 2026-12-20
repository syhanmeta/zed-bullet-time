"""Local operator console for capture, replay, processing and preview."""
from __future__ import annotations

import os
import json
from collections import deque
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
        from .studio import Studio

        self.root = root
        self.canon_config = self.canon_saved = None
        self.library = capture_dir or Path.home() / "BulletTime" / "captures"
        self.imported = set()
        self.library.mkdir(exist_ok=True, parents=True)
        if capture_dir is None:
            self.imported.update(p.parent for p in (ROOT / "captures").glob("*/take.json"))
        self.proc = None
        self.servers = {}
        self.events = queue.Queue()
        self.buttons = []
        self.live_proc = self.monitor = None
        self.latest = None
        self.auto_queue = deque()
        self.pool = self.library/"renders"/("session_"+uuid.uuid4().hex)
        if len(str(self.pool.resolve()))>174:
            import tempfile
            self.pool = Path(tempfile.gettempdir())/"Orbit58Pool"/self.pool.name
        from .highlight_library import Library
        self.highlights = Library(self.library)
        self.air = self.library_panel = None
        self.last_heartbeat = 0
        self.sender = self.last_clip = None
        self.replay = False
        self.ui = Studio(self)
        root.bind("<F8>", lambda e: self.save_button.invoke())
        self.refresh()
        self.controls()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.poll)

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
        self.ui.set_takes(names)
        self.take.set(preferred if preferred in names else self.take.get() if self.take.get() in names else next(iter(names), ""))

    def controls(self):
        self.ui.concert.controls()
        self.combo.configure(state="disabled" if self.proc else "readonly")
        for b in self.buttons:
            b.configure(state="disabled" if self.proc else "normal")
        for b in self.ui.processing:
            b.configure(state="normal" if self.take.get() and not self.proc else "disabled")
        from .camera_profiles import DUAL
        if not getattr(self.ui,"has_rear",False):
            self.ui.rear_button.configure(state="disabled")
        if self.ui.clip and len(self.ui.clip.cameras)>1:
            for action in self.ui.single_actions:
                action.configure(state="disabled")
        self.ui.profile.configure(state="disabled" if self.live_proc or self.proc else "readonly")
        if self.ui.profile.get()==DUAL:
            self.ui.direct_capture.configure(state="disabled")
        if self.live_proc:
            for b in self.ui.capture_buttons:
                b.configure(state="disabled")
        self.save_button.configure(state="normal" if self.replay and self.monitor and self.monitor.save["state"] == "normal" else "disabled")
        self.stop_button.configure(state="normal" if self.replay else "disabled")
        self.ui.show_live.configure(state="normal" if self.monitor else "disabled")

    def capture(self, mode):
        from .camera_profiles import DUAL
        if self.ui.profile.get()==DUAL and mode!="mock" and (mode!="replay" or not self.canon_config):
            self.status.set("CR-N300 설정 후 LIVE DIRECTOR에서 F8로 저장하세요.")
            return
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
                    "--fps",self.camera_fps.get()]
            if self.rig.get():
                if not Path(self.calib.get()).is_file():
                    self.status.set("멀티 ZED 촬영에는 ZED360 JSON 파일이 필요합니다.")
                    return
                args += ["--serials","all","--calib",self.calib.get()]
            args += ["--replay-buffer",str(seconds)] if mode == "replay" else ["--stream-save","--seconds",str(seconds)]
        if mode == "replay":
            if self.canon_config and self.rig.get():
                self.status.set("CR-N300 연결 시 멀티 ZED 리그를 꺼주세요.")
                return
            self.live_body = self.track_body.get()
            if self.live_body:
                args += ["--body","BODY_18"]
            self.live_path = path
            args += ["--live-monitor", "--max-skew-ms", "15"]
        def selected():
            self.refresh(name)
        self.start(args, selected if mode != "replay" else None, mode == "replay")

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
        if mode=="rear-fusion":
            from .rear_picker import pick
            try:
                pick(self,path,frame if self.freeze.get().strip() else None)
            except (ValueError,OSError,IndexError,KeyError,TypeError) as exc:
                self.status.set("Canon 동기화 테이크를 확인하세요. "+str(exc))
            return
        if mode in ("object-layers","render-fusion","virtual-rig","refine-rig"):
            from tkinter import filedialog
            if mode=="refine-rig":
                mesh = filedialog.askdirectory(title="rig.glb와 before, after가 있는 AI 리그 폴더 선택",
                                               initialdir=str(self.library/"renders"))
            else:
                mesh = filedialog.askopenfilename(
                    title="이 테이크의 통합 메시 선택 (같은 이름의 JSON 필요)",
                    initialdir=str(path / "fusion"), filetypes=[("Fusion GLB", "*.glb")])
            if not mesh:
                return
            if mode == "object-layers":
                from .object_picker import pick
                out = self.library / "renders" / ("Objects_" + uuid.uuid4().hex[:8])
                try:
                    pick(self, path, Path(mesh), out)
                except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
                    self.status.set("메시와 테이크를 확인하세요. " + str(exc))
                return
            project = Path(os.environ.get("BT_UE_PROJECT",
                           "D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject"))
            if not project.is_file():
                selected = filedialog.askopenfilename(title="UE 5.8 프로젝트 선택",
                                                      filetypes=[("Unreal", "*.uproject")])
                if not selected:
                    return
                project = Path(selected)
            prefix = {"virtual-rig":"Rig_","render-fusion":"Fusion_","refine-rig":"Quality_"}[mode]
            out = self.library / "renders" / (prefix + uuid.uuid4().hex[:8])
            options = []
            if mode == "virtual-rig":
                options.append("--sweep")
                options.extend(["--quality-passes",self.quality_passes.get()])
                if self.expand_rig.get():
                    options.extend(["--expand-to","45"])
            if mode == "refine-rig":
                options = ["--sweep","--passes",str(max(1,int(self.quality_passes.get())))]
            self.start([mode, "--take", str(path), "--rig" if mode=="refine-rig" else "--mesh", mesh,
                        "--project", str(project), "--out", str(out)] + options,
                       lambda: webbrowser.open(out.resolve().as_uri()))
            return
        args = {"fusion":["fuse"],"web":["export-web"],"ai":["comfy","inpaint","--backend","auto"],"ue":["export-unreal"],"video":["export-video"]}[mode]
        args += ["--take",str(path),"--freeze",str(frame)]
        if mode == "fusion" and self.temporal.get():
            if frame in (0, count-1):
                self.status.set("시간축 통합에는 정지점 앞뒤의 프레임이 필요합니다.")
                return
            args += ["--temporal", "8"]
        if mode == "fusion" and self.front_depth.get():
            if not (path / "bullet/3d_moge2/mesh.glb").is_file():
                self.status.set("먼저 선택한 프레임의 ComfyUI MoGe-2 결과를 준비하세요.")
                return
            suffix = "_front_t8" if self.temporal.get() else "_front"
            args += ["--front-moge", "--voxel", "0.004", "--out",
                     str(path / "fusion" / ("%06d%s.glb" % (frame, suffix)))]
        if mode == "video":
            args += ["--out",str(path / ("replay_%s.mp4" % uuid.uuid4().hex[:8]))]
            if self.ai.get():
                args += ["--use-ai"]
        self.start(args, lambda: self.preview(path) if mode == "web" else None)

    def saved_event(self, path):
        from .bundle import Take
        take = Take.load(path)
        name = str(path.relative_to(self.library))
        self.refresh(name)
        self.append("저장 완료 · " + name)
        if self.monitor:
            self.monitor.message.configure(text="저장 완료 · " + path.name)
        if (path/"canon/sync.json").is_file():
            try:
                stats = json.loads((path/"canon/sync.json").read_text(encoding="utf8"))
                self.append("ZED {zed_fps} / Canon {canon_fps} fps · 매칭 {matched} · 재사용 {reused} · 누락 {missing} · P95 {skew_p95_ms} ms".format(**stats))
            except (OSError,ValueError,TypeError,KeyError):
                self.append("동기화 통계를 읽을 수 없습니다.")
        capture = take.extra["capture"]
        output = capture.get("director",{}).get("output","web" if self.ui.auto.get() else "save")
        if output in ("hybrid","dual-ue"):
            from .camera_profiles import DUAL,recorded
            if DUAL not in recorded(take,capture["event_frame"]):
                self.status.set("정지점의 후면 영상 누락 · 원본만 저장")
                self.append(self.status.get()+" "+name)
                return
        if output != "save":
            if len(self.auto_queue) >= 8:
                self.append("렌더 대기 8건 초과 · 원본만 저장 " + name)
                if self.monitor:
                    self.monitor.message.configure(text="렌더 대기 초과 · 원본만 저장")
                return
            self.auto_queue.append((path, capture["event_frame"],output))

    def preview(self, path, autoplay=False):
        from .preview import start_server
        assets = path / "web" / "operator-viewer"
        assets.mkdir(exist_ok=True)
        for source in (ROOT / "viewer").iterdir():
            if source.is_file():
                shutil.copyfile(source, assets / source.name)
        from urllib.parse import quote
        directory = self.library if self.library in path.parents else path
        if directory not in self.servers:
            server, port = start_server(directory, port=0)
            self.servers[directory] = server
            threading.Thread(target=server.serve_forever, daemon=True).start()
        server = self.servers[directory]
        page = (assets / "index.html").relative_to(directory).as_posix()
        address = "http://127.0.0.1:%d/%s?take=../manifest.json" % (server.server_port, quote(page))
        if autoplay:
            address += "&play=1"
        self.append(address)
        webbrowser.open(address)

    def start(self, args, done=None, replay=False):
        if self.proc:
            return
        self.ui.pause()
        self.append("> bt " + subprocess.list2cmdline(args))
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        if replay:
            env["BT_ANALYSIS_FEED"] = "1"
        if replay and self.ue_preview.get():
            env["BT_UE_PREVIEW"] = "1"
        if replay and self.canon_config:
            config = dict(self.canon_config)
            if self.ue_preview.get() and getattr(self,"ue_lens_paths",None):
                config["ue_lens_paths"] = self.ue_lens_paths
            env["BT_HYBRID_SESSION"] = json.dumps(config)
        if args[0]=="highlight":
            env["BT_DIRECTOR_POOL"] = str(self.pool)
            env["BT_ORBIT_LIBRARY"] = str(self.highlights.folder)
        try:
            proc = subprocess.Popen([sys.executable,"-u","-m","bt"]+args, cwd=str(ROOT),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", env=env,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except OSError as exc:
            self.status.set(str(exc))
            return
        if replay:
            from .live import Monitor
            self.live_proc = proc
            self.replay = True
            self.monitor = Monitor(self)
        else:
            self.proc = proc
        self.status.set({"capture":"리플레이 버퍼 실행 중" if replay else "카메라 촬영 중",
                         "mock":"합성 장면 준비 중", "doctor":"장치 확인 중", "comfy":"AI 채우는 중",
                         "concert-live":"3D 송출 중 · 가상 콘서트에서 종료",
                         "concert-audio":"공연 음원 맞추는 중", "concert-ue":"UE 공연 패키지 생성 중",
                         "concert":"3D 무대 스캔 중", "export-web":"뷰어 준비 중", "export-video":"영상 저장 중",
                         "highlight":"하이라이트 렌더링 중",
                         "rehearse":"경기 영상 분석 중 · 리허설",
                         "rear-fusion":"Canon 후면 깊이 추정 및 메시 통합 중",
                         "object-layers":"객체 분리 및 배경 복원 중",
                         "virtual-rig":"가상 카메라 12대 · AI 복원 실험 중",
                         "refine-rig":"저장된 리그 · 품질 검사 및 보정 중",
                         "render-fusion":"Unreal 통합 메시 렌더링 중",
                         "export-unreal":"Unreal 에셋 생성 중"}.get(args[0], "처리 중"))
        if args[0] == "doctor":
            self.ui.logwin.deiconify()
        self.controls()
        def reader():
            with proc.stdout:
                for line in proc.stdout:
                    if args[0]=="concert-live" and line.startswith("@concert "):
                        self.events.put(("concert",json.loads(line[9:])))
                    elif replay and line.startswith("@analysis "):
                        detector = self.monitor.director.worker
                        if detector:
                            try:
                                packet = json.loads(line[10:])
                                detector.submit(packet)
                                training = self.monitor.director.training
                                if training:
                                    training.frame(packet)
                            except (ValueError, KeyError):
                                continue
                    elif replay and line.startswith("@live "):
                        self.latest = line[6:]
                    elif replay and line.strip() == "@expired":
                        self.events.put(("busy","버퍼 만료 · 새 후보를 선택하세요"))
                    elif replay and line.strip() == "@busy":
                        self.events.put(("busy", "저장 대기 3건 · 새 요청 거절됨"))
                    elif replay and line.startswith("[capture] error: saving"):
                        self.events.put(("busy","저장 실패 · 작업 기록 확인"))
                        self.events.put(("log",line.rstrip()))
                    elif replay and line.startswith("@saved "):
                        self.events.put(("saved",self.live_path / line[7:].strip()))
                    else:
                        self.events.put(("log",line.rstrip()))
            self.events.put(("live_end" if replay else "end",(proc.wait(),done)))
        threading.Thread(target=reader, daemon=True).start()

    def append(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", msg+"\n")
        if int(self.log.index("end-1c").split(".")[0]) > 1200:
            self.log.delete("1.0","201.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def signal(self, command):
        if self.live_proc and self.replay:
            if command=="\n":
                return self.monitor.director.mark()
            try:
                self.live_proc.stdin.write(command)
                self.live_proc.stdin.flush()
                if command.startswith(("aim ","ptz ","guide ", "light ","align ","analysis ")):
                    return
                self.monitor.message.configure(text="저장 중…" if command.startswith("mark ") else "종료 중…")
                if command.startswith("q"):
                    self.replay = False
                    self.controls()
                    self.status.set("저장 완료 대기 중")
            except OSError as exc:
                self.append(str(exc))

    def poll(self):
        self.root.after(80,self.poll)
        if self.live_proc:
            import time
            now = time.monotonic()
            if now-self.last_heartbeat>10:
                self.last_heartbeat = now
                try:
                    if self.pool.is_dir():
                        (self.pool/"live").touch()
                except OSError:
                    pass
        if self.monitor and not self.latest:
            self.monitor.director.drain()
        if self.latest and self.monitor:
            packet, self.latest = self.latest, None
            try:
                self.monitor.show(json.loads(packet))
            except (ValueError, OSError) as exc:
                self.append(str(exc))
            self.controls()
        for _ in range(150):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "air_ready":
                self.start_send(value)
            elif kind == "air_error":
                self.air = None
                self.status.set(value)
            elif kind == "concert":
                self.ui.concert.progress(value)
            elif kind == "log":
                self.append(value)
            elif kind == "busy":
                if self.monitor.director.requested:
                    self.monitor.director.requested.pop()
                self.monitor.message.configure(text=value)
            elif kind == "saved":
                try:
                    self.saved_event(value)
                except (OSError, ValueError, KeyError) as exc:
                    self.append(str(exc))
            elif kind == "live_end":
                self.live_proc.stdin.close()
                self.live_proc = self.latest = None
                self.monitor.director.close()
                self.monitor.window.destroy()
                self.monitor = None
                self.replay = False
                self.controls()
                self.status.set("LIVE 종료" if not value[0] else "LIVE 실패 · 작업 기록 확인")
            else:
                code, done = value
                self.proc.stdin.close()
                self.proc = None
                if self.ui.concert.broadcasting:
                    self.ui.concert.finished()
                self.controls()
                self.status.set("완료" if code == 0 else "실패 · 작업 기록을 확인하세요")
                if not code and done:
                    try:
                        done()
                    except Exception as exc:
                        self.status.set(str(exc))
        if not self.proc and self.auto_queue:
            path,index,output = self.auto_queue.popleft()
            if output=="web":
                self.start(["export-web","--take",str(path),"--freeze",str(index)],
                           lambda: self.preview(path, autoplay=True))
            else:
                out = path/("Director_"+uuid.uuid4().hex[:8])
                self.start(["highlight","--take",str(path),"--freeze",str(index),"--mode",output,
                            "--out",str(out)],lambda:self.finished_clip(out/"Highlight.mp4"))

    def finished_clip(self,path):
        try:
            self.highlights.register(path)
        except Exception as exc:
            self.append("하이라이트 등록 실패 · "+str(exc))
        self.last_clip = path
        if self.monitor:
            self.monitor.director.last_clip.configure(state="normal")
        webbrowser.open(path.resolve().as_uri())

    def open_library(self):
        from .highlight_ui import Panel
        if self.library_panel and self.library_panel.win.winfo_exists():
            self.library_panel.win.lift()
        else:
            self.library_panel = Panel(self)
        return self.library_panel

    def broadcast(self,protocol,path=None):
        from tkinter import filedialog
        if self.air:
            self.status.set("이미 송출 중입니다.")
            return
        if not path:
            path = filedialog.askopenfilename(title=protocol+"로 한 번 송출할 영상 선택",
                initialdir=str(self.library),filetypes=[("MP4","*.mp4")])
        if not path or self.air:
            return
        try:
            key = self.highlights.register(path)
        except Exception as exc:
            self.status.set(str(exc))
            return
        self.air = (key,uuid.uuid4().hex,protocol)
        self.status.set(protocol+" 송출본 준비 중")
        def prepare():
            try:
                archive = self.highlights.archive_path(key)
                if archive.is_file() and Path(path).resolve()!=archive:
                    import filecmp
                    if not filecmp.cmp(path,archive,shallow=False):
                        raise ValueError("이 경로는 기존 송출본과 다릅니다. 새 파일명으로 등록하세요.")
                self.events.put(("air_ready",self.highlights.archive(key)))
            except Exception as exc:
                self.events.put(("air_error","송출본 준비 실패 · "+str(exc)))
        threading.Thread(target=prepare,daemon=True).start()

    def start_send(self,path):
        from .director_worker import worker
        protocol = self.air[2]
        try:
            self.sender = worker("director_send.py",protocol,str(path))
            self.status.set(protocol+" 송출 중")
            self.root.after(300,self.check_sender)
        except OSError as exc:
            self.air = None
            self.status.set(str(exc))

    def check_sender(self):
        result = self.sender.poll()
        if result is None:
            self.root.after(300,self.check_sender)
        else:
            try:
                self.highlights.finish(*self.air,result)
                self.status.set("송출 완료" if result==0 else "송출 실패 · 드라이버 및 모듈 확인")
            except Exception as exc:
                self.status.set("송출 이력 저장 실패 · "+str(exc))
            finally:
                self.sender = self.air = None


    def close(self):
        if self.air:
            self.status.set("송출 종료 후 닫아 주세요.")
            return
        if self.ui.concert.broadcasting:
            self.ui.concert.stop()
            self.status.set("송출 종료 후 창을 닫아 주세요.")
            return
        if self.proc or self.live_proc or self.auto_queue:
            if self.replay:
                self.signal("q\n")
            self.status.set("작업 종료 후 창을 닫을 수 있습니다.")
            return
        self.ui.concert.stop()
        self.ui.concert.release()
        for server in self.servers.values():
            server.shutdown()
            server.server_close()
        if self.sender and self.sender.poll() is None:
            self.sender.terminate()
        link = self.pool/"session"
        if link.exists():
            name = link.read_text(encoding="ascii")
            if len(name)==32 and name.isalnum():
                (self.pool/name/"stop").touch()
        self.root.destroy()


def main(args=None):
    import tkinter as tk
    root = tk.Tk()
    Console(root)
    root.mainloop()
    return 0


def register(subparsers):
    subparsers.add_parser("control", help="open the local operator console").set_defaults(func=main)
