"""Non-modal training capture controls for the LIVE Director."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from .studio import button,frame,label,DARK,WHITE,LIME,MUTED
from .training_capture import TrainingCapture


def open_panel(director):
    existing = getattr(director,"training_window",None)
    if existing and existing.winfo_exists():
        existing.lift()
        return
    from .director_ui import KINDS
    director.training_window = win = tk.Toplevel(director.monitor.window,bg=DARK)
    win.title("Orbit Studio   /   학습 데이터")
    body = frame(win,DARK,padx=20,pady=16)
    body.pack(fill="both",expand=True)
    label(body,"CAM 01   ·   학습 데이터",15,True,LIME).pack(fill="x")
    label(body,"사용 권한이 있는 영상만 수집하세요. 로컬 저장 · 회당 최대 1 GiB",10).pack(fill="x",pady=(10,2))
    label(body,"일반 장면은 초당 1장 이하, 후보 전후 1초는 수신한 표본을 보존합니다.",9,color=MUTED).pack(fill="x")
    label(body,"창을 닫아도 LIVE 종료 또는 수집 중지 전까지 계속 저장합니다.",9,color=MUTED).pack(fill="x")
    status = label(body,"",10,True,LIME,wraplength=450)
    status.pack(fill="x",pady=10)

    output = queue.Queue()
    exporting = False

    def toggle():
        if director.training:
            director.stop_training()
        else:
            director.training = TrainingCapture(director.app.library/"training")
            director.app.append("학습 데이터 수집 · "+str(director.training.folder))
        director.training_button.configure(text="● 수집 중" if director.training else "학습 수집")
        refresh()

    switch = button(body,"수집 시작",toggle,LIME,DARK)
    switch.pack(fill="x")
    label(body,"후보 검수",12,True).pack(fill="x",pady=(16,4))
    label(body,"저장 요청은 정답으로 처리하지 않습니다. 후보를 선택한 뒤 판정하세요.",9,color=MUTED).pack(fill="x")
    choices = ttk.Combobox(body,state="readonly",width=44)
    choices.pack(fill="x",pady=8)
    options = {}
    note = label(body,"",9,color=LIME)
    actions = frame(body)
    actions.pack(fill="x")
    note.pack(fill="x",pady=(6,0))

    def judge(action):
        event = options.get(choices.get())
        if not director.training or not event or not director.training.note(
                action,event,director.analyst.sport):
            note.configure(text="수집 중인 세션의 후보를 선택하세요.")
            return
        note.configure(text=choices.get()+(" · 분류 일치" if action=="confirmed" else " · 오탐")+" 기록 요청")

    button(actions,"분류 일치",lambda:judge("confirmed"),LIME,DARK).pack(side="left",fill="x",expand=True)
    button(actions,"오탐",lambda:judge("rejected"),WHITE,LIME).pack(side="left",fill="x",expand=True,padx=(6,0))

    def export_labels():
        nonlocal exporting
        from .training_index import export
        source = director.last_training
        if exporting or director.training or not source or source.thread.is_alive() or source.error:
            return
        exporting = True
        save.configure(state="disabled")
        note.configure(text="검수한 후보를 정리하는 중입니다.")

        def write():
            dest = source.folder/("confirmed-%d.jsonl"%time.time_ns())
            try:
                count = export(source.folder,dest,True)
                output.put(("분류 일치 및 정점 이미지 확인 %d건"%count,str(dest)))
            except (OSError,ValueError,KeyError,TypeError) as exc:
                output.put(("내보내기 실패 · "+str(exc),None))
        threading.Thread(target=write,name="training-export",daemon=False).start()

    save = button(body,"수집 종료 후 검수본 내보내기",export_labels,DARK,LIME)
    save.pack(fill="x",pady=4)

    from .training_studio import open_studio
    button(body,"AI Training Studio",lambda:open_studio(director.app)).pack(fill="x")

    def refresh():
        nonlocal exporting
        try:
            msg,path = output.get_nowait()
        except queue.Empty:
            pass
        else:
            exporting = False
            note.configure(text=msg)
            if path:
                director.app.append("학습 검수본 · "+path)
        active = director.training
        source = active or director.last_training
        switch.configure(text="수집 중지" if active else "수집 시작")
        if not source:
            msg = "수집 꺼짐"
        elif source.error:
            msg = "수집 오류 · "+source.error
        else:
            state = source.reason or ("수집 중" if active else "마무리 중" if source.thread.is_alive() else "수집 완료")
            msg = "%s  ·  %d장  ·  중복 %d  ·  대기열 누락 %d  ·  %.1f MiB"%(
                state,source.saved,source.skipped,source.dropped,source.used/1024**2)
        status.configure(text=msg)
        ready = source and not active and not source.thread.is_alive() and not source.error
        save.configure(state="normal" if ready and not exporting else "disabled")
        current = {"#%d  %s"%(e["seq"],KINDS[e["kind"]]):e for e in director.suggestions
                   if active and e["time"]>=active.start}
        if current!=options:
            options.clear()
            options.update(current)
            choices.configure(values=list(options))
            if choices.get() not in options:
                choices.set("")

    def tick():
        refresh()
        win.timer = win.after(500,tick)
    def cancel(event):
        if event.widget is win:
            win.after_cancel(win.timer)
    win.bind("<Destroy>",cancel,add="+")
    tick()
