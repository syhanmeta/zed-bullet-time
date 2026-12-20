import io
from types import SimpleNamespace
import time

import numpy as np
import pytest
from PIL import Image

from bt.capture_zed import command_for_line
from bt.pose_sync import estimate, displacement, spectrum, MotionMeter
from tools.qa_pose_sync import pairs, encoder, video


@pytest.fixture(scope="module")
def track():
    return pairs(30,145)


@pytest.mark.parametrize("lag",[-245,-17,0,80,240,625])
def test_time_convention(track,lag):
    data = estimate(track,encoder(60,lag),145)
    assert abs(data["freed_delay_ms"]-lag)<10
    assert abs(data["relative_ms"]-lag+145)<10
    assert data["correlation"]>.95


def test_blank_and_static(track):
    stream = io.BytesIO()
    Image.new("L",(320,180),128).save(stream,format="JPEG")
    assert spectrum(stream.getvalue()) is None
    assert displacement(None,None) is None
    with pytest.raises(ValueError):
        estimate([(s,e,0,0) for s,e,x,y in track],encoder(60,0),145)


def test_no_sign_autocorrection(track):
    with pytest.raises(ValueError,match="반대"):
        estimate(track,encoder(60,100,-1),145)


@pytest.mark.parametrize("key",["zoom","focus","camera_id","tilt","pan"])
def test_changed_encoder_rejected(track,key):
    rows = encoder(30,10)
    rows[12][1][key] += 35
    with pytest.raises(ValueError):
        estimate(track,rows,145)


def test_gaps_and_unrelated_motion(track):
    rows = encoder(30,10)
    with pytest.raises(ValueError):
        estimate(track,rows[:26]+rows[60:],145)
    with pytest.raises(ValueError):
        estimate(track[:12]+track[70:],rows,145)
    rng = np.random.default_rng(1)
    with pytest.raises(ValueError):
        estimate([(a,b,x,0) for (a,b,_,_),x in zip(track,rng.normal(0,2,len(track)))],rows,145)


def test_measurement_thread(monkeypatch):
    from bt import pose_sync
    clock = [100.]
    monkeypatch.setattr(pose_sync,"time",SimpleNamespace(monotonic=lambda:clock[0]))
    rx = SimpleNamespace(recent=lambda sec:[(100+t,d) for t,d in encoder(60,45)])
    meter = MotionMeter("3",rx,120)
    try:
        for t,jpg in video(30,120):
            deadline = time.monotonic()+2
            while meter.inbox.qsize()>3 and time.monotonic()<deadline:
                time.sleep(.002)
            meter.submit(100+t,jpg)
        clock[0] = 113
        meter.worker.join(3)
        assert meter.progress["state"]=="done"
        assert abs(meter.progress["freed_delay_ms"]-45)<10
    finally:
        meter.stop.set()
        meter.worker.join(1)


def test_passive_control_and_rebase(tk_cleanup,track):
    tk = pytest.importorskip("tkinter")
    from bt.pose_sync_ui import PosePanel
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    calls = []
    cfg = dict(delay=145,freed_delay=0)
    app = SimpleNamespace(signal=calls.append,canon_config=cfg)
    try:
        panel = PosePanel(root,app)
        panel.open()
        info = dict(mode="fixed",image="jpeg",freed={"pan":0})
        packet = dict(clock=time.monotonic(),canon=info)
        panel.add(packet)
        panel.start()
        assert calls==["align 1\n"]
        assert command_for_line(calls[-1])=="align 1"
        info["pose_sync"] = dict(estimate(track,encoder(60,45),145),state="done",token="1")
        panel.add(packet)
        assert calls==["align 1\n","align stop\n"]
        assert cfg["freed_delay"]==0
        assert panel.proposed()==pytest.approx(45,abs=10)
        cfg["delay"] = 180
        panel.commit()
        assert cfg["freed_delay"]==pytest.approx(80,abs=10)
        panel.close()
        assert command_for_line("align 1 2")=="help"
    finally:
        root.destroy()
