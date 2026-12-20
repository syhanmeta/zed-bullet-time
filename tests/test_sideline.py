import json

from bt import rehearsal
from bt.__main__ import main
from bt.sideline import Sideline


def scene():
    boxes = [[x,.2,x+.08,.5,.99] for x in (.1,.3,.5,.7)]
    pose = dict.fromkeys(("left_ankle","left_knee","right_knee"),[.2,.4,4])
    return boxes,{id(b):pose for b in boxes}


def test_brief_occlusion():
    f = Sideline()
    boxes,poses = scene()
    assert f.split(0,boxes,poses)==(boxes,[])
    last = boxes[-1]
    poses[id(last)] = {}
    last[3] = .39
    assert f.split(.2,boxes,poses)==(boxes,[])
    assert f.split(.26,boxes,poses)[0]==boxes[:-1]
    assert f.split(.3,boxes[1:],poses)==(boxes[1:],[])


def test_edge_and_full_size():
    boxes,poses = scene()
    last = boxes[-1]
    poses[id(last)] = {}
    f = Sideline()
    assert f.split(0,boxes,poses)==(boxes,[])
    last[1:4] = [.7,.78,1]
    assert f.split(.1,boxes,poses)[0]==boxes[:-1]


def test_sideline_cli(tmp_path,monkeypatch):
    video = tmp_path/"mock.mp4"
    video.touch()
    out = tmp_path/"result"
    def detect(*args):
        boxes,poses = scene()
        boxes.insert(0,[.01,.1,.08,.21,.97])
        yield dict(players=boxes,balls=[],court=dict(poses=[{}]+list(poses.values()),
                   predicted=None,ball=None,hoop=None,referee_scores=[0,.95,0,.1,.2]))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--video",str(video),"--out",str(out),"--court","--sideline"]
    assert main(args)==2 and not out.exists()
    assert main(args+["--pose","--roles"])==0
    row = json.loads((out/"tracks.jsonl").read_text())
    assert len(row["players"])==3
    assert row["sideline"][0]["leg_points"]==0
    assert row["players"][-1]["referee_score"]==.2
    report = json.loads((out/"report.json").read_text())
    assert report["sideline_detections"]==report["referee_detections"]==1
