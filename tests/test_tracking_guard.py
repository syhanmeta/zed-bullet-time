from types import SimpleNamespace
import queue
import time
import pytest

from bt import capture_zed
from bt.capture_zed import CommandInbox


def drain(inbox):
    result = []
    while True:
        try:
            result.append(inbox.get_nowait())
        except queue.Empty:
            return result


def test_stop_priority_preserves_replay_requests():
    box = CommandInbox()
    for cmd in ["save","aim 1","ptz on","mark 2","ptz ping","guide on","ptz off","ptz hold"]:
        box.put(cmd)
    assert drain(box) == ["ptz off","save","mark 2","guide on","ptz hold"]


def test_burst_latest_sample_no_reorder_across_arm_or_loss():
    box = CommandInbox()
    for i in range(3000):
        box.put("aim "+str(i))
        box.put("ptz ping")
    for cmd in ["ptz hybrid","ptz lost","aim 3001","ptz lost","ptz lost"]:
        box.put(cmd)
    assert drain(box) == ["aim 2999","ptz ping","ptz hybrid","ptz lost","aim 3001","ptz lost"]


@pytest.mark.parametrize("closing",["quit","eof"])
def test_camera_session_end(closing):
    box = CommandInbox()
    for cmd in ["ptz manual 20 5","save",closing]:
        box.put(cmd)
    assert drain(box)==["ptz off","save",closing]


def test_command_age_and_priority(monkeypatch):
    box = CommandInbox()
    clock = [4.]
    monkeypatch.setattr(capture_zed,"time",SimpleNamespace(monotonic=lambda:clock[0]))
    for cmd in ["ptz manual 20 5","save","ptz canon"]:
        box.put(cmd)
    clock[0] += 1
    assert drain(box)==["ptz off","save"]
    box.put("ptz native-off")
    box.put("ptz off")
    clock[0] += 1
    assert drain(box)==["ptz native-off"]


def test_expired_pending_motor_request(monkeypatch):
    from bt.canon_tracking import Driver
    from threading import Lock
    from unittest.mock import Mock
    stop = Mock()
    stop.wait.side_effect = [False,True]
    h = SimpleNamespace(stop=stop,command_lock=Lock(),pending="ptz manual 15 10",
                        pending_at=time.monotonic()-1)
    driver = Driver(h)
    calls = []
    monkeypatch.setattr(driver,"tick",lambda now,cmd:calls.append(cmd))
    driver.run()
    assert calls==["ptz off","ptz off"]


def test_reselection_and_overlap_never_recall_preset(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.canon_ui import Tracking
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    try:
        calls = []
        cfg = dict(host="mock",preset_on=1,preset_off=2)
        app = SimpleNamespace(canon_config=cfg,signal=calls.append)
        now = time.monotonic()
        a,b = [.1,.1,.4,.9,.96],[.6,.1,.9,.9,.95]
        info = dict(control="idle",image="jpeg",target=[1,2],target_seq=11,target_box=a[:4])
        packet = dict(clock=now,canon=info)
        d = SimpleNamespace(packet=packet,detected_seq=11,updated=now,tracks=[(1,a),(2,b)],
                            bounds=(0,0,100,100))
        ui = Tracking(SimpleNamespace(app=app,window=root,director=d),root)
        canvas = tk.Canvas(root)
        ui.choice.set("하이브리드")
        ui.select(SimpleNamespace(x=20,y=50))
        ui.update(packet,canvas)
        assert ui.acknowledged(info)
        ui.select(SimpleNamespace(x=70,y=50))
        ui.update(packet,canvas)
        ui.switch()
        assert not ui.enabled and "ptz hybrid\n" not in calls
        info["target_box"] = b[:4]
        ui.switch()
        assert calls[-1]=="ptz hybrid\n"
        d.tracks = [(1,b),(2,b)]
        ui.update(packet,canvas)
        assert calls[-2:]==["ptz off\n","ptz hold\n"]
        assert not ui.enabled and ui.selected is None and not ui.requests
        assert "ptz lost\n" not in calls
        ui.select(SimpleNamespace(x=70,y=50))
        assert ui.selected is None
    finally:
        root.destroy()
