import base64
import io
import json
import queue
import time
from types import SimpleNamespace

import numpy as np
import pytest

from bt.capture_zed import command_for_line
from bt.framing import Framer, FULL, rear_advice
from bt.framing_demo import camera, scene, compare
from bt.rig_plan import DEFAULTS

CAM = camera(DEFAULTS)
A = [.12,.25,.28,.7,.94]
B = [.65,.15,.9,.7,.87]


def test_motion_lookahead_and_reset():
    f = Framer(1)
    def move(x):
        return [(1, [x,.3,x+.1,.6,.92])]
    f.update(0, move(.21))
    shot = f.update(.2, move(.26))
    assert (shot.rect[0]+shot.rect[2])/2 > .31
    assert f.update(.18, []) is shot
    assert f.update(.3, []).state == "hold"
    assert f.update(.4, move(.3)).state == "active"
    assert f.update(1., move(.3)).state == "lost"


def test_overlap_never_transfers_selection():
    f = Framer(1)
    first = f.update(0, [(1,A)])
    shot = f.update(.1, [(1,A),(2,A)])
    assert shot.state == "blocked" and shot.rect == first.rect
    assert f.update(.5, [(1,B),(2,A)]).state == "lost"
    assert f.update(.6, [(1,B),(2,A)]).rect == FULL
    assert Framer(2).update(.7, [(1,B),(2,A)]).ids == (2,)


def test_group_holds_missing_person_and_falls_back():
    f = Framer()
    f.update(0, [(1,A),(2,B)])
    s = f.update(.15, [(1,A)])
    assert s.state == "hold" and s.rect[2]>=B[2] and s.advice is None
    assert f.update(.4, [(1,A)]).state == "active"
    assert f.update(.6, []).state == "hold"
    assert f.update(.8, []).rect == FULL


def test_randomized_borders_and_coverage():
    rng = np.random.default_rng(562)
    f = Framer()
    for step in range(400):
        tracks = []
        for i in range(rng.integers(1,6)):
            x,r = sorted(rng.random(2))
            y,b = sorted(rng.random(2))
            tracks.append((i,[x,y,r,b,.91]))
        a,b,c,d = f.update(step*.1, tracks).rect
        assert 0<=a<c<=1 and 0<=b<d<=1
        assert c-a == pytest.approx(d-b)
        for _,(x,y,r,v,_) in tracks:
            assert a<=x+1e-9 and b<=y+1e-9 and c>=r-1e-9 and d>=v-1e-9


@pytest.mark.parametrize("step", [0,28,60,102])
def test_projected_motion_and_invalid_depth(step):
    _,tracks,depth = scene(DEFAULTS,CAM,step)
    depth = json.loads(json.dumps(depth))
    shot = Framer().update(1, tracks, depth, DEFAULTS)
    assert shot.ids == (1,2)
    if step in (60,102):
        assert shot.advice is None
    else:
        pan,tilt,hfov = shot.advice
        assert abs(pan)<.1 and -12<tilt<-9 and 62<hfov<120
    assert rear_advice(depth,[[0,.3,.25,.7]],DEFAULTS) is None
    assert rear_advice(None,[A],DEFAULTS) is None


def test_compare_preserves_config():
    cfg = dict(DEFAULTS)
    total, fixed, follow = compare(cfg,None,None)
    assert 0<=fixed<follow<=total==31
    assert compare(dict(cfg,z=-8,tilt=-8),None,None)[1]>fixed
    assert cfg == DEFAULTS


def test_depth_command_is_not_an_aim():
    assert command_for_line("guide on") == "guide on"
    assert command_for_line("guide off") == "guide off"
    assert command_for_line("guide on 5") == "help"


def test_live_integration(tk_cleanup, monkeypatch, tmp_path):
    tk = pytest.importorskip("tkinter")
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
    app.canon_config = DEFAULTS.copy()
    app.replay = True
    calls = []
    app.signal = calls.append
    m = app.monitor = Monitor(app)
    g = m.guide
    try:
        root.update()
        g.open()
        im, tracks, sample = scene(DEFAULTS,CAM,28)
        data = io.BytesIO()
        im.save(data,"JPEG")
        jpg = base64.b64encode(data.getvalue()).decode("ascii")
        view = dict(serial="mock",timestamp=100.,fps=15,valid=95,drops=0,image=jpg)
        stamp = time.monotonic()
        packet = dict(seq=1,clock=stamp,views=[view],fps=15,filled=24,capacity=45,
                      canon=dict(image=jpg,state="live",control="idle",target=None),
                      guide_depth=sample)
        m.show(packet)
        # Wrong (newer) depth plane must not replace the detected frame's sample.
        fake.results.put((1,stamp,dict(players=[b for _,b in tracks],balls=[])))
        m.show(dict(packet,seq=2,clock=stamp+.05,guide_depth=None))
        root.update()
        assert g.engine.shot.advice is not None
        assert g.canvas.find_withtag("guide")
        x,y,w,h = g.bounds
        box = tracks[0][1]
        g.canvas.event_generate("<Shift-Button-1>",x=int(x+w*(box[0]+box[2])/2),
                                y=int(y+h*(box[1]+box[3])/2))
        assert g.engine.selected is not None
        assert m.tracking.selected is None
        fake.results.put((2,stamp+.05,dict(players=[b for _,b in tracks],balls=[])))
        m.show(dict(packet,seq=3,clock=stamp+.1))
        assert g.engine.shot.advice is None
        m.show(dict(packet,seq=4,clock=stamp+1))
        assert not g.canvas.find_withtag("guide")
        assert g.engine.shot.rect == FULL
        m.hide()
        assert [c for c in calls if c != "ptz hold\n"] == ["guide on\n","guide off\n"]
    finally:
        m.director.close()
        root.destroy()


def test_rehearsal_controls(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.rig_plan_ui import Planner
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    try:
        p = Planner(root,{k:tk.StringVar(root,str(v)) for k,v in DEFAULTS.items()})
        demo = p.rehearse()
        demo.toggle()
        assert demo.timer is None
        demo.seek(60)
        assert demo.engine.shot.advice is None
        demo.mode.set(1)
        demo.restart()
        demo.seek(85)
        assert demo.engine.shot.state == "lost"
        demo.close()
        assert root.grab_current() == p.win
        p.close()
    finally:
        root.destroy()


@pytest.mark.parametrize("enabled",[False,True])
def test_depth_preview_opt_in(enabled, capsys, monkeypatch):
    from bt.live import LiveFeed
    monkeypatch.delenv("BT_UE_PREVIEW", raising=False)
    hybrid = SimpleNamespace(cfg=dict(delay=0,tolerance=30),metadata=lambda t:{})
    feed = LiveFeed(hybrid)
    feed.guide_enabled = enabled
    tick = SimpleNamespace(rgb=[np.zeros((360,640,3),np.uint8)],
                           depth_mm=[np.full((360,640),3000,np.uint16)],
                           ts_ms=[100.],sync_time=time.monotonic())
    class Ring:
        capacity = 10
        pushed = 7
        def __len__(self):
            return 1
    try:
        feed.submit(tick, [SimpleNamespace(cam=CAM,dropped=lambda:0)], Ring())
    finally:
        feed.close()
    line = capsys.readouterr().out
    assert line.startswith("@live ")
    packet = json.loads(line[6:])
    assert packet["seq"] == 7
    assert ("guide_depth" in packet) == enabled
    if enabled:
        assert rear_advice(packet["guide_depth"],[[.42,.2,.58,.8]],DEFAULTS)[:2] == (0.,0.)
