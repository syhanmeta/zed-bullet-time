"""Local framing preview. No access to the PTZ command channel."""
from collections import OrderedDict
import tkinter as tk
import time

from PIL import Image, ImageTk

from .framing import Framer, MAX_AGE
from .studio import frame, label, button, DARK, WHITE, LIME, INK, MUTED

GOLD = "#ffbd77"


class Guide:
    def __init__(self, parent, cfg, signal):
        self.signal = signal
        self.cfg = cfg
        self.win = self.canvas = self.expiry = None
        self.reset()
        self.parent = parent

    def reset(self, selected=None):
        self.engine = Framer(selected)
        self.samples = OrderedDict()
        self.fresh = None
        if self.canvas is not None:
            self.canvas.delete("guide")
        if self.win is not None:
            self.picture.configure(image="")
            self.status.configure(text="분석 대기 중")
            self.detail.configure(text="AI Assist 또는 Auto에서 인물을 감지합니다.")
            self.mode.configure(text="단체" if selected is None else f"P{selected} 선택")

    def open(self):
        if self.win is not None:
            self.win.deiconify()
            self.win.lift()
            return
        if self.cfg:
            self.signal("guide on\n")
        self.win = win = tk.Toplevel(self.parent, bg=DARK)
        win.title("Orbit Studio   /   구도 추천")
        win.protocol("WM_DELETE_WINDOW", self.close)
        top = frame(win, WHITE, padx=14, pady=9)
        top.pack(fill="x")
        label(top, "CAM 01   /   구도 추천", 12, True, GOLD).pack(side="left")
        button(top, "단체로 복귀", self.reset, DARK, LIME, 10, 4).pack(side="right")
        self.mode = label(top, "", 10, True, INK)
        self.mode.pack(side="right", padx=12)
        area = frame(win, DARK, width=576, height=324)
        area.pack(padx=12, pady=10)
        area.pack_propagate(False)
        self.picture = tk.Label(area, bg="#08090c", borderwidth=0)
        self.picture.pack(fill="both", expand=True)
        self.status = label(win, "", 11, True, LIME)
        self.status.pack(fill="x", padx=14)
        self.detail = label(win, "", 10, color=INK)
        self.detail.pack(fill="x", padx=14, pady=5)
        label(win, "CAM 01에서 Shift + 클릭으로 한 명 선택   ·   미리보기 전용   ·   모터 제어 없음",
              9, color=MUTED).pack(fill="x", padx=14, pady=(0, 12))
        self.reset()

    def close(self):
        if self.win is None:
            return
        if self.expiry is not None:
            self.win.after_cancel(self.expiry)
            self.expiry = None
        self.reset()
        if self.cfg:
            self.signal("guide off\n")
        self.win.destroy()
        self.win = None

    def expire(self):
        self.expiry = None
        self.reset(self.engine.selected)
        self.engine.reselect = self.engine.selected is not None
        self.status.configure(text="영상 지연  ·  새 프레임 대기")
        self.detail.configure(text="")

    def select(self, event):
        if self.win is None:
            return "break"
        if self.fresh is not None and time.monotonic()-self.fresh <= MAX_AGE:
            x, y, w, h = self.bounds
            u, v = (event.x-x)/w, (event.y-y)/h
            hits = [i for i,b in self.tracks if b[0]<=u<=b[2] and b[1]<=v<=b[3]]
            if len(hits) == 1:
                self.reset(hits[0])
            else:
                self.status.configure(text="한 명만 보이는 위치를 선택하세요.")
        return "break"

    def show(self, packet, director, canvas, image):
        if self.win is None:
            return
        if self.canvas is not canvas:
            self.canvas = canvas
            canvas.bind("<Shift-Button-1>", self.select)
            canvas.bind("<Shift-ButtonRelease-1>", lambda e: "break")
        self.bounds = director.bounds
        canvas.delete("guide")
        now = time.monotonic()
        if self.expiry is not None:
            self.win.after_cancel(self.expiry)
            self.expiry = None
        if now-packet["clock"] > MAX_AGE:
            self.expire()
            return
        self.samples[packet["seq"]] = packet.get("guide_depth")
        while len(self.samples) > 10:
            self.samples.popitem(last=False)
        age = max(now, packet["clock"])-director.updated
        if not director.worker or not 0 <= age < MAX_AGE:
            samples = self.samples
            self.reset(self.engine.selected)
            self.samples = samples
            self.engine.reselect = self.engine.selected is not None
            self.status.configure(text="검출 대기" if director.worker else "인물 분석 꺼짐")
            return
        self.expiry = self.win.after(max(1, int((MAX_AGE-age)*1000)), self.expire)
        self.tracks, self.fresh = director.tracks, director.updated
        shot = self.engine.update(self.fresh, self.tracks,
                                  self.samples.get(director.detected_seq), self.cfg)
        a, b, r, d = shot.rect
        if shot.state in ("active", "hold", "blocked"):
            x, y, w, h = self.bounds
            canvas.create_rectangle(x+a*w, y+b*h, x+r*w, y+d*h, tags="guide",
                                    outline=GOLD, width=3, dash=(10, 4))
        crop = image.crop((a*image.width, b*image.height, r*image.width, d*image.height))
        scale = min(576/crop.width, 324/crop.height)
        self.picture.photo = ImageTk.PhotoImage(crop.resize(
            (max(1, round(crop.width*scale)), max(1, round(crop.height*scale))), Image.BILINEAR))
        self.picture.configure(image=self.picture.photo)
        self.status.configure(text={
            "active": f"{len(shot.ids)}명   ·   가상 확대 {1/(r-a):.2f}×",
            "waiting": "인물 대기   ·   전체 화면",
            "blocked": "인물 겹침   ·   구도 유지",
            "hold": "일시 소실   ·   구도 유지",
            "lost": "대상 소실   ·   전체 화면에서 다시 선택하세요",
        }[shot.state])
        detail = "CAM 01 기준   ·   원본 녹화 유지"
        if self.cfg:
            detail = "CR-N300 예상각 보류   ·   같은 프레임의 깊이와 가림, 설치 범위를 확인하세요."
        if shot.advice:
            detail = "CR-N300 예상   /   팬 %+.1f°    틸트 %+.1f°    권장 수평 화각 %.1f° (16:9)" % shot.advice
        self.detail.configure(text=detail)
