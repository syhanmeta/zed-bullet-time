"""Select SlimSAM prompts on the actual fusion frame."""
import json
import tkinter as tk
import webbrowser

from PIL import Image, ImageTk

from .bundle import Take
from .studio import button, frame, label, DARK, LIME, MUTED, PAPER, WHITE


def pick(app, path, mesh, out):
    take = Take.load(path)
    meta = json.loads(mesh.with_suffix(".json").read_text(encoding="utf8"))
    index = meta["frame"]
    if len(take.cameras) != 1 or meta["cameras"] != 1 or not 0 <= index < take.frame_count:
        raise ValueError("단일 카메라 통합 메시가 필요합니다.")
    image = Image.fromarray(take.read_rgb(take.cameras[0].id, index))
    w, h = image.size
    scale = min(940/w, (app.root.winfo_screenheight()-300)/h, 1.4)
    width, height = round(w*scale), round(h*scale)
    app.ui.pause()
    win = tk.Toplevel(app.root, bg=PAPER)
    win.title("Orbit Studio  /  객체 분리")
    win.transient(app.root)
    panel = frame(win, padx=16, pady=14)
    panel.pack()
    label(panel, f"{path.name}   /   프레임 {index}   ·   객체를 드래그해 선택", 12, True).pack(fill="x")
    label(panel, "겹치면 평면 우선  ·  가려진 배경은 주변 평면으로 추정합니다.", color=MUTED).pack(fill="x", pady=6)
    canvas = tk.Canvas(panel, width=width, height=height, highlightthickness=0, cursor="crosshair")
    canvas.pack()
    canvas.photo = ImageTk.PhotoImage(image.resize((width,height)), master=win)
    canvas.create_image(0,0, anchor="nw", image=canvas.photo)
    controls = frame(panel)
    controls.pack(fill="x", pady=(10,0))
    surface = tk.BooleanVar(win)
    shell = tk.BooleanVar(win)
    local = tk.BooleanVar(win)
    for text, flag in [("일반 물체 (해제 시 평면)",surface), ("평면 뒷판 12mm",shell),
                       ("ComfyUI 없이 채우기",local)]:
        tk.Checkbutton(controls,text=text,variable=flag,bg=PAPER,fg=LIME,
                       selectcolor=DARK,activebackground=WHITE,activeforeground=LIME).pack(side="left")
    row = frame(panel)
    row.pack(fill="x", pady=(8,0))
    hint = label(row,"모니터는 평면, 사람은 일반 물체로 선택하세요.",color=MUTED)
    hint.pack(side="left")
    boxes = []
    start = []

    def draw(e):
        canvas.delete("drag")
        if start:
            canvas.create_rectangle(*start,e.x,e.y,outline=LIME,width=2,tags="drag")

    def update():
        hint.configure(text="선택 %d개   ·   완료 후 scene.glb를 UE 렌더에서 여세요." % len(boxes))
        submit.configure(state="normal" if boxes else "disabled")

    def end(e):
        if not start:
            return
        x,y = start
        start.clear()
        canvas.delete("drag")
        x1,x2 = sorted((x,max(0,min(width-1,e.x))))
        y1,y2 = sorted((y,max(0,min(height-1,e.y))))
        if min(x2-x1,y2-y1)<6:
            return
        mode = "--surface" if surface.get() else "--plane"
        rect = canvas.create_rectangle(x1,y1,x2,y2,width=2,outline="#60efca" if surface.get() else LIME)
        boxes.append((rect,[mode,str(x1*w//width),str(y1*h//height),
                            str((x2+1)*w//width-1),str((y2+1)*h//height-1)]))
        update()

    def undo():
        if boxes:
            canvas.delete(boxes.pop()[0])
            update()

    def run():
        args = ["object-layers","--take",str(path),"--mesh",str(mesh),"--out",str(out)]
        for _,box in boxes:
            args.extend(box)
        if shell.get():
            args.extend(["--panel-mm","12"])
        if local.get():
            args.append("--local-fill")
        win.destroy()
        app.start(args,lambda: webbrowser.open(out.resolve().as_uri()))

    canvas.bind("<ButtonPress-1>",lambda e: start.__setitem__(slice(None),[e.x,e.y]))
    canvas.bind("<B1-Motion>",draw)
    canvas.bind("<ButtonRelease-1>",end)
    submit = button(row,"분리 시작",run,LIME,DARK)
    submit.pack(side="right")
    submit.configure(state="disabled")
    button(row,"실행 취소",undo).pack(side="right",padx=8)
    win.bind("<Escape>",lambda _:win.destroy())
    win.grab_set()
    return win
