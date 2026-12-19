from types import SimpleNamespace

import numpy as np
import pytest

from bt.capture_zed import command_for_line
from bt.director import Analyst, mark_index, parse_mark
from bt.highlight import main
from bt.mock_capture import generate
from bt.pose_replay import pose_mesh
from bt.render_fusion import prepare


def play(sport="basketball",rim=(.5,.32,.11),x=.5,with_ball=True):
    detector = Analyst(sport,rim)
    events = []
    for i,top in enumerate([.39,.39,.34,.28,.21,.25,.30,.36,.39,.39]):
        player = [x-.08,top,x+.08,top+.48,.9]
        y = [.58,.51,.41,.31,.23,.27,.34,.39,.50,.61][i]
        ball = [[.48,y-.02,.52,y+.02,.7]] if with_ball else []
        tagged,_,event = detector.update(100+i,10+i*.1,[player],ball)
        assert tagged[0][0]==1
        if event:
            events.append(event)
    return events


def test_peak_identifies_rim_crossing():
    [event] = play()
    assert event["kind"]=="dunk" and event["seq"]==104


@pytest.mark.parametrize("options", [dict(rim=None),dict(with_ball=False),dict(x=.13),dict(sport="dance")])
def test_jump_is_not_a_dunk(options):
    [event] = play(**options)
    assert event["kind"]=="jump"


def test_spike():
    assert play(sport="volleyball")[0]["kind"]=="spike"


def test_missing_frames_and_nonmovement():
    a = Analyst()
    for i in range(30):
        assert not a.update(i,i*.1,[[.2,.2,.5,.7,.9]],[])[-1]
    assert not a.update(50,5,[[.2,.05,.5,.55,.9]],[])[-1]
    assert not a.update(49,4.9,[],[])[-1]


def test_mark_protocol():
    line = "mark 33 video jump basketball"
    assert command_for_line(line)==line
    assert mark_index(parse_mark(line),40,8)==0
    assert mark_index(parse_mark(line),41,8) is None
    assert mark_index(parse_mark(line),32,8) is None
    assert mark_index(None,40,8)==7
    for bad in ("mark -1 web jump dance","mark 1 path jump dance","mark 1 video foo dance"):
        assert command_for_line(bad)=="help"


def test_pose_is_full_revolution(tmp_path):
    t = generate(tmp_path/"t",frames=3,width=128,height=80)
    mesh = tmp_path/"pose.glb"
    pose_mesh(t,1,mesh)
    m = prepare(t.root,mesh,tmp_path/"render",seconds=2,degrees=360)
    assert m["plan_meta"]["mode"]=="orbit"
    assert m["plan"][-1]["yaw_deg"]==360
    assert all(row["capture_frame"]==1 for row in m["plan"])
    assert np.isfinite(m["fusion"]["pose_pivot"]).all()
    t.write_bodies(1,[])
    with pytest.raises(ValueError,match="skeleton"):
        pose_mesh(t,1,tmp_path/"empty.glb")


def test_invalid_job_does_not_replace_existing_output(tmp_path):
    t = generate(tmp_path/"t",frames=3,width=128,height=80)
    args = SimpleNamespace(take=t.root,out=tmp_path/"done",mode="orbit",freeze=1)
    with pytest.raises(ValueError,match="360"):
        main(args)
    assert not args.out.exists()
    args.out.mkdir()
    video = args.out/"Highlight.mp4"
    video.write_bytes(b"prior")
    args.mode = "ue"
    with pytest.raises(ValueError,match="new output"):
        main(args)
    assert video.read_bytes()==b"prior"


def test_live_ui_assist_auto_and_manual(tmp_path,monkeypatch, tk_cleanup):
    import base64
    import io
    import queue
    import time
    from PIL import Image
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
    app.replay = True
    app.live_body = False
    commands = []
    app.signal = commands.append
    m = app.monitor = Monitor(app)
    m.window.withdraw()
    director = m.director
    image = io.BytesIO()
    Image.new("RGB",(160,90)).save(image,"JPEG")
    view = dict(serial="mock",timestamp=100.,fps=15,valid=95,drops=0,
                image=base64.b64encode(image.getvalue()).decode("ascii"))
    try:
        for mode in (0,2):
            director.mode.current(mode)
            director.rim = (.5,.32,.11)
            director.reset()
            director.output.current(1)
            clock = time.monotonic()
            for i,top in enumerate([.39,.39,.34,.28,.21,.25,.30,.36,.39,.39]):
                seq = 100+mode*20+i
                y = [.58,.51,.41,.31,.23,.27,.34,.39,.50,.61][i]
                t = clock+i*.1
                fake.results.put((seq,t,dict(players=[[.42,top,.58,top+.48,.9]],
                                           balls=[[.48,y-.02,.52,y+.02,.7]])))
                m.show(dict(views=[view],clock=t,seq=seq,filled=45,capacity=45,fps=15))
            assert director.suggestions[0]["kind"]=="dunk"
            if mode==0:
                assert not commands
                director.approve()
            director.approve()
            assert commands[-1].startswith("mark %d video dunk basketball "%(104+mode*20))
            assert parse_mark(commands[-1])["box"]==[.42,.21,.58,.69]
        assert len(commands)==2
        director.mode.current(1)
        director.reset()
        director.mark()
        assert commands[-1]=="mark 0 video manual basketball\n"
        assert "orbit" not in director.modes
        director.modes.append("orbit")
        director.output.configure(values=director.modes)
        director.output.current(len(director.modes)-1)
        director.mark()
        assert len(commands)==3
    finally:
        director.close()
        m.window.destroy()
        root.destroy()


def test_athlete_focus_fallback_and_outliers():
    from bt.director import focus
    cam = SimpleNamespace(pose=np.diag([1,-1,-1,1]),width=200,height=100,cx=99.5,cy=49.5,fx=100,fy=100)
    depth = np.full((100,200),3000,np.uint16)
    depth[::4] = 6000
    box = [.6,.1,.9,.9]
    np.testing.assert_allclose(focus(cam,depth,box),[1.5,0,-3])
    assert focus(cam,depth*0,box) is None
    assert parse_mark("mark 3 ue jump dance nan .2 .4 .8") is None


def test_measured_backdrop_preserves_fused_geometry(tmp_path):
    from bt.highlight import add_backdrop
    from bt.__main__ import main as stage
    from bt.virtual_rig import read_source
    t = generate(tmp_path/"t",frames=3,width=128,height=80,cameras=2,noise=False)
    path = tmp_path/"source.glb"
    assert stage(["fuse","--take",str(t.root),"--voxel",".06","--out",str(path)])==0
    result = add_backdrop(t,1,path)
    assert result!=path
    before,after = read_source(path),read_source(result)
    for key,values in before.items():
        np.testing.assert_array_equal(after[key][:len(values)],values)
    assert len(after["indices"])>len(before["indices"])
