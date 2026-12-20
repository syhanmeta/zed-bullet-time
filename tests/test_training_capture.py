import base64
import io
import json
import queue
import threading
from types import SimpleNamespace

from PIL import Image
import pytest

from bt.training_capture import TrainingCapture
from tools.training_index import export


def jpeg():
    data = io.BytesIO()
    Image.new("RGB",(160,90),"red").save(data,"JPEG")
    return base64.b64encode(data.getvalue()).decode()


def finish(writer):
    writer.close()
    writer.thread.join(3)
    assert not writer.thread.is_alive()


def test_window_and_latest_review(tmp_path):
    writer = TrainingCapture(tmp_path,reserve=0)
    image = jpeg()
    start = writer.start
    try:
        assert not writer.frame(dict(seq=0,clock=start-1))
        event = dict(seq=16,time=start+1.5,kind="dunk")
        for n in range(40):
            assert writer.frame(dict(seq=n+1,clock=start+n/10,views=[dict(image=image)]))
            if n==19:
                for action in ("candidate","auto_request","rejected","confirmed"):
                    assert writer.note(action,event,"basketball")
        writer.note("manual",dict(seq=40,time=start+3.9,kind="manual"),"basketball")
    finally:
        finish(writer)
    assert not writer.error and not writer.dropped and writer.skipped
    assert not writer.note("candidate",event,"basketball")
    out = writer.folder/"index.jsonl"
    assert export(writer.folder,out)==2
    a,b = map(json.loads,out.read_text().splitlines())
    assert a["label"]=="dunk" and a["requests"]==["auto_request"]
    assert [p["seq"] for p in a["frames"]]==list(range(6,27))
    assert b["label"] is None
    assert export(writer.folder,tmp_path/"verified",True)==1
    with pytest.raises(FileExistsError):
        export(writer.folder,out)
    assert len(list(writer.folder.glob("*.jpg")))==writer.saved


def test_blocked_disk_never_blocks_reader(tmp_path,monkeypatch):
    gate = threading.Event()
    original = TrainingCapture.consume
    def slow(self,stream):
        gate.wait(3)
        original(self,stream)
    monkeypatch.setattr(TrainingCapture,"consume",slow)
    writer = TrainingCapture(tmp_path,reserve=0)
    image = jpeg()
    try:
        for i in range(100):
            writer.frame(dict(seq=i,clock=writer.start+i/20,views=[dict(image=image)]))
        assert writer.queue.qsize()==48 and writer.dropped==52
        event = dict(seq=95,time=writer.start+4.75,kind="jump")
        assert writer.note("candidate",event,"basketball")
        assert writer.note("confirmed",event,"basketball")
    finally:
        gate.set()
        finish(writer)
    assert export(writer.folder,tmp_path/"no_peak",True)==0


@pytest.mark.parametrize("options",[dict(limit=1),dict(reserve=10**18)])
def test_storage_failure(tmp_path,options):
    writer = TrainingCapture(tmp_path,**options)
    finish(writer)
    assert writer.error and writer.saved==0
    with pytest.raises(ValueError):
        export(writer.folder,tmp_path/"bad")


def test_session_limit_finalizes_existing_images(tmp_path):
    writer = TrainingCapture(tmp_path,limit=2000,reserve=0)
    try:
        for i in range(4):
            writer.frame(dict(seq=i+1,clock=writer.start+i/10,views=[dict(image=jpeg())]))
        writer.note("candidate",dict(seq=2,kind="jump",time=writer.start+.1),"basketball")
    finally:
        finish(writer)
    assert writer.saved==1 and writer.reason and not writer.error
    assert writer.used<=writer.limit
    assert export(writer.folder,tmp_path/"events")==1


def test_live_review(tmp_path,monkeypatch,tk_cleanup):
    import tkinter as tk
    from bt import director_ui
    from bt.control import Console
    from bt.live import Monitor
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    fake = SimpleNamespace(results=queue.Queue(),submit=lambda p:None,close=lambda:None)
    monkeypatch.setattr(director_ui,"Detector",lambda:fake)
    app = Console(root,tmp_path)
    app.replay = True
    app.live_body = False
    commands = []
    app.signal = commands.append
    monitor = app.monitor = Monitor(app)
    d = monitor.director
    def widgets(parent):
        for w in parent.winfo_children():
            yield w
            yield from widgets(w)
    def click(text):
        next(w for w in widgets(d.training_window) if isinstance(w,tk.Button) and w["text"]==text).invoke()
    try:
        assert d.training is None
        d.training_button.invoke()
        click("수집 시작")
        writer = d.training
        now = writer.start+.1
        frame = dict(seq=1,clock=now,filled=1,views=[dict(image=jpeg())])
        d.packet = frame
        writer.frame(frame)
        d.suggest(dict(seq=1,time=now,kind="dunk",importance=90,framing=80,box=[.2,.1,.5,.8]))
        d.approve()
        root.after(600,root.quit)
        root.mainloop()
        choice = next(w for w in widgets(d.training_window) if isinstance(w,director_ui.ttk.Combobox))
        choice.current(0)
        click("오탐")
        click("수집 중지")
        finish(writer)
        export(writer.folder,tmp_path/"events")
        record = json.loads((tmp_path/"events").read_text())
        assert record["review"]=="rejected" and record["label"] is None
        assert record["requests"]==["operator_request"]
        root.after(550,root.quit)
        root.mainloop()
        click("수집 종료 후 검수본 내보내기")
        root.after(600,root.quit)
        root.mainloop()
        assert next(writer.folder.glob("confirmed-*.jsonl")).read_text()==""
        click("수집 시작")
        second = d.training
        assert second.folder!=writer.folder
    finally:
        d.close()
        monitor.window.destroy()
        root.destroy()
    second.thread.join(2)
    assert not second.thread.is_alive()
