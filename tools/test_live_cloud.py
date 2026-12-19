"""Start a local rehearsal and test the transient UE point cloud without GLB imports."""
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]


def main():
    dest = Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True,exist_ok=False)
    editor = Path.home()/"Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe"
    project = Path(os.getenv("BT_UE_PROJECT","D:/UnrealProjects58/ZedBulletTime/ZedBulletTime.uproject"))
    script = root/"unreal/test_live_cloud.py"
    report = dest/"frames.json"
    child = subprocess.Popen([sys.executable,"-u","-m","bt","concert-live","--take",str(root/"captures/ring4")],
                             cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        line = child.stdout.readline()
        url = json.loads(line.split(" ",1)[1])["url"]
        env = dict(os.environ,ORBIT_CLOUD_URL=url,ORBIT_CLOUD_REPORT=str(report))
        env.pop("PYTHONPATH",None)
        subprocess.run([str(editor),str(project),"-ExecCmds=py "+script.as_posix(),"-unattended",
                        "-nosplash","-nop4","-windowed","-NoSound","-NoThrottling","-abslog="+str(dest/"editor.log")],
                        env=env,timeout=170,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        rows = json.loads(report.read_text())
        assert len(rows)==30 and all(0<x["visible"]<=x["points"]<=6000 for x in rows)
        assert all(a["seq"]<b["seq"] for a,b in zip(rows,rows[1:]))
        print(rows[0],rows[-1])
    finally:
        if child.poll() is None:
            child.communicate("q\n",timeout=10)


if __name__=="__main__":
    main()
