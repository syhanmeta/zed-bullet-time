import json

from PIL import Image,ImageDraw
import pytest

from bt.__main__ import main
from bt import rehearsal
from bt.court_line import BoundaryTracker,far_line,line_zone
from bt.court_zone import inside,polygon
from bt.court_suggest import load_zone


def test_follow_and_reacquire():
    tracker = BoundaryTracker()
    assert tracker.update((.4,.4))==("acquiring",None)
    state,zone = tracker.update((.38,.43))
    assert state=="active" and zone[1]==.29 and zone[3]==.31
    assert tracker.update((.38,.45))[1][3]>.31
    assert tracker.update((.2,.2))==("jump",None)
    assert tracker.update((.2,.2))[0]=="active"
    assert tracker.update(None)==("missing",None)
    assert tracker.update((.35,.35))==("acquiring",None)


def test_sloping_pan():
    tracker = BoundaryTracker()
    for i in range(45):
        a,b = 45+i,85-i
        image = Image.new("RGB",(320,180),"black")
        ImageDraw.Draw(image).polygon([(0,a),(319,b),(319,179),(0,179)],fill="#e2b975")
        state,zone = tracker.update(far_line(image))
        if i:
            assert state=="active"
            assert zone[1]==pytest.approx(a/180-.09,abs=.035)
            assert zone[3]==pytest.approx(b/180-.09,abs=.035)


def test_tilt_protects_far_player_during_loss():
    tracker = BoundaryTracker()
    missed = [0,0]
    for i in range(120):
        y = 98-min(i,120-i)
        image = Image.new("RGB",(320,180),"#192038")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0,y,319,179),fill="#daa55d")
        draw.rectangle((140,y-30,164,y+6),fill="blue")
        if 50<=i<56:
            image = Image.new("RGB",image.size,"black")
        line = far_line(image)
        _,zone = tracker.update(line)
        if not i:
            fixed = line_zone(line)
        if 50<=i<56:
            assert zone is None
            continue
        for k,coords in enumerate((fixed,zone)):
            player = [140/320,(y-30)/180,164/320,(y+6)/180]
            if coords and not inside(polygon(coords),player):
                missed[k] += 1
    assert missed[0]>50 and missed[1]==0
    assert tracker.counts["missing"]==6 and tracker.counts["active"]==112


def test_cli(tmp_path,monkeypatch):
    src = tmp_path/"v.mp4"
    src.touch()
    out = tmp_path/"out"
    def detect(*args):
        assert args[-2:]==(False,True)
        image = Image.new("RGB",(320,180),"black")
        ImageDraw.Draw(image).rectangle((0,90,320,180),fill="#e2b975")
        for frame in (image,image,Image.new("RGB",image.size)):
            yield dict(image=frame,players=[[.1,.1,.2,.3,.99],[.5,.3,.6,.7,.98]],balls=[],
                       court=dict(predicted=None,ball=None,hoop=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--video",str(src),"--out",str(out),"--dynamic-court"]
    assert main(args)==2
    assert main(args+["--court","--zone",*"0 0 1 0 1 1 0 1".split()])==2
    assert not out.exists()
    assert main(args+["--court"])==0
    rows = [json.loads(line) for line in (out/"tracks.jsonl").read_text().splitlines()]
    assert [len(row["players"]) for row in rows]==[2,1,2]
    assert rows[2]["boundary"]["zone"] is None
    report = json.loads((out/"report.json").read_text())
    assert report["dynamic_court"]==dict(active=1,acquiring=1,jump=0,missing=1)
    assert report["zone"] is None
    with pytest.raises(ValueError):
        load_zone(out/"tracks.jsonl",src)
