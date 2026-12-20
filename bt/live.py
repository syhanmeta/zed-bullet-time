"""Bounded, lossy preview channel independent of the full-resolution replay buffer."""
import base64
from collections import deque
import io
import json
import os
import queue
import threading
import time

from PIL import Image


_output = threading.Lock()


def emit(line):
    with _output:
        print(line,flush=True)


class AnalysisFeed:
    """CAM 01 sampler, independent of preview encoding and Tk refresh."""
    def __init__(self):
        self.next_sample = None
        self.frames = queue.Queue(1)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def submit(self, seq, now, rgb):
        # Keep a 20 Hz phase across 24/25/30/60 fps sources. Reset after
        # stalls rather than trying to catch up with a burst of old frames.
        if self.next_sample is not None and now+.001<self.next_sample:
            return
        if self.next_sample is None or now-self.next_sample>=.05:
            self.next_sample = now
        self.next_sample += .05
        if self.frames.full():
            try:
                self.frames.get_nowait()
            except queue.Empty:
                pass
        self.frames.put_nowait((seq,now,rgb))

    def run(self):
        while True:
            item = self.frames.get()
            if item is None:
                return
            seq, clock, rgb = item
            stride = max(1, rgb.shape[0]//360)
            image = Image.fromarray(rgb[::stride,::stride].copy())
            image.thumbnail((640,360))
            data = io.BytesIO()
            image.save(data,"JPEG",quality=85)
            packet = dict(seq=seq, clock=clock, views=[dict(image=base64.b64encode(data.getvalue()).decode("ascii"))])
            emit("@analysis "+json.dumps(packet))

    def close(self):
        self.frames.put(None)
        self.thread.join()


class LiveFeed:
    def __init__(self,hybrid=None):
        self.hybrid = hybrid
        self.analysis_enabled = True
        self.analysis = AnalysisFeed() if os.environ.get("BT_ANALYSIS_FEED")=="1" else None
        self.guide_enabled = False
        self.bridge = None
        if os.environ.pop("BT_UE_PREVIEW","")=="1":
            from .ue_live import Bridge
            projection = None
            self.lens_error = False
            if hybrid and hybrid.cfg.get("ue_lens_paths"):
                from .ue_lens import Projection,load_profiles
                try:
                    projection = Projection(load_profiles(hybrid.cfg["ue_lens_paths"]))
                except (OSError,ValueError,TypeError,IndexError,KeyError,OverflowError):
                    self.lens_error = True
                    print("UE lens unavailable: check profile",flush=True)
            try:
                self.bridge = Bridge(hybrid,projection=projection)
            except OSError as exc:
                print("UE preview unavailable:",exc,flush=True)
        from .live_quality import QualityWindow
        self.quality = QualityWindow(hybrid)
        self.recent = deque(maxlen=60)
        self.pending = queue.Queue(maxsize=1)
        self.last = 0
        self.thread = threading.Thread(target=self.encode, daemon=True)
        self.thread.start()

    def submit(self, tick, units, ring):
        self.quality.submit(ring.pushed,tick.sync_time)
        meter = getattr(self.hybrid,"meter",None)
        if meter:
            meter.submit(0,tick.sync_time,tick.rgb[0])
        if self.bridge:
            self.bridge.submit(tick,ring.pushed)
        now = time.monotonic()
        if self.analysis and self.analysis_enabled:
            self.analysis.submit(ring.pushed, now, tick.rgb[0])
        if now - self.last < 0.08 or self.pending.full():
            return
        self.last = now
        self.pending.put_nowait((tick, [(u.cam.serial, u.dropped()) for u in units],
                                 len(ring), ring.capacity, ring.pushed, now, units[0].cam))

    def encode(self):
        previous = None
        while True:
            item = self.pending.get()
            if item is None:
                return
            tick, devices, count, capacity, pushed, now, front = item
            views = []
            try:
                for i, (rgb, depth, ts) in enumerate(zip(tick.rgb, tick.depth_mm, tick.ts_ms)):
                    stride = max(1, rgb.shape[0] // 360)
                    im = Image.fromarray(rgb[::stride, ::stride].copy())
                    im.thumbnail((640, 360))
                    data = io.BytesIO()
                    im.save(data, "JPEG", quality=75)
                    serial, drops = devices[i]
                    elapsed = ts - previous[2][i] if previous else 0
                    rate = (pushed - previous[0]) * 1000 / elapsed if elapsed > 0 else 0
                    views.append(dict(serial=str(serial), drops=drops, timestamp=float(ts), fps=round(rate, 1),
                                      valid=round(100 * (depth[::8, ::8] > 0).mean()),
                                      image=base64.b64encode(data.getvalue()).decode("ascii")))
                record = dict(seq=pushed, clock=now, views=views, filled=count, capacity=capacity,
                              fps=round((pushed - previous[0]) / (now - previous[1]), 1) if previous else 0)
                if self.hybrid:
                    from .frame_sync import lookahead
                    self.recent.append(tick.sync_time)
                    cutoff = now-lookahead(self.hybrid.cfg)
                    stamp = next((t for t in reversed(self.recent) if t<=cutoff),None)
                    record["canon"] = self.hybrid.metadata(stamp)
                    if self.guide_enabled:
                        from .framing import depth_packet
                        record["guide_depth"] = depth_packet(front, tick.depth_mm[0])
                if self.bridge:
                    record["ue_connected"] = self.bridge.connected
                    if self.bridge.connected:
                        record["ue_receipt"] = self.bridge.receipts.status(time.monotonic())
                        record["ue_lens_state"] = "lens_mismatch" if self.lens_error else self.bridge.lens_state
                try:
                    record["quality"] = self.quality.measure(now)
                except Exception as exc:
                    record["quality_error"] = type(exc).__name__
                previous = (pushed, now, tick.ts_ms)
                emit("@live " + json.dumps(record))
            except Exception as exc:
                emit("Preview unavailable: "+str(exc))

    def close(self):
        if self.analysis:
            self.analysis.close()
        if self.bridge:
            self.bridge.close()
        self.pending.put(None)
        self.thread.join()


class Monitor:
    def __init__(self, app):
        import tkinter as tk
        from .studio import frame, label, button, DARK, INK, LIME, WHITE
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title("Orbit Studio   /   LIVE DIRECTOR")
        self.window.geometry("1160x700")
        self.window.minsize(920, 560)
        self.window.configure(bg=DARK)
        self.window.protocol("WM_DELETE_WINDOW", self.hide)
        from .framing_ui import Guide
        self.guide = Guide(self.window, app.canon_config, app.signal)
        top = frame(self.window)
        top.pack(fill="x")
        from .live_quality_ui import QualityPanel
        self.quality = QualityPanel(self.window)
        button(top,"입력 품질",self.quality.open,WHITE,LIME).pack(side="right",padx=4)
        button(top, "구도 추천", self.guide.open, WHITE, "#ffbd77").pack(side="right", padx=10)
        self.header = label(top, "카메라 연결 중", 12, True, LIME)
        self.header.pack(fill="x", padx=16, pady=10)
        self.ue_status = label(self.window,"",9,color=LIME)
        bar = frame(self.window, WHITE)
        bar.pack(side="bottom", fill="x")
        self.save = button(bar, "●  이벤트 저장   F8", lambda: app.signal("\n"), LIME, DARK)
        self.save.pack(side="left", padx=8, pady=8)
        self.save.configure(state="disabled")
        self.message = label(bar, "", 9)
        self.message.pack(side="left")
        button(bar, "촬영 종료", lambda: app.signal("q\n"), WHITE, INK).pack(side="right")
        from .director_ui import Director
        self.director = Director(self)
        self.light_panel = None
        self.feedback = None
        self.tracking = None
        if app.canon_config:
            from .canon_ui import Tracking
            self.tracking = Tracking(self,bar)
            from .ptz_feedback_ui import Feedback
            self.feedback = Feedback(self.window,app)
            from .optical_sync_ui import LightPanel
            self.light_panel = LightPanel(self)
            button(top,"영상 시차",self.light_panel.open,WHITE,LIME).pack(side="right")
            button(top,"FreeD 진단",self.feedback.open,WHITE,LIME).pack(side="right")
            self.window.geometry("1280x720")
        self.panel = frame(self.window)
        self.panel.pack(fill="both", expand=True)
        self.cells = []
        self.last = time.monotonic()
        self.window.bind("<F8>", lambda e: self.save.invoke())
        self.watch()

    def hide(self):
        if self.tracking:
            self.tracking.clear()
        if self.feedback:
            self.feedback.close()
            self.light_panel.close()
        self.quality.close()
        self.guide.close()
        self.window.withdraw()

    def watch(self):
        self.quality.refresh()
        if time.monotonic() - self.last > 3:
            if self.tracking and self.tracking.enabled:
                self.tracking.clear()
            self.header.configure(text="영상 수신 대기 중 · 연결을 확인하세요", fg="#ff966f")
            if self.ue_status.winfo_manager():
                self.ue_status.configure(text="UE  ·  영상 수신 대기",fg="#ff966f")
            self.save.configure(state="disabled")
            self.app.save_button.configure(state="disabled")
        self.window.after(1000, self.watch)

    def show(self, packet):
        import tkinter as tk
        from PIL import ImageTk
        from .studio import frame, label, WHITE, LIME
        self.last = time.monotonic()
        self.quality.update(packet.get("quality"))
        views = packet["views"]
        times = [v["timestamp"] for v in views]
        skew = max(times) - min(times)
        warn = min(times) <= 0 or skew > 15
        sync = "시각 없음" if min(times) <= 0 else "시차 %.1f ms" % skew
        count = len(views)
        if "canon" in packet:
            if self.feedback:
                self.feedback.add(packet)
                self.light_panel.show(packet)
            count += 1
            error = packet["canon"].get("skew_ms")
            sync = "최근 매칭 %+.1f ms"%error if error is not None else "매칭 대기"
            warn = warn or error is None
        if "ue_connected" in packet:
            if not self.ue_status.winfo_manager():
                self.ue_status.pack(fill="x",before=self.panel,padx=16,pady=(0,4))
            receipt = packet.get("ue_receipt",{})
            state = receipt.get("state")
            healthy = state=="drawn"
            message = "UE  ·  연결 대기"
            if packet["ue_connected"]:
                message = "UE  ·  소켓 연결됨  /  에디터 그리기 응답 대기"
            if state=="stale":
                message = "UE  ·  그리기 응답 지연  /  마지막 확인 #%d"%receipt["sequence"]
            if healthy:
                message = ("UE 텍스처  #%d     %.0f ms  (전송 후 %.0f ms)     %s fps    ·    최근 %d회 중간 미확인 %d장"%
                           (receipt["sequence"],receipt["total_ms"],receipt["ack_ms"],
                            receipt["fps"] or "–",receipt["samples"],receipt["skipped"]))
                if "canon" in packet:
                    message += "    /    후면 "+("확인" if receipt["rear"] else "누락")
                    healthy = receipt["rear"]
                    if self.app.canon_config.get("freed_port"):
                        message += "    FreeD "+("확인" if receipt["freed"] else "누락")
                        healthy = healthy and receipt["freed"]
            if packet.get("ue_lens_state") and state=="drawn":
                lens = packet["ue_lens_state"]
                status = {"no_pose":"각도 대기","lens_mismatch":"렌즈 불일치","no_rear":"후면 대기",
                          "pose_range":"각도 범위 확인","ready":"카메라 적용" if receipt.get("camera") else "영상 보정"}[lens]
                message += "    /    "+status
                healthy = healthy and lens=="ready"
            self.ue_status.configure(text=message,fg=LIME if healthy else "#ff966f")
        self.header.configure(text="LIVE    %d CAM    /    %s    /    %.1f fps    /    버퍼 %d / %d" %
                              (count, sync, packet["fps"], packet["filled"], packet["capacity"]),
                              fg="#ff966f" if warn else LIME)
        if self.app.replay:
            self.save.configure(state="normal")
        if "canon" in packet:
            views = views + [packet["canon"]]
        while len(self.cells) < min(len(views), 4):
            i = len(self.cells)
            cell = frame(self.panel, WHITE)
            cell.grid(row=i//2, column=i%2, sticky="nsew", padx=4, pady=4)
            self.panel.rowconfigure(i//2, weight=1, uniform="r")
            self.panel.columnconfigure(i%2, weight=1, uniform="c")
            info = label(cell, "", 9, True)
            info.pack(side="bottom", fill="x", padx=6, pady=4)
            picture = tk.Canvas(cell, width=1, height=1, bg="#070909", highlightthickness=0)
            picture.pack(fill="both", expand=True)
            self.cells.append((picture, info))
        self.panel.update_idletasks()
        for i, view in enumerate(views[:4]):
            picture, info = self.cells[i]
            if "control" in view:
                fd = view.get("freed")
                status = ("ID %d · %.1f° / %.1f° · Z %d F %d"%(fd["camera_id"],fd["pan"],fd["tilt"],fd["zoom"],fd["focus"])
                          if fd else view.get("freed_state","off"))
                info.configure(text="CR-N300  %s fps ±%s ms  "%(view.get("fps") or "–",view.get("window_ms","–"))+view["state"]+"   ·   "+view["control"]+"   ·   FreeD "+status)
                if not view["image"]:
                    picture.delete("all")
                    picture.create_text(20,32,text="후면 영상 대기 중",anchor="w",fill=LIME)
                    continue
            else:
                info.configure(text="CAM %02d   %s    %.1f fps   |   깊이 %d%%   |   누락 %d" %
                               (i+1, view["serial"], view["fps"], view["valid"], view["drops"]))
            w, h = picture.winfo_width(), picture.winfo_height()
            im = Image.open(io.BytesIO(base64.b64decode(view["image"])))
            scale = min(w/im.width, h/im.height)
            picture.photo = ImageTk.PhotoImage(im.resize((max(1,int(im.width*scale)), max(1,int(im.height*scale)))))
            picture.delete("all")
            picture.create_image(w/2,h/2,image=picture.photo)
            if i == 0:
                self.director.show(packet, picture)
                self.guide.show(packet, self.director, picture, im)
                if self.tracking and "canon" in packet:
                    self.tracking.update(packet,picture)
