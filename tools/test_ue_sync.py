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
    dropout = "--dropout" in sys.argv[2:]
    outage = None
    stale = False
    frames = deque(maxlen=180)
    receipts = []
    buf = io.BytesIO()
    Image.new("RGB",(640,360),"blue").save(buf,"JPEG")
    front = np.zeros((360,480,3),np.uint8)
    front[:,:,0] = 250
    samples = deque(maxlen=180)
    pose = dict(camera_id=7,pan=13.5,tilt=-2,roll=0,zoom=850,focus=20)
    hybrid = SimpleNamespace(snapshot=lambda:list(frames),cfg=dict(delay=80,tolerance=40,
                             freed_delay=10,freed_port=5555),
                             freed=SimpleNamespace(snapshot=lambda:list(samples)))
    camera = "--camera" in sys.argv[2:]
    projection = None
    if camera:
        from bt.ue_lens import Projection
        hybrid.cfg.update(x=1,y=.5,z=-6,yaw=180,tilt_bias=1)
        anchor = dict(camera_id=7,zoom=800,focus=20,size=[640,360],f=[510,510],c=[319.5,179.5],
                      coeff=[.02,0,0,0,0],rms=.1,nodal_mm=[10,0,80])
        projection = Projection({"profiles":[anchor,dict(anchor,zoom=900,f=[610,610])]})
    review = "--review" in sys.argv[2:]
    if review:
        from bt.ue_review import Replay
        from bt.take_review import metadata
        from bt.mock_capture import generate
        from bt.canon import save_pair
        from bt.bundle import Take
        assert camera and not dropout, "review requires --camera and excludes --dropout"
        hybrid.cfg.update(source='simulation')
        take = generate(folder/"take",frames=3,width=480,height=360)
        for n in range(3):
            take.write_frame("cam0",n,front,np.ones(front.shape[:2]))
        ticks = [SimpleNamespace(received=n*.2) for n in range(3)]
        save_pair(take.root,ticks,0,[(.08,buf.getvalue()),(.48,buf.getvalue())],hybrid.cfg,
                  [(.01,pose),(.41,dict(pose,pan=23,zoom=890))])
        take = Take.load(take.root)
        bridge = Replay(take,metadata(take),projection)
    else:
        bridge = Bridge(hybrid,projection=projection)
    script = ROOT/"unreal/test_orbit_editor.py"
    try:
        proc = subprocess.Popen([str(editor),str(project),'-ExecCmds=py '+script.as_posix()+(' --camera' if camera else ''),
                                 '-unattended','-nosplash','-nop4','-windowed','-NoSound','-NoThrottling',
                                 *(['-culture=en'] if '--english' in sys.argv[2:] else []),
                                 '-abslog='+str(folder/"editor.log")],env=dict(os.environ,ORBIT_TEST_REPORT=str(report),ORBIT_TEST_DROPOUT=str(int(dropout))),
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        start = time.monotonic()
        i = j = 0
        while proc.poll() is None:
            now = time.monotonic()-start
            if now>150:
                proc.terminate()
                raise TimeoutError("editor timeout")
            if review:
                bridge.show([0,1,2,1][(len(receipts)//3)%4])
            if dropout and outage is None and len(receipts)>=15:
                outage = now
            phase = now-outage if outage is not None else -1
            while not review and j*1001/60000<=now:
                moment = start+j*1001/60000
                if not .7<=phase<1.4:
                    frames.append((moment,buf.getvalue()))
                if not 0<=phase<1.4:
                    sample = dict(pose,pan=13.5+10*np.sin((moment-start)*1.5),
                                  tilt=-2+4*np.cos((moment-start)*2),zoom=810+10*((j//12)%9)) if camera else pose
                    samples.append((moment-.07,sample))
                j += 1
            if not review and i/30<=now:
                if not 1.4<=phase<3.1:
                    bridge.submit(SimpleNamespace(rgb=[front],sync_time=start+i/30),i)
                i += 1
            receipt = bridge.receipts.status(time.monotonic())
            if receipt["state"]=="stale":
                stale = True
            if receipt["state"]=="drawn" and (not receipts or receipt["sequence"]!=receipts[-1]["sequence"]):
                receipts.append(receipt)
            time.sleep(.002)
        if proc.returncode:
            raise RuntimeError("Editor returned %d. See editor.log"%proc.returncode)
        log = (folder/"editor.log").read_text(encoding="utf-8-sig",errors="replace")
        errors = [line for line in log.splitlines() if ": Error:" in line]
        print("Editor error lines:",len(errors))
        if errors:
            print(errors[0][:180])
        data = json.loads(report.read_text())
        (folder/"receipts.json").write_text(json.dumps(receipts,indent=2),encoding="utf8")
        if camera:
            checks = [row for row in data if row.get("freed")]
            assert len(checks)>=5 and any(x["camera"] for x in receipts), "No camera ACK"
            for row in checks:
                actual = row["actual"]
                expected = row["camera"]
                np.testing.assert_allclose(actual[:3],expected["location"],atol=.01)
                np.testing.assert_allclose(actual[3:6],[expected["rotation"][k] for k in ("yaw","pitch","roll")],atol=.01)
                assert abs(expected["hfov"]-actual[-1])<.01
            assert len({row["freed"]["zoom"] for row in checks})>=2
            assert np.ptp([row["actual"][3] for row in checks])>1
            assert all(not row.get("camera_updated") for row in data if not row.get("freed"))
        if review:
            assert len(data)==30 and {r["frame"] for r in data}=={0,1,2}
            assert all(r["source"]=="review" for r in data)
            for row in data:
                visible = row["frame"]!=1
                a,b = row["pixels"]
                assert a[0]>180 and (b[2]>180)==visible and row["camera_updated"]==visible
            assert any(not r["rear"] for r in receipts)
            print("review verified",len(data),"editor frames",len(receipts),"responses")
            return
        if dropout:
            stages = {row["stage"] for row in data}
            assert {"paired","pose_lost","rear_lost","cleared","recovered"}<=stages,stages
            assert stale and any(not r["rear"] for r in receipts)
            assert any(r["rear"] and not r["freed"] for r in receipts)
            for row in data:
                a,b = row["pixels"]
                assert (a[0]>180)==(row["stage"]!="cleared")
                assert (b[2]>180)==(row["stage"] not in ("rear_lost","cleared"))
            print("dropout verified",len(data),"frames",sorted(stages))
            return
        assert len(data)==30
        assert len(receipts)>=5 and all(r["rear"] for r in receipts),len(receipts)
        assert sum(r["freed"] for r in receipts)>=.8*len(receipts)
        assert len({r["sequence"] for r in receipts}&{r["sequence"] for r in data})>=5
        for row in data:
            a,b = row["pixels"]
            assert a[0]>180 and b[2]>180 and a[2]<60 and b[0]<60, row
            assert abs(row["skew_ms"])<=8.35
            assert row["left_red"]<20, row
            if not camera:
                assert row["freed"]["pan"]==13.5, row
        print("verified",len(data),"pairs,",len(receipts),"editor responses, p95 ms",
              np.percentile([r["total_ms"] for r in receipts],95))
    finally:
        bridge.close()


if __name__=="__main__":
    main()
