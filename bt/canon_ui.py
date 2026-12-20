"""Opt-in Canon monitoring. No motion until a visible player is selected and tracking enabled."""
from collections import deque
import tkinter as tk
import time
from tkinter import ttk, filedialog

from .canon import validate
from .studio import DARK, WHITE, INK, LIME, MUTED, button, frame, label


def settings(app):
    if app.live_proc:
        app.status.set("촬영을 종료한 뒤 CR-N300 설정을 변경하세요.")
        return
    win = tk.Toplevel(app.root,bg=WHITE)
    win.title("Orbit Studio  /  Canon CR-N300")
    win.transient(app.root)
    body = frame(win,WHITE,padx=20,pady=8)
    body.pack()
    fields = {}
    label(body,"HYBRID CAMERA    /    CR-N300",14,True,LIME).pack(fill="x")
    label(body,"ZED 한 대와 후면 영상 연결  ·  설정은 이번 실행에만 사용",9,color=MUTED).pack(fill="x",pady=6)

    def entry(key,title,default=""):
        row = frame(body)
        row.pack(fill="x")
        label(row,title,width=21).pack(side="left")
        var = tk.StringVar(win,str((app.canon_config or app.canon_saved or {}).get(key,default)))
        fields[key] = var
        ttk.Entry(row,textvariable=var,width=35,show="*" if key in ("password","source") else "").pack(side="right")

    def choose():
        path = filedialog.askopenfilename(parent=win,filetypes=[("Video","*.mp4 *.mov *.mkv")])
        if path:
            fields["source"].set(path)
            fields["host"].set("")
            fields["preset_on"].set("")
            fields["preset_off"].set("")
    entry("source","RTSP 주소 (입력 숨김)")
    button(body,"테스트 영상 선택  ·  반복 재생",choose,DARK,LIME).pack(fill="x")
    entry("delay","후면 지연 보정 (ms)",0)
    entry("tolerance","매칭 허용 오차 (ms)",40)
    label(body,"XC 제어  ·  영상만 사용할 때는 IP를 비워두세요.",10,True,LIME).pack(fill="x",pady=(12,4))
    entry("host","카메라 IPv4")
    entry("freed_port","FreeD UDP (0 = 끔)",0)
    entry("freed_delay","FreeD 지연 ±1000 ms",0)
    entry("user","XC 사용자")
    entry("password","XC 비밀번호")
    label(body,"내장 추적 · 펌웨어 1.8.0 / 카메라에 연동한 프리셋만 입력",9,color=LIME).pack(fill="x")
    presets = frame(body)
    presets.pack(fill="x")
    for key,title in (("preset_on","시작 프리셋"),("preset_off","종료 프리셋")):
        label(presets,title).pack(side="left",padx=6)
        fields[key] = tk.StringVar(win,str((app.canon_config or app.canon_saved or {}).get(key,"")))
        ttk.Entry(presets,width=6,textvariable=fields[key]).pack(side="left",padx=5)
    label(body,"미사용 시 모두 비움 · 프리셋 호출 시 화각이 바뀔 수 있습니다.",9,color=MUTED).pack(fill="x")
    label(body,"수평 정립 설치  ·  ZED가 원점, 오른쪽 +X, 위 +Y, 전방 −Z",9,color=MUTED).pack(fill="x",pady=5)
    pose = frame(body)
    pose.pack(fill="x")
    for k,title,default in (("x","X m",0),("y","Y m",0),("z","Z m",-6),("yaw","팬 0°",180)):
        label(pose,title,9).pack(side="left",padx=2)
        fields[k] = tk.StringVar(win,str((app.canon_config or app.canon_saved or {}).get(k,default)))
        ttk.Entry(pose,width=7,textvariable=fields[k]).pack(side="left")
    bias = frame(body)
    bias.pack(fill="x",pady=4)
    label(bias,"틸트 보정 (±10°)",9).pack(side="left")
    fields["tilt_bias"] = tk.StringVar(win,str((app.canon_config or app.canon_saved or {}).get("tilt_bias",0)))
    ttk.Entry(bias,width=7,textvariable=fields["tilt_bias"]).pack(side="left",padx=4)
    readings = [[tk.StringVar(win,"") for _ in range(5)] for _ in range(4)]
    signatures = {}
    from .rig_plan_ui import Planner
    button(bias,"3D 배치",lambda:Planner(win,fields,app.ui.clip,getattr(app,"rehearsal_response",None)),DARK,LIME).pack(side="left",padx=4)
    button(bias,"실측각 보정",lambda:alignment(win,fields,readings,signatures),DARK,LIME).pack(side="right")
    label(body,"기본값은 예시입니다. 실측 후 각도 미리보기를 확인하세요.",9,color=MUTED).pack(fill="x")
    error = label(body,"",9,color="#ffaf88")
    error.pack(fill="x")
    def apply(enabled):
        try:
            app.canon_config = validate({k:v.get() for k,v in fields.items()}) if enabled else None
        except (ValueError,OSError):
            error.configure(text="주소·좌표·틸트·허용 오차·프리셋 번호(1~100)를 확인하세요.")
            return
        from .camera_profiles import DUAL,SINGLE,configure_capture
        app.canon_saved = app.canon_config
        configure_capture(app,DUAL if enabled else SINGLE)
        app.status.set("CR-N300 준비 · LIVE DIRECTOR를 시작하세요." if enabled else "CR-N300 해제")
        win.destroy()
    row = frame(body)
    row.pack(fill="x")
    button(row,"연결 해제",lambda:apply(False),DARK,INK).pack(side="left")
    button(row,"오프라인 점검",lambda:preflight(win,fields),DARK,LIME).pack(side="left",padx=8)
    button(row,"다음 LIVE에 적용",lambda:apply(True),LIME,DARK).pack(side="right")
    win.grab_set()


def alignment(parent,fields,readings,signatures=None):
    if signatures is None:
        signatures = {}
    from .canon_alignment import fit
    win = tk.Toplevel(parent,bg=WHITE)
    win.title("Orbit Studio  /  CR-N300 실측각 보정")
    win.transient(parent)
    body = frame(win,WHITE,padx=20,pady=16)
    body.pack(fill="both",expand=True)
    label(body,"CR-N300    /    라이브 추적 보정",15,True,LIME).pack(anchor="w")
    label(body,"수평 설치 기준 · ZED 좌표(m)와 각 지점을 화면 중앙에 맞춘 실제 각도(°)를 입력하세요.",
          9,color=MUTED).pack(anchor="w",pady=6)
    label(body,"좌·중·우 세 지점으로 보정합니다. 검증점은 별도 위치와 높이를 사용하세요.",
          9,color=MUTED).pack(anchor="w")
    table = frame(body)
    table.pack(pady=10)
    from .freed import Receiver,stable_pose
    import ipaddress
    receiver = None
    pending = None
    timer = None
    buttons = []
    def release():
        nonlocal timer,receiver,pending
        if timer is not None:
            win.after_cancel(timer)
            timer = None
        if receiver is not None:
            receiver.close()
            receiver = None
        pending = None
        for btn in buttons:
            if btn.winfo_exists():
                btn.configure(text="각도 받기",state="normal")
    win.bind("<Destroy>",lambda event:release() if event.widget==win else None)
    def poll():
        nonlocal timer
        timer = None
        row,since = pending
        now = time.monotonic()
        sample = stable_pose(receiver.snapshot(),since,now)
        if sample is not None:
            ident = tuple(sample[k] for k in ("camera_id","zoom","focus"))
            release()
            if signatures and ident!=next(iter(signatures.values())):
                live.configure(text="카메라 ID·줌·초점이 이전 측정과 다릅니다. 원래 값으로 복귀하세요.")
                return
            signatures[row] = ident
            readings[row][3].set(f'{sample["pan"]:.4f}')
            readings[row][4].set(f'{sample["tilt"]:.4f}')
            live.configure(text=f"{row+1}번 저장 · ID {ident[0]} / 줌 {ident[1]} / 초점 {ident[2]}")
            return
        if now-since>12:
            release()
            live.configure(text="안정된 신호 없음 · IP, 포트, 수평, 줌·초점 고정을 확인하세요.")
            return
        packet = receiver.latest()
        live.configure(text=(f'팬 {packet["pan"]:+.2f}° · 틸트 {packet["tilt"]:+.2f}° · 줌 {packet["zoom"]} · 정지 대기'
                             if packet else "FreeD D1 수신 대기 중…"))
        timer = win.after(80,poll)
    def capture(index):
        nonlocal receiver,pending
        if pending:
            release()
            live.configure(text="수신 취소 · 기존 측정값 유지")
            return
        try:
            host = str(ipaddress.IPv4Address(fields["host"].get().strip()))
            port = int(fields["freed_port"].get())
            if not 1024<=port<=65535:
                raise ValueError
            receiver = Receiver(host,port)
        except (ValueError,OSError):
            live.configure(text="CR-N300 IPv4와 FreeD UDP 포트(1024~65535), 포트 사용 여부를 확인하세요.")
            return
        pending = (index,time.monotonic())
        for n,btn in enumerate(buttons):
            btn.configure(state="normal" if n==index else "disabled")
        buttons[index].configure(text="취소")
        poll()
    for j,name in enumerate(("지점","X","Y","Z","실측 팬","실측 틸트","오차 전 → 후","FreeD")):
        label(table,name,9,True).grid(row=0,column=j,padx=3)
    results = []
    for i,row in enumerate(readings,1):
        label(table,f"기준 {i}" if i<4 else "검증",9,True,LIME if i==4 else INK).grid(row=i,column=0)
        for j,value in enumerate(row,1):
            ttk.Entry(table,width=8,textvariable=value).grid(row=i,column=j,padx=3,pady=4)
        cell = label(table,"—",9,width=19)
        cell.grid(row=i,column=6)
        results.append(cell)
        btn = button(table,"각도 받기",lambda n=i-1:capture(n),DARK,LIME)
        btn.grid(row=i,column=7,pady=2)
        buttons.append(btn)
    live = label(body,"대상을 중앙에 맞추고 각도 받기 · 0.6초 이상 정지 · 줌과 초점 고정",9,color=MUTED)
    live.pack(anchor="w",pady=4)
    summary = label(body,"",10,True,LIME)
    summary.pack(anchor="w")
    status = label(body,"",9,color=MUTED)
    status.pack(anchor="w",pady=6)
    def calculate():
        import math
        mount = {key:fields[key].get() for key in ("x","y","z","yaw","tilt_bias")}
        try:
            result = fit(mount,[[v.get() for v in row] for row in readings])
        except ValueError as exc:
            for cell in results:
                cell.configure(text="—")
            summary.configure(text="측정값 확인")
            status.configure(text=str(exc),fg="#ffac88")
            commit.configure(state="disabled")
            return None
        for cell,old,new in zip(results,result["errors"],result["residuals"]):
            cell.configure(text=f"{math.hypot(*old):.2f}° → {math.hypot(*new):.2f}°")
        summary.configure(text="전체 RMS  {before:.2f}° → {after:.2f}°     팬 0° 방향  {yaw:.3f}°     틸트 보정  {tilt_bias:+.3f}°".format(**result))
        status.configure(text=result["reason"] or "설정 창에만 반영됩니다. 오프라인 점검 후 다음 LIVE에 적용하세요.",
                         fg="#ffac88" if result["reason"] else MUTED)
        commit.configure(state="disabled" if result["reason"] else "normal")
        return result
    def close():
        release()
        for var,token in bindings:
            var.trace_remove("write",token)
        win.destroy()
        parent.grab_set()
    def apply():
        if pending:
            live.configure(text="수신이 끝난 후 반영하세요.")
            return
        result = calculate()
        if result and not result["reason"]:
            for key in ("yaw","tilt_bias"):
                fields[key].set(str(result[key]))
            close()
    def reset():
        release()
        signatures.clear()
        for row in readings:
            for field in row[3:]:
                field.set("")
        live.configure(text="측정 각도 초기화 · 지점 좌표 유지")
    footer = frame(body)
    footer.pack(fill="x")
    button(footer,"각도 초기화",reset,DARK,INK).pack(side="left")
    button(footer,"취소",close,DARK,INK).pack(side="left")
    commit = button(footer,"설정에 반영",apply,LIME,DARK)
    commit.pack(side="right")
    bindings = [(var,var.trace_add("write",lambda *_:calculate())) for row in readings for var in row]
    win.protocol("WM_DELETE_WINDOW",close)
    win.grab_set()
    calculate()


def preflight(parent,fields):
    from .canon_preflight import example,rehearse
    win = tk.Toplevel(parent,bg=WHITE)
    win.title("Orbit Studio  /  CR-N300 오프라인 점검")
    win.transient(parent)
    body = frame(win,WHITE,padx=20,pady=16)
    body.pack(fill="both",expand=True)
    label(body,"CR-N300    /    제어 리허설",15,True,LIME).pack(anchor="w")
    label(body,"카메라 연결과 모터 명령 없이 계산합니다. 설정은 변경되지 않습니다.",9,color=MUTED).pack(anchor="w",pady=5)
    row = frame(body)
    row.pack(fill="x",pady=6)
    label(row,"대상 위치 (m)",10,True).pack(side="left")
    coords = []
    for name,default in zip("XYZ",("0","0","-3")):
        label(row,name,9).pack(side="left",padx=5)
        var = tk.StringVar(win,default)
        ttk.Entry(row,textvariable=var,width=7).pack(side="left")
        coords.append(var)
    title = label(body,"",11,True,LIME)
    title.pack(anchor="w",pady=8)
    table = frame(body)
    table.pack(fill="x")
    notice = label(body,"",9,color=MUTED)
    notice.pack(anchor="w",pady=8)
    footer = frame(body)
    footer.pack(fill="x")
    report = []
    def run(demo):
        for child in table.winfo_children():
            child.destroy()
        report.clear()
        origin = "예시 설정 · 7 / 8" if demo else "현재 입력값"
        try:
            point = [float(v.get()) for v in coords]
            checks = rehearse(example() if demo else {k:v.get() for k,v in fields.items()},point)
        except (ValueError,OSError,KeyError,OverflowError):
            title.configure(text=origin+"   /   입력 확인 필요",fg="#ffac88")
            notice.configure(text="RTSP·IP·좌표·허용 오차와 서로 다른 시작/종료 번호(1~100)를 확인하세요.")
            copy_button.configure(state="disabled")
            return
        warning = any(state in ("warn","fail") for state,_,_ in checks)
        title.configure(text=origin+("   /   확인 필요" if warning else "   /   모의 점검 완료"),
                        fg="#ffac88" if warning else LIME)
        report.extend(["CR-N300 오프라인 점검 · "+origin,"대상 위치 (m)  "+str(point)])
        for state,name,text in checks:
            badge,color = {"ok":("통과",LIME),"warn":("확인","#ffac88"),
                           "info":("설정",MUTED),"fail":("실패","#ff788a")}[state]
            line = frame(table)
            line.pack(fill="x",pady=2)
            label(line,badge,9,True,color,width=5).pack(side="left")
            label(line,name,9,True,width=15).pack(side="left")
            label(line,text,9).pack(side="left")
            report.append(f"[{badge}] {name}  {text}")
        report.append("실기 미검증 · 실제 프리셋 동작과 정지 여부를 카메라에서 확인하세요.")
        notice.configure(text=report[-1])
        copy_button.configure(state="normal")
    def copy():
        win.clipboard_clear()
        win.clipboard_append("\n".join(report))
        notice.configure(text="주소와 로그인 정보를 제외한 결과를 복사했습니다.")
    def close():
        win.destroy()
        parent.grab_set()
    from .optical_sync_ui import Simulator
    button(footer,"시차 시험",lambda:Simulator(win),DARK,"#ffc06e",8,6).pack(side="left")
    button(footer,"예시 실행",lambda:run(True),DARK,INK).pack(side="left")
    button(footer,"입력값 점검",lambda:run(False),LIME,DARK).pack(side="left",padx=5)
    copy_button = button(footer,"결과 복사",copy,DARK,LIME)
    copy_button.pack(side="left")
    button(footer,"닫기",close,DARK,INK).pack(side="right")
    win.protocol("WM_DELETE_WINDOW",close)
    win.grab_set()
    run(not fields["source"].get().strip())


class Tracking:
    def __init__(self,monitor,bar):
        self.monitor = monitor
        self.selected = None
        self.enabled = False
        self.last = -1
        self.requests = deque(maxlen=10)
        self.bound = False
        self.active = self.actual = "fixed"
        self.ping = 0
        cfg = monitor.app.canon_config
        bar = frame(monitor.window,WHITE)
        bar.pack(side="bottom",fill="x",padx=6,pady=2)
        self.modes = {"ZED 인물 추적":"on","수동 PTZ":"manual","현재 구도 고정":"fixed"}
        if cfg.get("preset_on") and cfg.get("preset_off"):
            self.modes.update({"Canon 내장 추적":"canon","하이브리드":"hybrid"})
        self.choice = ttk.Combobox(bar,state="readonly",width=16,values=list(self.modes))
        self.choice.current(0)
        self.choice.pack(side="left",padx=4)
        self.choice.bind("<<ComboboxSelected>>",self.caption)
        self.manual = frame(bar,WHITE)
        self.pan,self.tilt = tk.StringVar(bar,"0"),tk.StringVar(bar,"0")
        for title,var in [("팬°",self.pan),("틸트°",self.tilt)]:
            label(self.manual,title,9).pack(side="left")
            ttk.Entry(self.manual,width=6,textvariable=var).pack(side="left")
        self.text = label(bar,"CAM 01에서 사람을 우클릭",9,color=LIME)
        self.text.pack(side="left",padx=6)
        self.stop = button(bar,"정지",self.halt,DARK,"#ff906b")
        self.stop.pack(side="right",padx=4)
        if cfg.get("preset_on") and cfg.get("preset_off"):
            button(bar,"종료 프리셋",self.native_off,DARK,INK).pack(side="right",padx=4)
        self.toggle = button(bar,"추적 켜기",self.switch,DARK,LIME)
        self.toggle.pack(side="right")
        if not cfg.get("host"):
            self.choice.configure(state="disabled")
            self.stop.configure(state="disabled")
            self.toggle.configure(state="disabled",text="각도 미리보기")

    def caption(self,event=None):
        if not self.monitor.app.canon_config.get("host"):
            return
        mode = self.modes[self.choice.get()]
        if mode=="manual":
            self.manual.pack(side="left",before=self.text)
        else:
            self.manual.pack_forget()
        name = {"manual":"각도 이동","fixed":"고정 적용","canon":"시작 프리셋 호출"}.get(mode,"추적 켜기")
        if self.enabled:
            name = "제어 종료"
        if self.actual=="verify":
            name = "내장 OFF 확인"
        elif self.actual=="fault":
            name = "정지 재시도"
        self.toggle.configure(text=name)

    def native_off(self):
        self.enabled = False
        self.active = "fixed"
        self.monitor.app.signal("ptz native-off\n")
        self.caption()

    def halt(self):
        self.enabled = False
        self.active = "fixed"
        self.monitor.app.signal("ptz off\n")
        self.caption()

    def acknowledged(self, info):
        target = info.get("target")
        if target is None or self.selected is None:
            return None
        key = info.get("target_seq"), tuple(info.get("target_box") or ())
        now = time.monotonic()
        for seq,box,stamp in self.requests:
            if key == (seq,box) and 0 <= now-stamp < .45:
                return target
        return None

    def switch(self):
        if self.actual=="verify":
            self.monitor.app.signal("ptz confirm\n")
            return
        mode = self.modes[self.choice.get()]
        if self.enabled or self.actual=="fault" or mode=="fixed":
            self.halt()
            return
        packet = self.monitor.director.packet or {}
        info = packet.get("canon",{})
        if not info.get("image") or time.monotonic()-packet.get("clock",time.monotonic())>=.5:
            self.text.configure(text="후면 영상을 확인하세요.")
            return
        if mode in ("on","hybrid") and self.acknowledged(info) is None:
            self.text.configure(text="CAM 01에서 사람을 우클릭하고 예상 각도를 확인하세요.")
            return
        cmd = "ptz "+mode
        if mode=="manual":
            from .canon_tracking import parse_ptz
            cmd = parse_ptz(f"ptz manual {self.pan.get()} {self.tilt.get()}")
            if not cmd:
                self.text.configure(text="팬 ±168°, 틸트 −29~89°")
                return
        self.enabled,self.active = True,mode
        self.monitor.app.signal(cmd+"\n")
        self.caption()

    def clear(self):
        if self.enabled or self.actual in ('canon','fault'):
            self.halt()
        self.selected = None
        self.requests.clear()
        self.monitor.app.signal("ptz hold\n")

    def select(self,event):
        if self.active in ("manual","canon") or self.actual in ("canon","fault","verify"):
            return
        d = self.monitor.director
        x,y,w,h = d.bounds
        u,v = (event.x-x)/w,(event.y-y)/h
        self.clear()
        candidates = [(box[4],i) for i,box in d.tracks if box[0]<=u<=box[2] and box[1]<=v<=box[3]]
        if len(candidates)>1:
            self.text.configure(text="인물 겹침 · 한 명만 보이는 지점을 선택하세요.")
        elif candidates and 0<=time.monotonic()-d.updated<.45:
            self.selected = candidates[0][1]
            self.last = -1

    def update(self,packet,canvas):
        d = self.monitor.director
        info = packet["canon"]
        if not self.bound:
            canvas.bind("<Button-3>",self.select)
            self.bound = True
        old,self.actual = self.actual,info.get("mode","fixed")
        if self.enabled and self.active in ("hybrid","canon") and time.monotonic()-self.ping>.4:
            self.monitor.app.signal("ptz ping\n")
            self.ping = time.monotonic()
        if self.actual in ("verify","fault") or info["control"] in ("XC error","limit","no preview","no presets"):
            self.enabled = False
            self.active = "fixed"
            self.selected = None
            self.caption()
            self.text.configure(text="카메라에서 추적 종료를 확인한 뒤 OFF 확인" if self.actual=="verify"
                                else "제어 중단 · 카메라 확인  "+info["control"])
            return
        if self.actual=="request":
            self.text.configure(text="Canon 프리셋 응답 대기")
            return
        if self.actual=="canon":
            self.selected = None
            self.text.configure(text="Canon 시작 요청 접수 · 실제 추적은 후면 영상 확인")
            return
        if old!=self.actual:
            if self.actual=="fixed":
                self.enabled,self.active = False,"fixed"
            self.caption()
        mode = self.active if self.enabled else self.modes[self.choice.get()]
        if mode in ("manual","canon","fixed"):
            self.text.configure(text={"manual":"절대각 · "+info["control"],"canon":"호출 시 화각이 이동할 수 있습니다",
                                      "fixed":"자동 제어 중지 · 현재 구도 유지"}[mode])
            return
        if self.selected is None:
            self.text.configure(text="ZED 소실 · Canon 전환 대기" if self.enabled else "CAM 01에서 사람을 우클릭")
            return
        box = dict(d.tracks).get(self.selected)
        if max(packet["clock"],time.monotonic())-d.updated>=.45:
            self.clear()
            self.text.configure(text="검출 지연 · 제어 중지")
            return
        if not box:
            if self.enabled and self.active=="hybrid":
                if self.last!=d.detected_seq:
                    self.last = d.detected_seq
                    self.monitor.app.signal("ptz lost\n")
                self.text.configure(text="대상 소실 · 재검출 대기 중")
            else:
                self.clear()
                self.text.configure(text="대상 소실 · 재선택")
            return
        from .framing import overlaps
        if any(i!=self.selected and overlaps(box,other) for i,other in d.tracks):
            self.clear()
            self.text.configure(text="인물 겹침 · 제어 중지 후 재선택")
            return
        if self.last!=d.detected_seq:
            self.last = d.detected_seq
            coords = ["%.6f"%n for n in box[:4]]
            self.requests.append((self.last,tuple(map(float,coords)),d.updated))
            self.monitor.app.signal("aim %d %s\n"%(self.last," ".join(coords)))
        x,y,w,h = d.bounds
        canvas.create_rectangle(x+box[0]*w,y+box[1]*h,x+box[2]*w,y+box[3]*h,outline=LIME,width=4)
        target = self.acknowledged(info)
        status = "P%d   "%self.selected+("팬 %.1f°  틸트 %.1f°"%tuple(target) if target else "깊이·범위 확인")
        self.text.configure(text=status+"   "+info["control"])
