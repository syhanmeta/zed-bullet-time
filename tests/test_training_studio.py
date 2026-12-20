import json
import shutil
import subprocess
import time
import tkinter as tk

from PIL import Image
import pytest

from bt.training_review import Review,compare,import_media
from bt.training_studio import Workspace


def session(root,name,colors):
    folder = root.parent/name
    folder.mkdir()
    for n,color in enumerate(colors):
        Image.new("RGB",(30,20),color).save(folder/("%02d.png"%n))
    return Review(import_media(root,folder))


def test_holdout_and_preserve(tmp_path):
    root = tmp_path/"training"
    a = session(root,"a",["red","blue","green"])
    b = session(root,"b",["darkred","darkblue"])
    for s in [a,b]:
        s.edit(s.folder.name,0,"dunk")
        s.edit(s.folder.name,1,"shot")
    a.edit("game",2,"reject")
    assert a.export()==2
    dest = a.folder/"studio-confirmed.jsonl"
    before = dest.read_bytes()
    assert json.loads(before.splitlines()[0])["seq"]==1
    assert compare(root,"game")["scores"]=={"1NN":1,"centroid":1}
    b.edit("GAME")
    with pytest.raises(ValueError):
        compare(root,"game")
    assert len(list(root.glob("run-*")))==1
    old = Review(a.folder)
    a.edit("game",0,"block")
    with pytest.raises(ValueError):
        old.edit("game",0,"shot")
    (a.folder/a.rows[1]["file"]).write_bytes(b"broken")
    with pytest.raises(OSError):
        a.export()
    assert dest.read_bytes()==before
    assert "손상 1장" in a.audit()


def test_candidate_time_zero_and_mismatch(tmp_path):
    s = session(tmp_path/"training","a",["red","blue"])
    path = s.folder/"samples.jsonl"
    rows = path.read_text().splitlines()
    for t in [0,0.1]:
        for action in ["candidate","confirmed"]:
            rows.insert(-1,json.dumps(dict(type="note",action=action,sport="basketball",
                         event=dict(time=t,seq=1,kind="dunk"))))
    path.write_text("\n".join(rows))
    s = Review(s.folder)
    assert s.invalid==1 and s.labels=={0:"dunk"}
    s.edit("game",0,"shot")
    assert Review(s.folder).labels=={0:"shot"}
    path.write_text(path.read_text()+"\n")
    with pytest.raises(ValueError):
        Review(s.folder)


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="needs FFmpeg")
def test_video(tmp_path):
    path = tmp_path/"demo.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=size=80x60:rate=15",
                    "-t","5","-c:v","mpeg4",str(path)],check=True)
    s = Review(import_media(tmp_path/"training",path,1))
    assert len(s.rows)==20 and s.times[-1]==pytest.approx(4.8)
    assert s.bounds(3)==(0,9)


def test_workspace(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    try:
        s = session(tmp_path/"training","a",["red","blue","green"])
        w = Workspace(root,s.folder.parent)
        def wait():
            end = time.monotonic()+5
            while w.busy and time.monotonic()<end:
                root.update()
                time.sleep(.01)
            assert w.ready(),w.status["text"]
        wait()
        w.seek(1)
        w.edit("block")
        w.clip()
        assert w.i==0
        w.play()
        w.events.selection_set(0)
        w.select()
        assert w.i==1 and w.timer is None
        w.audit()
        wait()
        w.export()
        wait()
        assert Review(s.folder).labels=={1:"block"}
        w.history().destroy()
        other = session(tmp_path/"training","other",["red","black"])
        other.edit("different",0,"dunk")
        other.edit("different",1,"block")
        compare(tmp_path/"training",s.folder.name)
        report = w.history()
        assert "1NN" in report.winfo_children()[0].winfo_children()[-1].get("1.0","end")
        w.close()
    finally:
        root.destroy()
