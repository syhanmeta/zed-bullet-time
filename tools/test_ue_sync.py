"""Run a local 30/59.94 preview into an isolated UE Editor process."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from collections import deque
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from bt.ue_live import Bridge


def main():
    editor = Path.home()/"Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe"
    project = Path(os.getenv("BT_UE_PROJECT","D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject"))
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    report = folder/"test.json"
    frames = deque(maxlen=180)
    buf = io.BytesIO()
    Image.new("RGB",(640,360),"blue").save(buf,"JPEG")
    front = np.zeros((360,640,3),np.uint8)
    front[:,:,0] = 250
    hybrid = SimpleNamespace(snapshot=lambda:list(frames),cfg=dict(delay=80,tolerance=40),freed=None)
    bridge = Bridge(hybrid)
    script = ROOT/"unreal/test_orbit_editor.py"
    try:
        proc = subprocess.Popen([str(editor),str(project),'-ExecCmds=py '+script.as_posix(),
                                 '-unattended','-nosplash','-nop4','-windowed','-NoSound','-NoThrottling',
                                 '-abslog='+str(folder/"editor.log")],env=dict(os.environ,ORBIT_TEST_REPORT=str(report)),
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        start = time.monotonic()
        i = j = 0
        while proc.poll() is None:
            now = time.monotonic()-start
            if now>150:
                proc.terminate()
                raise TimeoutError("editor timeout")
            while j*1001/60000<=now:
                frames.append((start+j*1001/60000,buf.getvalue()))
                j += 1
            if i/30<=now:
                bridge.submit(SimpleNamespace(rgb=[front],sync_time=start+i/30),i)
                i += 1
            time.sleep(.002)
        data = json.loads(report.read_text())
        assert len(data)==30
        for row in data:
            a,b = row["pixels"]
            assert a[0]>180 and b[2]>180 and a[2]<60 and b[0]<60, row
            assert abs(row["skew_ms"])<=8.35
        print(len(data),data[0],data[-1])
    finally:
        bridge.close()


if __name__=="__main__":
    main()
