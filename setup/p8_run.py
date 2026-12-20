"""Local P8 launch menu. No system installs or remote calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(os.path.abspath(__file__)).parents[1]
AI = ROOT/"runtime/ai/python.exe"
PROJECT = ROOT/"setup/P8/ZedBulletTime/ZedBulletTime.uproject"


def configure():
    os.chdir(ROOT)
    os.environ.update(
        PATH=str(ROOT/"runtime/media")+os.pathsep+os.environ.get("PATH",""),
        BT_DIRECTOR_PYTHON=str(AI),BT_SAM_PYTHON=str(AI),
        BT_COURT_WEIGHTS=str(ROOT/"weights/court_net.npz"),
        BT_ROLE_WEIGHTS=str(ROOT/"weights/roles.npz"),
        TORCH_HOME=str(ROOT/"weights/torch"),HF_HUB_OFFLINE="1",
        COMFYUI_URL="http://127.0.0.1:8188",PYTHONUTF8="1")
    os.environ.setdefault("BT_UE_PROJECT",str(PROJECT))


def run(*args,cwd=ROOT):
    subprocess.run([str(x) for x in args],cwd=cwd,check=True)


def bt(*args):
    run(sys.executable,"-B","-m","bt",*args)


def smoke():
    import tkinter as tk
    from bt.control import Console
    from bt.render_fusion import default_editor
    target = ROOT/"P8-tests"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        root = tk.Tk()
        root.withdraw()
        try:
            Console(root,Path(tmp))
            root.update_idletasks()
        finally:
            root.destroy()
    print("PASS  Tk / Orbit Studio",flush=True)
    out = Path(tempfile.mkdtemp(prefix="demo-",dir=target))
    take = out/"take"
    bt("mock","--out",take,"--frames",12,"--fps",12,"--width",320,"--height",180)
    bt("export-web","--take",take)
    bt("export-unreal","--take",take,"--stride",8)
    bt("highlight","--take",take,"--out",out/"clip","--mode","video")
    for path in (take/"web/manifest.json",take/"unreal/manifest.json",out/"clip/highlight.mp4"):
        if not path.is_file() or path.stat().st_size==0:
            raise RuntimeError("Missing output: "+str(path))
    run("ffprobe","-v","error","-show_entries","stream=codec_name,width,height",out/"clip/highlight.mp4")
    print("PASS  Demo / web / UE export / MP4:",out)
    print("UE 5.8 editor:",default_editor() if default_editor().is_file() else "not installed or set UE_ROOT")
    print("AI runtime:",AI.is_file()," ComfyUI:",(ROOT/"ComfyUI/main.py").is_file())


def ai_test():
    from bt.director_worker import worker
    from PIL import Image
    import base64,io
    run(AI,"-B","-c","import torch,torchvision,cv2;print(torch.__version__,torch.cuda.get_device_name(0))")
    buf = io.BytesIO()
    Image.new("RGB",(640,360),"#26354e").save(buf,"JPEG")
    for flags in (["--live","--court"],["--court","--pose","--roles"]):
        with worker("director_vision.py",*flags,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
            try:
                out,_ = p.communicate(base64.b64encode(buf.getvalue())+b"\n",timeout=180)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise
            if p.returncode or "centres" not in json.loads(out):
                raise RuntimeError("Check GPU driver and package 03")
        print("PASS  local inference",*flags)


def main(action):
    configure()
    if action=="1":
        smoke()
    elif action=="2":
        bt("control")
    elif action=="3":
        ai_test()
    elif action=="4":
        bt("doctor")
    elif action=="5":
        run(AI,"-B","-u","main.py","--offline","--listen","127.0.0.1","--port","8188",
            "--disable-auto-launch",cwd=ROOT/"ComfyUI")
    elif action=="6":
        from bt.render_fusion import default_editor
        project = Path(os.environ["BT_UE_PROJECT"])
        if json.loads(project.read_text(encoding="utf-8-sig")).get("EngineAssociation")!="5.8":
            raise ValueError("Only UE 5.8 projects are supported")
        run(default_editor(),project,"-nosplash")
    elif action=="7":
        bt("capture","--out",Path(tempfile.mkdtemp(dir=ROOT,prefix="P8-camera-"))/"take",
           "--seconds",3,"--resolution","HD720","--fps",30)
    elif action=="8":
        run(sys.executable,"-B",ROOT/"setup/p8_lama.py")
    elif action=="9":
        from bt.training_studio import Workspace
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        try:
            root.wait_window(Workspace(root,Path.home()/"BulletTime/captures/training"))
        finally:
            root.destroy()
    else:
        raise ValueError("Choose 1-9")


if __name__=="__main__":
    menu = """
 Orbit Studio  |  ThinkStation P8
 1  First test: app / demo / web / UE export / MP4
 2  Open Orbit Studio
 3  GPU + LIVE + pose model test (03)
 4  Diagnostics: ZED / CUDA / FFmpeg / UE / ComfyUI
 5  Start offline ComfyUI on localhost:8188 (03+04)
 6  Open UE 5.8 project (external UE 5.8 required)
 7  Record ZED 2i for 3 seconds (02 installed)
 8  Local LaMa test (start 5 in another window)
 9  AI Training Studio (offline)
 0  Exit
"""
    if len(sys.argv)>1:
        main(sys.argv[1])
    else:
        while True:
            print(menu)
            choice = input("Select > ").strip()
            if choice=="0":
                break
            try:
                main(choice)
            except Exception as exc:
                print("CHECK:",exc)
            except KeyboardInterrupt:
                print("Stopped")
