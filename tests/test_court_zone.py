import io
import json
from unittest.mock import Mock

import pytest

from bt import rehearsal
from bt.__main__ import main
from bt.association import assign
from bt.court_zone import polygon,inside,ZonePicker
from bt.director import Analyst
from tools.qa_player_ids import compare

POINTS = [.2,.3,.8,.3,1,.9,0,.9]


@pytest.mark.parametrize("bad",[[0,0]*4,[0,0,1,1,0,1,1,0],[0,0,.5,.3,1,0,0,1],
                                 [float("nan")]+POINTS[1:],POINTS[:-1]])
def test_invalid(bad):
    with pytest.raises(ValueError):
        polygon(bad)


def test_edges_and_picker():
    zone = polygon(POINTS)
    assert inside(zone,[.1,.1,.3,.3,.8])
    assert not inside(zone,[.1,.1,.3,.28,.8])
    assert polygon([0,.9,1,.9,.8,.3,.2,.3])==zone
    picker = ZonePicker(Mock(),Mock())
    picker.start()
    for x,y in zone:
        picker.add(x*500,y*200,500,200)
    assert not picker.active and picker.coords==POINTS
    picker.clear()
    assert not picker.coords


def test_zone_preserves_pose_association(tmp_path,monkeypatch):
    video = tmp_path/"v.mp4"
    video.touch()
    dest = tmp_path/"out"
    def detect(*_):
        yield dict(players=[[.1,.1,.2,.2,.99],[.5,.3,.6,.7,.8]],balls=[],
                   court=dict(poses=[{},{"nose":[.53,.35,3]}],ball=None,hoop=None,predicted=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--video",str(video),"--out",str(dest),"--zone",*map(str,POINTS)]
    assert main(args)==2 and not dest.exists()
    assert main(args+["--pose","--court"])==0
    entry = json.loads((dest/"tracks.jsonl").read_text())
    assert entry["outside_zone"]==1 and len(entry["players"])==1
    assert entry["players"][0]["keypoints"]["nose"]==[.53,.35,3]


def test_global_matching():
    assert assign([[.2,.3],[.3,None]])=={0:1,1:0}
    assert assign([[None],[.2],[.01]])=={2:0}
    assert assign([[],[]])=={}
    def box(x,p):
        return [x-.04,.2,x+.04,.6,p]
    a = Analyst(motion=True)
    a.update(1,0,[box(.3,.9),box(.5,.8)],[])
    tracks,_,_ = a.update(2,.1,[box(.39,.95),box(.29,.81)],[])
    assert [i for i,b in tracks]==[2,1]


def test_switch_after_occlusion():
    def stream(keys):
        return io.StringIO("".join(json.dumps(dict(sample=i+1,players=[
            dict(id=k,box=[.1,.1,.3,.5]) for k in ids]))+"\n" for i,ids in enumerate(keys)))
    assert compare(stream([[1],[],[2],[3]]),stream([["A"],["A"],["A"],[]]))==dict(
        samples=4,tp=2,fp=1,fn=1,id_switches=1)
    with pytest.raises(ValueError):
        compare(stream([[1]]),stream([[1],[2]]))
    with pytest.raises(ValueError):
        compare(stream([[1]]),stream([[1,1]]))
