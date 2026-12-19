"""CR-N300 preset handoff. No camera or external network is used."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from types import SimpleNamespace
import threading
import time

import pytest

from bt import canon
from bt.canon_tracking import Driver,parse_ptz
from bt.capture_zed import command_for_line


def config(**changes):
    return dict(dict(source="rtsp://127.0.0.1/cam",host="127.0.0.1",delay=0,tolerance=40,
                     x=0,y=0,z=-6,yaw=180,preset_on="7",preset_off="8"),**changes)


def rig():
    return SimpleNamespace(cfg=canon.validate(config()),mode="fixed",aim=(10,(15,3)),heartbeat=10,
                           preview=(10,"image"),missing=None,stop=threading.Event(),armed=False,control="idle")


@pytest.mark.parametrize("changes",[dict(preset_on=""),dict(preset_off="07"),dict(preset_on="1&x"),
                                    dict(preset_off=101),dict(host=""),dict(preset_on=-1)])
def test_preset_validation(changes):
    with pytest.raises(ValueError):
        canon.validate(config(**changes))


def test_parse_manual():
    assert parse_ptz("ptz manual -168 89")=="ptz manual -168.00 89.00"
    for bad in ("ptz manual nan 0","ptz manual 169 0","ptz manual 0 -30","ptz manual 5","ptz preset 4"):
        assert command_for_line(bad)=="help"


def test_hybrid_handoff_and_operator_confirmation(monkeypatch):
    actions = []
    monkeypatch.setattr(canon,"xc",lambda cfg,v:actions.append(v))
    h = rig()
    d = Driver(h)
    d.tick(10,"ptz hybrid")
    h.aim = None
    h.missing = 10.1
    d.tick(10.1)
    h.missing = 11
    h.preview = (11,"image")
    d.tick(11)
    assert len(actions)==2
    d.tick(11.2)
    assert actions==[{"c.1.pan":1500,"c.1.tilt":300},{"c.1.pan":"stop","c.1.tilt":"stop"},{"p":7}]
    h.aim = (11.3,(0,0))
    d.tick(11.3,"ptz on")
    d.tick(11.4,"ptz manual 30 15")
    assert h.mode=="canon" and len(actions)==3
    d.tick(11.41,"ptz off")
    d.tick(11.42,"ptz on")
    assert h.mode=="verify" and actions[-1]=={"p":8} and len(actions)==4
    d.tick(11.43,"ptz confirm")
    d.tick(11.44,"ptz manual 30 15")
    assert actions[-1]=={"c.1.pan":3000,"c.1.tilt":1500}
    d.tick(11.45,"ptz fixed")
    assert h.mode=="fixed" and actions[-1]["c.1.pan"]=="stop"


@pytest.mark.parametrize("cause",["preview","heartbeat","shutdown"])
def test_native_watchdog(monkeypatch,cause):
    sent = []
    monkeypatch.setattr(canon,"xc",lambda cfg,v:sent.append(v))
    h = rig()
    d = Driver(h)
    d.tick(10,"ptz canon")
    if cause=="shutdown":
        h.stop.set()
    if cause=="heartbeat":
        h.preview = (13,"image")
    d.tick(13 if cause=="heartbeat" else 10.6 if cause=="preview" else 10)
    assert sent==[{"p":7},{"p":8}] and h.mode=="verify"


def test_preset_http():
    paths = []
    class XC(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            paths.append(self.path)
            self.send_response(200)
            self.send_header("Livescope-Status","0")
            self.end_headers()
            self.wfile.write(b"p=7\r\np.ptztime=10000\r\n")
    with HTTPServer(("127.0.0.1",0),XC) as server:
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            cfg = config(host="127.0.0.1:%d"%server.server_port)
            canon.xc(cfg,{"p":7})
            with pytest.raises(RuntimeError):
                canon.xc(cfg,{"p":8})
            assert paths==["/-wvhttp-01-/control.cgi?p=7","/-wvhttp-01-/control.cgi?p=8"]
        finally:
            server.shutdown()
            thread.join()


def test_rejected_preset_recovery(monkeypatch):
    sent = []
    def send(cfg,v):
        sent.append(v)
        if v=={"p":7}:
            raise TimeoutError()
    monkeypatch.setattr(canon,"xc",send)
    monkeypatch.setattr(canon.Hybrid,"receive",lambda self:None)
    h = canon.Hybrid(config(),1)
    try:
        h.preview = time.monotonic(),"preview"
        h.command("ptz canon")
        for _ in range(100):
            if h.mode=="fault":
                break
            time.sleep(.01)
        assert h.mode=="fault" and sent==[{"p":7},{"p":8}]
        h.command("ptz manual 15 5")
        time.sleep(.2)
        assert len(sent)==2
    finally:
        h.close()


def test_explicit_off_and_recovery(monkeypatch):
    sent = []
    monkeypatch.setattr(canon,"xc",lambda cfg,v:sent.append(v))
    h = rig()
    d = Driver(h)
    d.tick(10,"ptz native-off")
    d.tick(10.1,"ptz manual 15 0")
    assert sent==[{"p":8}] and h.mode=="verify"
    d.tick(10.2,"ptz confirm")
    d.tick(10.3,"ptz manual 15 0")
    assert sent[-1]=={"c.1.pan":1500,"c.1.tilt":0}


def test_gui_modes_and_no_implicit_motion(monkeypatch,tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.canon_ui import Tracking
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    try:
        calls = []
        app = SimpleNamespace(signal=calls.append,canon_config=canon.validate(config()))
        info = dict(image="jpeg",control="idle",mode="fixed",target=None)
        packet = {"canon":info}
        monitor = SimpleNamespace(app=app,window=root,director=SimpleNamespace(packet=packet))
        ui = Tracking(monitor,root)
        canvas = tk.Canvas(root)
        ui.choice.set("Canon 내장 추적")
        ui.caption()
        assert not calls
        ui.switch()
        assert calls==["ptz canon\n"]
        info.update(mode="canon",control="ON requested")
        ui.update(packet,canvas)
        assert calls[-1]=="ptz ping\n"
        ui.halt()
        assert calls[-1]=="ptz off\n"
        info.update(mode="verify",control="check OFF")
        ui.update(packet,canvas)
        ui.switch()
        assert calls[-1]=="ptz confirm\n"
        info.update(mode="fixed",control="idle")
        ui.update(packet,canvas)
        ui.choice.set("수동 PTZ")
        ui.caption()
        ui.pan.set("300")
        ui.switch()
        assert calls[-1]=="ptz confirm\n"
        ui.pan.set("15")
        ui.switch()
        assert calls[-1]=="ptz manual 15.00 0.00\n"
    finally:
        root.destroy()
