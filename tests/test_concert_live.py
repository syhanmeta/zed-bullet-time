"""Live fan-out, discontinuities and the actual console-to-subprocess path."""
import json
import os
from pathlib import Path
import struct
import threading
import time
from urllib import request,error

import numpy as np
import pytest

from bt.concert_live import LiveStage,Room
from bt.mock_capture import generate


def unpack(raw):
    n, = struct.unpack_from("!I",raw)
    head = json.loads(raw[4:4+n])
    assert head["points"]*10 == len(raw)-n-4
    return head


def get(url):
    with request.urlopen(url,timeout=3) as r:
        return r.read()


def test_only_latest_and_missing_depth(tmp_path):
    take = generate(tmp_path/"test",frames=3,width=120,height=68)
    stage = LiveStage(take.cameras,take.pivot,"rehearsal")
    room = Room(None,"A",live=stage)
    try:
        info = json.loads(get(room.url+"stage.json"))
        assert info["live"] and not info["surround"] and not info["audio"]
        with pytest.raises(error.HTTPError) as exc:
            get(room.url+"0.bin")
        exc.value.close()
        rgb = take.read_rgb("cam0",0)
        depth = take.read_depth_m("cam0",0)
        for i in range(1,10):
            stage.publish([rgb],[depth],take.read_bodies(i%3),time.monotonic())
        latest = get(room.url+"live/1")
        assert latest==get(room.url+"live/8")
        meta = unpack(latest)
        assert meta["seq"]==9 and meta["points"]>0 and "0" in meta["tracks"]
        assert not stage.after(9,timeout=.01)
        stage.publish([rgb],[np.zeros_like(depth)],[],time.monotonic())
        blank = unpack(get(room.url+"live/9"))
        assert blank["points"]==0 and not blank["tracks"]
        reader = threading.Thread(target=stage.after,args=(10,8))
        reader.start()
        stage.close()
        reader.join(1)
        assert not reader.is_alive() and stage.after(0)==b""
    finally:
        room.close()


@pytest.mark.parametrize("zed",[False,True])
def test_operator_broadcast(zed,tmp_path,monkeypatch,tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.control import Console,ROOT
    generate(tmp_path/"demo",frames=5,cameras=3,width=120,height=68)
    monkeypatch.setenv("PYTHONPATH",os.pathsep.join(map(str,[ROOT/"tests/fake_pyzed",ROOT/".deps"])))
    urls = []
    monkeypatch.setattr("webbrowser.open",urls.append)
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    root.withdraw()
    app = Console(root,tmp_path)
    ui = app.ui.concert
    def wait(pred):
        end = time.monotonic()+15
        while not pred() and time.monotonic()<end:
            root.update()
            time.sleep(.02)
        assert pred(),app.log.get("1.0","end")[-500:]
    try:
        app.ui.switch(1)
        ui.broadcast(None if zed else "demo",True)
        wait(lambda:bool(urls) or app.proc is None)
        assert urls==[ui.link.get()]
        info = json.loads(get(urls[0]+"stage.json"))
        assert info["source"]==("zed" if zed else "rehearsal")
        assert info["surround"]!=zed
        frame = unpack(get(urls[0]+"live/0"))
        assert frame["tracks"] and frame["points"]>0
        assert unpack(get(urls[0]+"live/"+str(frame["seq"])))["seq"]>frame["seq"]
        app.ui.switch(0)
        assert app.ui.mode==1
        ui.end.invoke()
        wait(lambda:app.proc is None)
        assert not ui.broadcasting and not ui.link.get()
        app.ui.switch(0)
        assert app.ui.mode==0
    finally:
        if app.proc:
            ui.stop()
            wait(lambda:app.proc is None)
        app.close()
