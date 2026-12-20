import io
import json

import pytest

from bt.court_suggest import suggest,load_zone
from bt.court_zone import polygon
from tools.qa_recovery import measure


def samples():
    pose = {s+"_"+k:[.2,.3,4] for s in ("left","right") for k in ("ankle","knee")}
    people = [dict(box=[x,.3,x+.1,.5,.98],keypoints=pose) for x in (.1,.3,.5)]
    people.append(dict(box=[.1,.01,.2,.15,.99],keypoints=pose,recovered=True))
    return "".join(json.dumps(dict(sample=i,players=people))+"\n" for i in range(1,13))


def test_suggestion(tmp_path):
    assert suggest(io.StringIO(samples()))==[0,.43,1,.43,1,1,0,1]
    with pytest.raises(ValueError):
        suggest(io.StringIO(samples()).readlines()[:10])
    path = tmp_path/"tracks.jsonl"
    path.write_text(samples())
    report = tmp_path/"report.json"
    report.write_text('{"source_name":"other.mp4"}')
    with pytest.raises(ValueError):
        load_zone(path,tmp_path/"game.mp4")
    report.write_text('{"zone":[[0,0]]}')
    with pytest.raises(ValueError):
        load_zone(path,tmp_path/"game.mp4")


def test_recovery_summary():
    def stream(players):
        return io.StringIO(json.dumps(dict(sample=1,players=players)))
    a = dict(id=1,box=[.1,.3,.2,.5],recovered=True)
    b = dict(id=2,box=[.1,.05,.2,.15])
    zone = polygon([0,.25,1,.25,1,1,0,1])
    stats = measure(stream([a,b]),stream([a]),zone)
    assert stats["full","base","clear","medium","fn"]==1
    assert stats["full","recovered","clear","small","fp"]==1
    assert stats["suggested","recovered","clear","small","fp"]==0
    assert stats["suggested","recovered","clear","medium","matched_recovery"]==1
    with pytest.raises(ValueError):
        measure(stream([a]),[],zone)
