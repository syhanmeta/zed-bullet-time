"""Rolling transport statistics for LIVE DIRECTOR."""
from datetime import datetime
import json
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from .studio import frame,label,button,DARK,WHITE,LIME,INK,MUTED

WARN = "#ffad84"


def describe(q):
    items = []
    def add(name,value,detail,warning=False):
        items.append((name,value,detail,warning))
    fps = q.get("fps")
    add("ZED 입력",f"{fps} fps" if fps else "계산 중",
        f'{q["samples"]}장 · {q["seconds"]:.1f}초')
    if q.get("interval_p95_ms") is not None:
        add("프레임 간격",f'P95  {q["interval_p95_ms"]} ms',
            f'최대 {q["interval_max_ms"]} ms · 긴 간격 {q["long_intervals"]}회',q["long_intervals"]>0)
    if "matched" in q:
        n = q["matched"]
        add("최초 매칭",f'{100*n/q["samples"]:.1f}%',
            f'누락 {q["missing"]}장 · 재사용 {q["reused"]}장',q["missing"]>0)
        add("연속 누락",f'최장 {q["longest_missing"]}장',
            f'현재 {q["trailing_missing"]}장',q["trailing_missing"]>0)
        add("지연 도착",f'{q["late_matches"]}장',
            f'1초 내 재매칭 · 확인 중 {q["pending_rechecks"]}장',q["late_matches"]>0)
        add("절대 시차",f'P95  {q["skew_p95_ms"]} ms' if n else "매칭 없음",
            f'최근 허용 ±{q["last_window_ms"]} ms',not n)
        if q["pose_matched"] is not None:
            poses = q["pose_matched"]
            add("FreeD 매칭",f"{poses} / {n}장","후면 매칭 프레임 기준",not n or poses<n)
    if q["diagnostic_gaps"] or q["queue_overflows"]:
        add("집계 누락",f'{q["diagnostic_gaps"]}장',f'세션 누적 초과 {q["queue_overflows"]}장',True)
    return items


class QualityPanel:
    def __init__(self,parent):
        self.parent = parent
        self.win = self.data = None
        self.last = 0

    def open(self):
        if self.win:
            self.win.lift()
            return
        self.win = win = tk.Toplevel(self.parent,bg=DARK)
        win.title("Orbit Studio  /  입력 품질")
        win.protocol("WM_DELETE_WINDOW",self.close)
        bar = frame(win,WHITE,padx=14,pady=10)
        bar.pack(fill="x")
        label(bar,"입력 품질   /   최근 30초",13,True,LIME).pack(side="left")
        self.save = button(bar,"JSON 저장",self.export,DARK,INK)
        self.save.pack(side="right")
        self.state = label(win,"",10,True,LIME)
        self.state.pack(anchor="w",padx=15,pady=10)
        self.cells = []
        for _ in range(8):
            row = frame(win,WHITE,padx=12,pady=8)
            fields = []
            for width in (15,20,33):
                field = label(row,"",10,color=INK)
                field.configure(width=width,anchor="w")
                field.pack(side="left")
                fields.append(field)
            self.cells.append(fields)
        self.hint = label(win,"긴 간격은 중앙값의 1.5배 초과입니다. 재사용은 낮은 후면 FPS에서도 발생합니다.\n"
                  "시차는 매칭된 영상의 시각 차이입니다. 실제 노출 차이는 영상 시차 도구에서 확인하세요.",
              9,color=MUTED)
        self.hint.pack(anchor="w",padx=14,pady=10)
        self.refresh()

    def update(self,q):
        if q and (not self.data or q['last_seq']!=self.data['last_seq']):
            self.last = time.monotonic()
            self.data = q
            self.captured = datetime.now().astimezone().isoformat(timespec="seconds")
            if self.win:
                self.refresh()

    def refresh(self):
        if not self.win:
            return
        stale = time.monotonic()-self.last>3
        items = describe(self.data) if self.data else []
        self.save.configure(state="normal" if items else "disabled")
        text = "시각 수집 중"
        if items:
            text = "수신 중단 · 마지막 측정" if stale else "측정 중"
            text += f'    /    #{self.data["first_seq"]} – #{self.data["last_seq"]}'
        self.state.configure(text=text,fg=WARN if stale else LIME)
        for i,row in enumerate(self.cells):
            panel = row[0].master
            if i>=len(items):
                panel.pack_forget()
                continue
            if not panel.winfo_manager():
                panel.pack(fill="x",padx=12,pady=1,before=self.hint)
            name,value,detail,warn = items[i]
            for field,content,color in zip(row,(name,value,detail),(INK,WARN if warn else LIME,MUTED)):
                field.configure(text=content,fg=color)

    def export(self):
        record = dict(schema="orbit-input-quality-1",captured=self.captured,
                      stale=time.monotonic()-self.last>3,metrics=self.data)
        path = filedialog.asksaveasfilename(parent=self.win,initialfile="orbit-input-quality.json",
                                            defaultextension=".json",filetypes=[("JSON","*.json")])
        if path:
            try:
                Path(path).write_text(json.dumps(record,indent=2,allow_nan=False),encoding="utf8")
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def close(self):
        if self.win:
            self.win.destroy()
            self.win = None
