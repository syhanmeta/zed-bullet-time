"""Hardware-free checks for hybrid replay and Canon XC."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest

from bt.canon import angles, validate, match_frames, save_pair, canon_move
from bt.capture_zed import command_for_line
from bt.director import focus
from bt.dual_replay import pair
from bt.mock_capture import generate


def config(**kwargs):
    return dict(dict(source="rtsp://127.0.0.1/source",x=0,y=0,z=-6,yaw=180,
                     delay=0,tolerance=40,host="127.0.0.1"),**kwargs)


def test_world_and_bearing():
    camera = SimpleNamespace(width=200,height=100,cx=99.5,cy=49.5,fx=100,fy=100,
                             pose=np.diag([1,-1,-1,1]))
    xyz = focus(camera,np.full((100,200),3000,np.uint16),[.6,.1,.9,.9])
    assert angles(config(),xyz)==(-26.57,0)
    assert angles(config(),[0,3,-3])==(0,45)
    assert angles(config(),[0,0,-7]) is None
    assert angles(config(),[0,0,-6]) is None
    assert angles(config(yaw=-180),[0,0,-3])==(0,0)


@pytest.mark.parametrize("changes",[dict(delay=float("nan")),dict(tolerance=0),dict(host="127.0.0.1/foo"),
                                    dict(source="http://example.org"),dict(source="rtsp://a/\nb")])
def test_validate_failures(changes):
    with pytest.raises(ValueError):
        validate(config(**changes))


def test_mixed_fps_delay_and_gap():
    stamps = [100+i/30 for i in range(600)]
    frames = [(100+.12+i/59.94,b"x") for i in range(1200) if i not in range(300,320)]
    rows = list(match_frames(stamps,frames,120,12))
    assert rows[0]==(0,0)
    assert rows[155][0] is None
    assert rows[-1][0]==1197-20  # twenty missing samples are absent from the list
    for stamp,(j,skew) in zip(stamps,rows):
        nearest = min(abs(t-.12-stamp)*1000 for t,_ in frames)
        assert abs(skew)==pytest.approx(nearest,abs=.00051)
        assert (j is not None)==(nearest<=12)
    assert list(match_frames([1],[],0,50))==[(None,None)]


def test_pair_no_leak_or_false_rear(tmp_path):
    t = generate(tmp_path/"take",frames=3,width=128,height=80)
    ticks = [SimpleNamespace(received=1+i*.1) for i in range(3)]
    meta = save_pair(t.root,ticks,1,[(1.,b"a"),(1.2,b"b")],
                     config(source="rtsp://user:private@127.0.0.1/cam",password="private"))
    assert not meta["event_matched"] and meta["matched"]==2
    assert "private" not in (t.root/"canon/sync.json").read_text()
    assert pair(t,1,meta["frames"],False).size==(1280,720)
    with pytest.raises(FileExistsError):
        save_pair(t.root,ticks,1,[],config())
    assert json.loads((t.root/"canon/sync.json").read_text())==meta


def test_aim_protocol():
    line = "aim 87 .1 .1 .9 .95"
    assert command_for_line(line)==line
    for bad in ("aim 1 .3 .3 nan .8","aim 1 .9 .2 .3 .6","aim 1","ptz auto"):
        assert command_for_line(bad)=="help"


def test_xc_loopback():
    calls = []
    class XC(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(urlsplit(self.path))
            self.send_response(200)
            self.send_header("Livescope-Status","301" if len(calls)==2 else "0")
            self.end_headers()
            self.wfile.write(b"c.1.pan:=-1245\r\nc.1.tilt:=765\r\n")
    with HTTPServer(("127.0.0.1",0),XC) as server:
        th = threading.Thread(target=server.serve_forever,daemon=True)
        th.start()
        try:
            cfg = config(host="127.0.0.1:%s"%server.server_port)
            canon_move(cfg,(-12.45,7.65))
            assert calls[0].path=="/-wvhttp-01-/control.cgi"
            assert parse_qs(calls[0].query)=={"c.1.pan":["-1245"],"c.1.tilt":["765"]}
            with pytest.raises(RuntimeError):
                canon_move(cfg,(0,0))
            with pytest.raises(ValueError):
                canon_move(cfg,(180,0))
            assert len(calls)==2
        finally:
            server.shutdown()
            th.join()


def test_drive_stops_on_stale_depth_or_lost_stream(monkeypatch):
    from bt import canon
    import time
    monkeypatch.setattr(canon.Hybrid,"receive",lambda self:None)
    sent = []
    def send(cfg,position):
        sent.append(position)
    monkeypatch.setattr(canon,"canon_move",send)
    h = canon.Hybrid(config(),2)
    try:
        camera = SimpleNamespace(width=200,height=100,cx=99.5,cy=49.5,fx=100,fy=100,
                                 pose=np.diag([1,-1,-1,1]))
        tick = SimpleNamespace(received=time.monotonic(),depth_mm=[np.full((100,200),3000,np.uint16)])
        h.preview = time.monotonic(),"preview"
        h.point(camera,tick,[.6,.1,.9,.9])
        assert h.metadata()["target"]==(-26.57,0)
        assert not sent
        h.armed = True
        for _ in range(40):
            if sent:
                break
            time.sleep(.01)
        assert sent==[(-26.57,0)]
        h.preview = None
        for _ in range(50):
            if len(sent)>1:
                break
            time.sleep(.01)
        assert sent==[(-26.57,0),None]
        tick.depth_mm[0].fill(0)
        h.point(camera,tick,[.6,.1,.9,.9])
        assert h.aim is None
    finally:
        h.close()


def test_tracking_gui_select_arm_hide(tmp_path,monkeypatch, tk_cleanup):
    import base64
    import io
    from queue import Queue
    import time
    from PIL import Image
    tk = pytest.importorskip("tkinter")
    from bt import director_ui
    from bt.control import Console
    from bt.live import Monitor
    from bt.canon_ui import settings
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    fake = SimpleNamespace(results=Queue(),submit=lambda p:None,close=lambda:None)
    monkeypatch.setattr(director_ui,"Detector",lambda:fake)
    app = Console(root,tmp_path)
    app.canon_config = config()
    settings(app)
    root.grab_current().destroy()
    app.replay = True
    calls = []
    app.signal = calls.append
    m = app.monitor = Monitor(app)
    try:
        root.update()
        image = io.BytesIO()
        Image.new("RGB",(160,90)).save(image,"JPEG")
        jpg = base64.b64encode(image.getvalue()).decode("ascii")
        view = dict(serial="mock",timestamp=100.,fps=15,valid=95,drops=0,image=jpg)
        t = time.monotonic()
        fake.results.put((23,t,dict(players=[[.25,.2,.75,.8,.96]],balls=[])))
        pkt = dict(seq=24,clock=t,views=[view],fps=15,filled=24,capacity=45,
                   canon=dict(image=jpg,state="live",control="idle",target=None))
        m.show(pkt)
        assert len(m.cells)==2 and m.director.modes[m.director.output.current()]=="hybrid"
        x,y,w,h = m.director.bounds
        m.tracking.select(SimpleNamespace(x=x+w/2,y=y+h/2))
        m.show(pkt)
        assert calls[-1].startswith("aim 23 ")
        m.tracking.switch()
        assert "ptz on\n" not in calls
        pkt["canon"]["target"] = [5,10]
        pkt["canon"]["target_seq"] = 22
        pkt["canon"]["target_box"] = [.25,.2,.75,.8]
        m.tracking.switch()
        assert "ptz on\n" not in calls
        pkt["canon"]["target_seq"] = 23
        m.tracking.switch()
        assert calls[-1]=="ptz on\n"
        m.hide()
        assert calls[-2:]==["ptz off\n","ptz hold\n"]
        m.director.mark()
        assert calls[-1]=="mark 0 hybrid manual basketball\n"
    finally:
        m.director.close()
        root.destroy()
