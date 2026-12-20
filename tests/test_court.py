import numpy as np
import pytest

from bt.court import Confirmation, merge, regions, restore
from bt.director_ui import Director


def test_crops_and_merge():
    boxes = list(regions(640,360))
    assert len(boxes)==4
    assert len(list(regions(320,600)))==1
    projected = restore([16,30,80,240,.7],boxes[-1],(640,360))
    assert projected[0]==pytest.approx((boxes[-1][0]+16)/640)
    assert projected[3]==pytest.approx(2/3)
    best = projected[:4]+[.9]
    assert merge([projected,best,[0,0,1,1,float('nan')],[0,0,.2,.3,0]])==[best]


def row(y,x=.5,score=.99):
    return dict(orange=[[x,y,x+.018,y+.032,score]],balls=[],players=[[.42,.36,.58,.65,.9]])


def test_track_confirmation_and_expiry():
    tracker = Confirmation()
    for i in range(12):
        assert not tracker.filter(i/15,row(.4,x=.43+i*.01))["balls"]
    assert tracker.filter(.8,row(.35,x=.55))["balls"]
    assert not tracker.filter(1.2,row(.3))["balls"]
    assert not tracker.filter(1.3,row(.35,score=.9))["balls"]
    assert not tracker.filter(1.4,row(.40))["balls"]
    assert not tracker.filter(1.32,row(.46))["balls"]
    assert len(tracker.people)<=5


def test_no_player_and_classic_ball():
    tracker = Confirmation()
    for i in range(5):
        packet = row(.35+i*.04)
        packet["players"] = []
        packet["balls"] = [[.1,.1,.15,.15,.75]]
        assert tracker.filter(i/10,packet)["balls"]==[[.1,.1,.15,.15,.75]]


def test_rim_can_seed_when_occluded():
    tracker = Confirmation()
    for i in range(2):
        packet = row(.35+i*.04)
        packet["players"] = []
        assert bool(tracker.filter(i/10,packet,(.5,.38,.06))["balls"])==bool(i)


def test_weights_are_numeric():
    from pathlib import Path
    with np.load(Path(__file__).resolve().parents[1]/"tools"/"basketball.npz",allow_pickle=False) as w:
        assert len(w.files)==8
        assert all(np.isfinite(w[name]).all() for name in w.files)


def test_experimental_jump_not_autosaved():
    from unittest.mock import Mock
    d = Mock()
    d.list.curselection.return_value = (0,)
    d.worker.court = True
    d.mode.current.return_value = 2
    d.app.replay = True
    event = dict(kind="jump",seq=100,importance=44,framing=77)
    Director.suggest(d,event)
    d.mark.assert_not_called()
    event["kind"] = "dunk"
    Director.suggest(d,event)
    d.mark.assert_called_once_with(event)
