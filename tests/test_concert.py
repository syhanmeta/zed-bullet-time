"""Concert conversion, clock sharing and operator workflow."""
import json
import time
from urllib import request,error

import pytest

from bt.concert import Room,scan
from bt.mock_capture import generate


def read(url):
    with request.urlopen(url,timeout=3) as r:
        return r.read()


@pytest.mark.parametrize("count,surround",[(1,False),(2,False),(4,True)])
def test_stage_projection_and_session(tmp_path,count,surround):
    root = tmp_path/"take"
    generate(root,frames=6,cameras=count,width=120,height=68)
    out = tmp_path/"prepared"
    scan(root,out)
    room = Room(out,"Afterglow")
    try:
        url = room.url
        info = json.loads(read(url+"stage.json"))
        assert info["count"]==3 and info["surround"]==surround
        assert info["valid"]==3 and len(info["tracks"]["0"])==3
        assert info["duration"]==pytest.approx(.2)
        assert info["fps"]==15 and info["title"]=="Afterglow"
        blob = read(url+"1.bin")
        assert len(blob)%10==0 and min(blob[9::10])>0
        first = json.loads(read(url+"clock"))
        assert b"concert.js" in read(url)
        time.sleep(.02)
        assert json.loads(read(url+"clock"))["elapsed"]>first["elapsed"]
        for bad in ["3.bin","take.json","../take.json","cam0/000000_rgb.png","stage.py"]:
            with pytest.raises(error.HTTPError) as exc:
                read(url+bad)
            exc.value.close()
            assert exc.value.code==404
        with pytest.raises(error.HTTPError) as exc:
            read(url.replace(room.prefix,"/"))
        exc.value.close()
    finally:
        room.close()


def test_menu_and_scan(tmp_path,monkeypatch, tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.control import Console
    generate(tmp_path/"show",frames=4,width=120,height=68)
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    root.withdraw()
    visits = []
    monkeypatch.setattr("webbrowser.open",visits.append)
    app = Console(root,tmp_path)
    ui = app.ui
    panel = ui.concert
    try:
        assert len(ui.tabs)==2
        ui.tabs[1].invoke()
        assert panel.page.winfo_manager()=="pack" and not ui.tools.winfo_manager()
        assert not ui.rebuild.winfo_manager()
        panel.scan_button.invoke()
        end = time.monotonic()+20
        while app.proc and time.monotonic()<end:
            root.update()
            time.sleep(.02)
        assert panel.prepared and (panel.folder/"stage.json").exists()
        panel.launch.invoke()
        assert visits==[panel.link.get()]
        assert not json.loads(read(visits[0]+"stage.json"))["demo"]
        ui.tabs[0].invoke()
        assert ui.tools.winfo_manager()=="pack" and not panel.page.winfo_manager()
        assert app.take.get()=="show"
        ui.tabs[1].invoke()
        panel.end.invoke()
        assert not panel.link.get() and panel.room is None
        panel.demo()
        panel.open()
        assert json.loads(read(visits[1]+"stage.json"))["demo"]
        assert visits[0]!=visits[1]
    finally:
        app.close()


def test_detail_budget_invalid_depth_and_source_resolution(tmp_path):
    import numpy as np
    from bt.concert import cloud
    from bt.bundle import Take
    generate(tmp_path/"source",frames=2,cameras=1,width=180,height=102)
    take = Take.load(tmp_path/"source")
    cam = take.cameras[0]
    pivot = np.array(take.pivot)
    depth = np.full((102,180),3,np.float32)
    rgb = np.full((102,180,3),120,np.uint8)
    def encode(width,detail):
        return cloud(cam,pivot,width,depth,rgb,detail,[(0,0,0)])
    assert encode(180,True)==encode(180,False)
    dense = encode(60,True)
    assert len(encode(60,False)) < len(dense) <= 2*60*34*10
    assert min(dense[9::10]) < min(encode(60,False)[9::10])
    depth[:,:90] = np.nan
    points = np.frombuffer(encode(60,True),dtype=[("xyz","<i2",3),("color","u1",4)])
    assert len(points) and (points["xyz"][:,0]>=0).all()
    depth.fill(0)
    assert encode(60,True)==b""
