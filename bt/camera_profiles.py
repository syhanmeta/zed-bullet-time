"""Capture configuration and per-take render choices are independent."""
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk

SINGLE = "ZED 2i  1대"
DUAL = "ZED 2i  1대 + CR-N300"
MULTI = "ZED 2i  멀티 리그"
PROFILES = (SINGLE,DUAL,MULTI)
LABELS = {"web":"웹 불릿타임","video":"MP4 · 불릿타임","ue":"UE · ±18°",
          "rig":"AI 리그 · ±30°","orbit":"UE · 멀티캠 360°","pose":"UE · 관절 360°",
          "hybrid":"듀얼 화면 MP4","dual-ue":"듀얼 화면 + UE 회전",
          "rear-fusion":"후면 3D 통합 + UE","save":"원본만 저장"}


def outputs(profile,body=False,live=False):
    modes = {SINGLE:["web","video","ue","rig"],MULTI:["web","video","orbit"],
             DUAL:["hybrid","dual-ue"]}[profile]
    if profile==DUAL:
        if live:
            modes += outputs(SINGLE,body)
        else:
            modes.append("rear-fusion")
    elif body:
        modes.append("pose")
    if live:
        modes.append("save")
    return modes


def recorded(take,index):
    if not 0<=index<take.frame_count:
        raise ValueError("정지 프레임 범위를 확인하세요.")
    if len(take.cameras)>1:
        return [MULTI]
    try:
        folder = Path(take.root)/"canon"
        info = json.loads((folder/"sync.json").read_text(encoding="utf8"))
        row = info["frames"][index]
        name = row["file"]
        if (len(info["frames"])==take.frame_count and row["frame"]==index
                and re.fullmatch("[0-9]+[.]jpg",name or "") and (folder/name).is_file()
                and abs(row["skew_ms"])<=info["tolerance_ms"]):
            return [DUAL,SINGLE]
    except (OSError,ValueError,TypeError,KeyError,IndexError):
        pass
    return [SINGLE]


def configure_capture(app,profile):
    if app.live_proc:
        return
    if app.canon_config:
        app.canon_saved = app.canon_config
    app.canon_config = app.canon_saved if profile==DUAL else None
    app.rig.set(profile==MULTI)
    app.ui.profile.set(profile)
    if profile==DUAL and not app.canon_config:
        app.status.set("상단 CR-N300에서 후면 영상 주소를 설정하세요.")
    else:
        app.status.set("촬영 구성  ·  "+profile)
    app.controls()


def choose_render(app):
    from .studio import frame,label,button,WHITE,LIME,DARK,MUTED
    from .bundle import Take
    path = app.library/app.take.get()
    try:
        take = Take.load(path)
        index = int(app.freeze.get().strip() or take.extra.get("capture",{}).get("event_frame",take.frame_count//2))
        options = recorded(take,index)
        body = bool(take.body_info and take.read_bodies(index))
    except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
        app.status.set(str(exc))
        return
    win = tk.Toplevel(app.root,bg=WHITE)
    win.title("Orbit Studio   /   카메라별 렌더")
    win.transient(app.root)
    panel = frame(win,WHITE,padx=22,pady=18)
    panel.pack()
    label(panel,"카메라별 렌더",14,True,LIME).pack(fill="x")
    label(panel,f"{path.name}   /   프레임 {index}",9,color=MUTED).pack(fill="x",pady=6)
    label(panel,"사용할 영상",10,True).pack(fill="x")
    source = ttk.Combobox(panel,values=options,state="readonly",width=38)
    source.current(0)
    source.pack(fill="x",pady=(3,12))
    label(panel,"출력 방식",10,True).pack(fill="x")
    output = ttk.Combobox(panel,state="readonly")
    output.pack(fill="x",pady=4)
    details = label(panel,"",9,color=MUTED,wraplength=325)
    details.pack(fill="x",pady=8)

    def change(*_):
        modes = outputs(source.get(),body)
        output.configure(values=[LABELS[m] for m in modes])
        output.current(0)
        if source.get()==DUAL:
            message = "후면 3D 통합에는 대응점 보정과 ComfyUI가 필요합니다."
        elif source.get()==MULTI:
            message = f"보정된 ZED {len(take.cameras)}대의 영상을 사용합니다."
        else:
            message = "정면 RGB와 깊이만 사용합니다."
            if (path/"canon").exists() and DUAL not in options:
                message += " 이 프레임에 유효한 후면 영상이 없습니다."
        details.configure(text=message)

    def run():
        profile = source.get()
        mode = outputs(profile,body)[output.current()]
        if len(app.auto_queue)>=8:
            details.configure(text="렌더 대기열이 가득 찼습니다.")
            return
        if profile not in recorded(take,index):
            details.configure(text="입력 영상 상태가 바뀌었습니다. 다시 선택하세요.")
            return
        win.destroy()
        if mode=="rear-fusion":
            from .rear_picker import pick
            try:
                pick(app,path,index,render_default=True)
            except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
                app.status.set(str(exc))
        else:
            app.auto_queue.append((path,index,mode))
            app.status.set("렌더 대기  ·  "+LABELS[mode])

    source.bind("<<ComboboxSelected>>",change)
    change()
    button(panel,"렌더 준비",run,LIME,DARK).pack(fill="x")
    win.grab_set()
    return win
