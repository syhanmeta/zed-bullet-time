"""Two-view landmark picker for synchronized Canon takes."""
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
import uuid
import webbrowser

from PIL import Image,ImageTk

from .rear_calibration import inputs,calibrate,aligned_camera
from .rig_quality import load,save
from .studio import button,frame,label,WHITE,DARK,LIME,MUTED,INK


def pick(app,path,index,render_default=False):
    data = inputs(path,index)
    take,i,depth,rgb,row,_ = data
    front = take.read_rgb(take.cameras[0].id,i)
    dest = path/"canon"/("Reconstruction_"+uuid.uuid4().hex[:8])
    app.ui.pause()
    win = tk.Toplevel(app.root,bg=WHITE)
    win.title("Orbit Studio  /  후면 통합")
    win.transient(app.root)
    panel = frame(win,WHITE,padx=16,pady=14)
    panel.pack()
    label(panel,"후면 통합    /    프레임 %d    ·    수신 시차 %+.1f ms"%(i,row["skew_ms"]),14,True,LIME).pack(fill="x")
    label(panel,"양쪽에 보이는 같은 점을 왼쪽 → 오른쪽 순서로 선택하세요. 바닥과 높은 물체 등 서로 다른 깊이에 10쌍 이상 필요합니다.",
          10,color=MUTED).pack(fill="x",pady=6)
    views = frame(panel)
    views.pack()
    pairs = []
    pending = []
    canvases = []
    scales = []
    hint = label(panel,"먼저 왼쪽 ZED에서 깊이가 있는 지점을 클릭하세요.",10,color=LIME)
    hint.pack(fill="x",pady=8)
    render = tk.BooleanVar(win,value=render_default)
    actions = frame(panel)
    actions.pack(fill="x")

    def draw():
        for n,c in enumerate(canvases):
            c.delete("mark")
            sx,sy = scales[n]
            for k,p in enumerate(pairs+([pending] if pending else [])):
                if len(p)<2+2*n:
                    continue
                x,y = (p[2*n]+.5)*sx,(p[2*n+1]+.5)*sy
                c.create_oval(x-4,y-4,x+4,y+4,outline="#79ffbf",width=2,tags="mark")
                c.create_text(x+7,y,text=str(k+1),fill="#79ffbf",anchor="w",tags="mark")
        hint.configure(text="%d쌍    ·    %s"%(len(pairs),"오른쪽 Canon에서 대응점 선택" if pending else "왼쪽 ZED에서 다음 지점 선택"))

    def click(e,n):
        if bool(pending)!=bool(n):
            return
        sx,sy = scales[n]
        x,y = int(e.x/sx),int(e.y/sy)
        h,w = (rgb if n else front).shape[:2]
        if not (0<=x<w and 0<=y<h):
            return
        if not n:
            if not depth[y,x]>0:
                hint.configure(text="깊이가 없는 지점입니다. 가까운 다른 표식을 선택하세요.")
                return
            pending.extend([x,y])
        else:
            pairs.append(pending+[x,y])
            pending.clear()
        draw()

    for n,(source,title) in enumerate(((front,"01   ZED 2i"),(rgb,"02   Canon"))):
        block = frame(views)
        block.pack(side="left",padx=3)
        label(block,title,10,True).pack(fill="x")
        im = Image.fromarray(source)
        scale = min((win.winfo_screenwidth()-120)/2/im.width,760/im.width,
                    (win.winfo_screenheight()-310)/im.height)
        w,h = round(im.width*scale),round(im.height*scale)
        scales.append((w/im.width,h/im.height))
        c = tk.Canvas(block,width=w,height=h,highlightthickness=0,cursor="crosshair",bg=DARK)
        c.pack()
        c.photo = ImageTk.PhotoImage(im.resize((w,h)),master=win)
        c.create_image(0,0,image=c.photo,anchor="nw")
        c.bind("<Button-1>",lambda e,j=n:click(e,j))
        canvases.append(c)

    def undo():
        if pending:
            pending.clear()
        elif pairs:
            pairs.pop()
        draw()

    lens = None

    def select_lens():
        nonlocal lens
        from .lens import resolve
        if lens is not None:
            lens = None
            lens_button.configure(text="렌즈 프로필")
            hint.configure(text="기본 핀홀 모델을 사용합니다.")
            return
        files = filedialog.askopenfilenames(parent=win,title="고정 렌즈 또는 여러 줌 프로필 선택",
                                             filetypes=[("Lens JSON","*.json")])
        if files:
            try:
                rows = [load(Path(f)) for f in files]
                obj = rows[0] if len(rows)==1 else {"profiles":rows}
                active = resolve(obj,data)
                lens = obj
                lens_button.configure(text="렌즈 해제")
                kind = "보간" if "bracket" in active else "실측"
                hint.configure(text=f"줌 {active['zoom']} · {kind} · 프로필 {len(obj.get('profiles',rows))}개")
            except (TypeError,KeyError,ValueError,OSError) as exc:
                hint.configure(text=str(exc))

    def restore():
        file = filedialog.askopenfilename(parent=win,initialdir=str(path/"canon"),filetypes=[("JSON","*.json")])
        if file:
            try:
                obj = load(Path(file))
                if isinstance(obj,dict):
                    if lens is not None and lens!=(obj.get("zoom_set") or obj.get("lens")):
                        raise ValueError("저장된 보정과 렌즈가 다릅니다. 렌즈 해제 후 다시 불러오세요.")
                    aligned_camera(obj,data)
                    start(Path(file))
                else:
                    calibrate(data,obj,lens)
                    pairs[:] = obj
                    pending.clear()
                    draw()
            except (ValueError,IndexError,KeyError,OSError,TypeError) as exc:
                hint.configure(text=str(exc))

    def start(file=None):
        args = ["rear-fusion","--take",str(path),"--freeze",str(i),"--out",str(dest)]
        if render.get():
            project = Path(os.environ.get("BT_UE_PROJECT","D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject"))
            if not project.is_file():
                hint.configure(text="BT_UE_PROJECT 설정을 확인하세요.")
                return
            args += ["--render",str(project)]
        if file is None:
            try:
                cal = calibrate(data,pairs,lens)
                file = dest.with_suffix(".json")
                save(file,cal)
            except (ValueError,OSError) as exc:
                hint.configure(text=str(exc))
                return
        win.destroy()
        app.start(args+["--calibration",str(file)],lambda:webbrowser.open(dest.resolve().as_uri()))

    def evaluate():
        try:
            result = calibrate(data,pairs,lens)
            hint.configure(text="일치점 %d / %d    ·    평균 오차 %.2f px    ·    최대 %.2f px"%(
                result["inliers"],len(pairs),result["mean_px"],result["max_px"]))
        except ValueError as exc:
            hint.configure(text=str(exc))

    button(actions,"실행 취소",undo,DARK,INK).pack(side="left")
    button(actions,"보정 불러오기",restore).pack(side="left")
    lens_button = button(actions,"렌즈 프로필",select_lens)
    lens_button.pack(side="left")
    button(actions,"오차 확인",evaluate).pack(side="left")
    button(actions,"후면 통합 시작",start,LIME,DARK).pack(side="right")
    tk.Checkbutton(actions,text="UE 회전 렌더",variable=render,bg=WHITE,fg=INK,
                   selectcolor=DARK).pack(side="right",padx=8)
    win.grab_set()
    return win
