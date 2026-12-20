import json

import pytest

from bt import rehearsal
from bt.__main__ import main
from bt.player_recovery import PlayerRecovery


def player(x=.3,score=.6):
    return dict(box=[x,.2,x+.1,.6,score])


def test_only_measured_endpoints_and_unambiguous_candidates():
    def gap(candidates,end=.32,ident=1):
        recovery = PlayerRecovery()
        recovery.finish(dict(time=0,players=[dict(player(.25),id=1)],_weak=[]),[])
        row = dict(time=.16,players=[],_weak=candidates)
        recovery.finish(row,[dict(time=end,players=[dict(player(.35),id=ident)])])
        assert "_weak" not in row
        assert recovery.last[1][0]==0
        return row["players"]
    assert gap([player()])==[dict(player(),id=1,recovered=True)]
    assert not gap([player()],end=.321)
    assert not gap([dict(box=[.3,.3,.4,.47,.65])])
    assert not gap([player()],ident=2)
    assert not gap([player(.7)])
    assert not gap([player(),player(.301)])
    assert not gap([])


def test_no_duplicate_or_shared_candidate():
    recovery = PlayerRecovery()
    anchors = [dict(player(x),id=i) for i,x in enumerate((.3,.301))]
    recovery.finish(dict(time=0,players=anchors,_weak=[]),[])
    row = dict(time=.1,players=[],_weak=[player()])
    recovery.finish(row,[dict(time=.2,players=anchors)])
    assert not row["players"]
    row = dict(time=.2,players=[anchors[0]],_weak=[player()])
    recovery.finish(row,[dict(time=.3,players=anchors)])
    assert row["players"]==[anchors[0]]


@pytest.mark.parametrize("score,role,count",[(.4,0,1),(.399,0,0),(0,None,0),(.79,.95,0)])
def test_recovery_cli(tmp_path,monkeypatch,score,role,count):
    src,out = tmp_path/"game.mp4",tmp_path/"out"
    src.touch()
    def detect(*args):
        assert args[-3:]==(True,False,True)
        for s in [.95,score,.8,score]:
            yield dict(players=[player(score=s)["box"]],balls=[],
                       court=dict(poses=[{}],referee_scores=[role if s<.8 else 0],
                                  ball=None,hoop=None,predicted=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--video",str(src),"--out",str(out),"--recover-players"]
    assert main(args)==2 and not out.exists()
    args += ["--court","--pose","--roles","--hz","10"]
    assert main(args)==0
    report = json.loads((out/"report.json").read_text())
    assert report["recovered_players"]==count
    assert report["samples_with_players"]==2+count
    data = (out/"tracks.jsonl").read_bytes()
    rows = [json.loads(line) for line in data.splitlines()]
    assert len(rows[1]["players"])==count and not rows[-1]["players"]
    if count:
        p = rows[1]["players"][0]
        assert p["id"]==1 and p["recovered"] and p["referee_score"]==0
    assert main(args)==2 and (out/"tracks.jsonl").read_bytes()==data


def test_bounded_history():
    recovery = PlayerRecovery()
    for n in range(1800):
        recovery.finish(dict(time=n/30,players=[dict(player(),id=n)],_weak=[]),[])
        assert len(recovery.last)<=13


def test_excluded_alternatives_still_block_ambiguous_recovery():
    recovery = PlayerRecovery()
    first = dict(player(),id=1)
    second = dict(player(.301),id=2)
    recovery.finish(dict(time=0,players=[first,second],_weak=[]),[])
    row = dict(time=.1,players=[],_weak=[player()])
    recovery.finish(row,[dict(time=.2,players=[first]),dict(time=.36,players=[second])])
    assert not row["players"]

    recovery = PlayerRecovery()
    small = dict(box=[.3,.2,.4,.375,.6])
    large = dict(box=[.3,.2,.4,.385,.6])
    anchor = dict(large,id=1)
    recovery.finish(dict(time=0,players=[anchor],_weak=[]),[])
    row = dict(time=.1,players=[],_weak=[small,large])
    recovery.finish(row,[dict(time=.2,players=[anchor])])
    assert not row["players"]


def test_bad_score_never_publishes(tmp_path,monkeypatch):
    src,out = tmp_path/"game.mp4",tmp_path/"out"
    src.touch()
    def detect(*args):
        for score in [.9,float("nan")]:
            yield dict(players=[player(score=score)["box"]],balls=[],
                       court=dict(poses=[{}],ball=None,hoop=None,predicted=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    assert main(["rehearse","--video",str(src),"--out",str(out),"--court","--pose",
                 "--recover-players"])==2
    assert list(tmp_path.iterdir())==[src]


def test_worker_score_boundary(monkeypatch):
    import runpy
    import sys
    from types import SimpleNamespace
    from pathlib import Path
    import numpy as np
    for name in ("torch","torchvision"):
        monkeypatch.setitem(sys.modules,name,SimpleNamespace())
    monkeypatch.setitem(sys.modules,"court_net",SimpleNamespace(locate=lambda *a:[]))
    monkeypatch.setattr(sys,"path",sys.path.copy())
    infer = runpy.run_path(str(Path(__file__).parents[1]/"tools"/"director_vision.py"))["infer_pose"]
    class Model:
        def parameters(self):
            yield SimpleNamespace(device="cpu")
        def __call__(self,images):
            return [dict(boxes=np.array([[1,1,50,70]]*4),scores=np.array([.399,.4,.799,.8]),
                         keypoints=np.array([[[15,15,1]]]*4),keypoints_scores=np.array([[4]]*4))]
    args = (Model(),lambda image:SimpleNamespace(to=lambda device:None),
            SimpleNamespace(size=(100,100)),None,["nose"])
    assert len(infer(*args)["players"])==1
    result = infer(*args,minimum=.40)
    assert len(result["poses"])==len(result["players"])==3
