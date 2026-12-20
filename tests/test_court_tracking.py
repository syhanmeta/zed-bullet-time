import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from PIL import Image
from bt import rehearsal
from bt.court import Confirmation, BallTrack
from bt.court_labels import save_example, get_frame
from bt.director import Analyst


def packet(x=.4,p=.99):
    return dict(players=[], balls=[], centres=[[x,.3,p],[.7,.2,.85]])


def test_crossing_after_gap():
    analyst = Analyst(motion=True)
    def ids(i,*xs):
        boxes = [[x-.04,.2,x+.04,.7,.95] for x in xs]
        return [k for k,_ in analyst.update(i,i/10,boxes,[])[0]]
    assert ids(0,.38,.62)==[1,2]
    assert ids(1,.43,.57)==[1,2]
    assert ids(2)==[]
    assert ids(3,.47,.53)==[2,1]
    assert ids(9,.53)==[3]


@pytest.mark.parametrize("hz",[2,10,15,30])
def test_minimum_id_lifetime(hz):
    for camera in range(4):
        analyst = Analyst(motion=True,sample_period=1/hz)
        box = [.1,.1,.25,.6,.9]
        for i in range(60*hz):
            tracks,_,event = analyst.update(i,i/hz,[box],[])
            assert tracks==[(1,box)] and event is None
        assert len(analyst.tracks[1])<=40
        assert analyst.update(60*hz+hz,61,[box],[])[0]==[(2,box)]


@pytest.mark.parametrize("bad",[None,[],[{},{}],[{"nose":[.1,.2,0]}],
                                [{"nose":[.1,.2,float("nan")]}],[{"nose":[.1,.2]}]])
def test_partial_pose_failure(tmp_path,monkeypatch,bad):
    from bt.__main__ import main
    def fake(*args):
        for i in range(4):
            row = packet()
            row["players"] = [[.1,.1,.2,.6,.83]]
            if i<3 or bad is not None:
                row["poses"] = [{}] if i<3 else bad
            yield Confirmation().filter(i/10,row)
    monkeypatch.setattr(rehearsal,"detect",fake)
    video = tmp_path/"game.mp4"
    video.touch()
    out = tmp_path/"new"
    existing = tmp_path/"previous"
    existing.mkdir()
    (existing/"report.json").write_text("{}")
    assert main(["rehearse","--pose","--court","--video",str(video),"--out",str(out)])==2
    assert set(tmp_path.iterdir())=={video,existing}
    assert (existing/"report.json").read_text()=="{}"


def test_missing_weights(tmp_path,monkeypatch):
    monkeypatch.setenv("BT_COURT_WEIGHTS",str(tmp_path/"missing.npz"))
    with pytest.raises(ValueError,match="BT_COURT_WEIGHTS"):
        next(rehearsal.detect(tmp_path/"game.mp4",10,court=True,pose=True))


def test_pose_rehearsal(tmp_path,monkeypatch):
    from bt.__main__ import main
    def fake(*args):
        assert args[-1]
        row = packet()
        row["players"] = [[.1,.1,.2,.6,.83],[.6,.1,.7,.6,.93]]
        row["poses"] = [{"nose":[.15,.12,4]}, {"nose":[.65,.12,5]}]
        yield Confirmation().filter(0,row)
    monkeypatch.setattr(rehearsal,"detect",fake)
    video = tmp_path/"game.mp4"
    video.touch()
    out = tmp_path/"qa"
    args = ["rehearse","--pose","--video",str(video),"--out",str(out)]
    assert main(args)!=0 and not out.exists()
    assert main(args+["--court"])==0
    path = out/"tracks.jsonl"
    original = path.read_bytes()
    players = json.loads(original)["players"]
    assert [p["keypoints"]["nose"][0] for p in players]==[.65,.15]
    assert main(args+["--court"])!=0 and path.read_bytes()==original


def test_close_game():
    for clock,away,expected in [("01:00","03",95),("01:01","03",90),
                                ("00:00","04",90),("00:00",None,90)]:
        event = dict(time=0,importance=90,scoreboard=dict(home="00",away=away,clock=clock))
        rehearsal.enrich(event,[])
        assert event["importance"]==expected


def test_optional_motion():
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    from tools.court_motion import backboard, JointFlow
    gray = np.zeros((360,640),np.uint8)
    cv2.rectangle(gray,(270,120),(370,180),255,2)
    assert backboard(gray,[.5,.5,.9])
    assert not backboard(gray,[.5,.5,0])
    flow = JointFlow({"wrist":[270/640,120/360]})
    flow.update(gray)
    assert flow.update(np.roll(gray,4,axis=1))["wrist"][0]==pytest.approx(274/640,abs=.002)


@pytest.mark.parametrize("end,x,expected",[(.3,.5,True),(.31,.5,False),(.3,.9,False)])
def test_offline_gap(end,x,expected):
    from bt.court import restore_gaps
    rows = [dict(time=.1,ball=[.4,.2,.95]),dict(time=.2,ball=None),
            dict(time=end,ball=[x,.4,.95])]
    restore_gaps(rows)
    assert rows[1]["ball"] is None
    assert ("restored" in rows[1]) == expected
    if expected:
        assert rows[1]["restored"] == pytest.approx([.45,.3])


def test_delayed_display():
    from bt.court import visible_prediction
    track = Confirmation()
    track.filter(0,packet())
    track.filter(.1,packet(.42))
    obs = track.filter(.2,packet(p=0))["court"]
    assert visible_prediction(obs,.29)
    assert visible_prediction(obs,.301) is None


def test_display_extrapolation_excluded_from_analyst():
    track = Confirmation()
    analyst = Analyst(rim=(.5,.32,.11))
    for i,score in enumerate((.99,.9,.1,.1,.1)):
        row = track.filter(i/10,packet(.4+.02*i,score))
        info = row.pop("court")
        assert info["hoop"]==[.7,.2,.85]
        if i in (2,3):
            assert info["predicted"]==pytest.approx([.4+.02*i,.3])
        else:
            assert info["predicted"] is None
        _,ball,event = analyst.update(i+1,i/10,**row)
        assert event is None
        assert bool(ball)==(i<2)
    assert len(analyst.balls)==2


@pytest.mark.parametrize("after",[-1,.1,.301,2.1])
def test_reset_and_missing_timestamps(after):
    track = BallTrack()
    track.update(0,[.3,.3])
    track.update(.1,[.4,.3])
    assert track.update(after,None) is None


def test_discontinuous_observation_and_edges():
    track = BallTrack()
    for t,x in [(0,.1),(.1,.9),(.2,.98)]:
        track.update(t,[x,.4])
        assert track.update(t+.03,None) is None
    assert Confirmation().filter(1,packet(float("nan")))["balls"]==[]


def test_label_validation_and_reuse(tmp_path):
    im = Image.new("RGB",(20,30))
    dest = tmp_path/"label"
    for points in ({"ball":[1,.3]},{"ball":[float("nan"),0],"hoop":None}):
        with pytest.raises(ValueError):
            save_example(dest,"game.mp4",50,im,points)
    assert not dest.exists()
    save_example(dest,"game.mp4",50,im,{"ball":[.25,.6],"hoop":None})
    old = next(dest.glob("*.jpg")).read_bytes()
    with pytest.raises(ValueError):
        save_example(dest,"game.mp4",50,Image.new("RGB",(1,1)),{"ball":None,"hoop":None})
    assert next(dest.glob("*.jpg")).read_bytes()==old
    assert json.loads(next(dest.glob("*.json")).read_text())["ball"]==[.25,.6]


def test_rehearsal_telemetry(tmp_path,monkeypatch):
    from bt.__main__ import main
    def fake(*_):
        c = Confirmation()
        for i in range(4):
            yield c.filter(i/10,packet(.3+i*.01,.8 if i<2 else .1))
    monkeypatch.setattr(rehearsal,"detect",fake)
    video = tmp_path/"game.mp4"
    video.touch()
    out = tmp_path/"qa"
    assert main(["rehearse","--court","--video",str(video),"--out",str(out)])==0
    report = json.loads((out/"report.json").read_text())
    assert report["samples_with_ball"]==2 and report["samples_predicted"]==2
    assert report["samples_with_hoop"]==4 and report["events"]==[]
    rows = [json.loads(s) for s in (out/"tracks.jsonl").read_text().splitlines()]
    assert rows[2]["predicted"] and not rows[2]["ball"]


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="ffmpeg required")
def test_label_desk(tmp_path):
    import tkinter as tk
    from bt.court_labels import LabelDesk
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("No display")
    root.withdraw()
    try:
        video = tmp_path/"코트.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=size=320x180:duration=1",
                        str(video)],check=True)
        desk = LabelDesk(root,video,tmp_path)
        root.update()
        desk.seek(100)
        desk.mark("ball",SimpleNamespace(x=100,y=100))
        desk.mark("hoop",None)
        desk.save()
        assert desk.count==1 and len(list(desk.folder.glob("*.json")))==1
        desk.seek(2000)
        assert desk.current==100
    finally:
        root.destroy()
