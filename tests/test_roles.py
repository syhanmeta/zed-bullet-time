import json

import pytest

from bt import rehearsal
from bt.__main__ import main
from tools.mot_labels import convert


@pytest.mark.parametrize("scores",[[.9,.2],[.98,None],[.9],[True,.2],[float("nan"),.2],None])
def test_roles(tmp_path,monkeypatch,scores):
    video = tmp_path/"v.mp4"
    video.touch()
    dest = tmp_path/"out"
    def detect(*args):
        assert args[-2:]==(True,True)
        yield dict(players=[[.1,.1,.2,.4,.99],[.5,.3,.6,.7,.8]],balls=[],
                   court=dict(poses=[{},{"nose":[.53,.35,3]}],referee_scores=scores,
                              ball=None,hoop=None,predicted=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--video",str(video),"--out",str(dest),"--roles"]
    assert main(args)==2 and not dest.exists()
    result = main(args+["--pose","--court"])
    if not scores or len(scores)!=2 or type(scores[0])!=float or not scores[0]<=1:
        assert result==2 and not dest.exists()
        return
    assert result==0
    row = json.loads((dest/"tracks.jsonl").read_text())
    assert len(row["players"])==1 and row["referees"][0]["score"]==scores[0]
    assert row["players"][0]["keypoints"]["nose"]==[.53,.35,3]
    assert row["players"][0]["referee_score"]==scores[1]
    assert json.loads((dest/"report.json").read_text())["referee_detections"]==1


def test_mot(tmp_path):
    info,gt,out = [tmp_path/k for k in ["info","gt","out"]]
    info.write_text("[Sequence]\nimWidth=100\nimHeight=50\nseqLength=2")
    gt.write_text("1,0,10,20,30,40,1,1,1\n2,0,10,10,20,30,0,1,1")
    convert(info,gt,out)
    a,b = map(json.loads,out.read_text().splitlines())
    assert a["players"]==[dict(id=0,box=[.1,.4,.4,1])]
    assert b==dict(sample=2,players=[])
    gt.write_text("1,0,10,20,30,40,1\n"*2)
    with pytest.raises(ValueError):
        convert(info,gt,tmp_path/"invalid")
