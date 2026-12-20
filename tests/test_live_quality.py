import json
from types import SimpleNamespace

import pytest
from bt.live_quality import QualityWindow
from bt.live_quality_ui import QualityPanel,describe


@pytest.mark.parametrize("hz,rear_hz",[(30,60),(60,30),(30,25),(30,30000/1001)])
def test_throttle_does_not_hide_loss(hz,rear_hz):
    rear = [(i/rear_hz+.12,None) for i in range(int(rear_hz*5)) if not 2<=i/rear_hz<2.3]
    pose = dict(camera_id=1,pan=1,tilt=0,roll=0,zoom=1,focus=0)
    samples = [(i/60,pose) for i in range(300) if not 3<=i/60<3.4]
    h = SimpleNamespace(cfg=dict(delay=120,tolerance=40,freed_port=5500),
                        snapshot=lambda:rear,freed=SimpleNamespace(snapshot=lambda:samples))
    q = QualityWindow(h)
    for i in range(hz*4):
        q.submit(i,i/hz)
        if i%13==0:
            q.measure(i/hz)
    result = q.measure(5)
    assert result["samples"]==4*hz and result["diagnostic_gaps"]==0
    assert result["missing"]==result["longest_missing"]
    assert abs(result["missing"]-.3*hz)<=2
    assert (result["reused"]>0)==(rear_hz<.95*hz)
    assert 0<result["pose_matched"]<result["matched"]
    assert result["trailing_missing"]==0
    assert len(describe(result))==7
    assert "camera_id" not in json.dumps(result,allow_nan=False)


def test_rolling_and_overload():
    q = QualityWindow(None)
    for i in range(1500):
        q.submit(i,i/60)
    result = q.measure(25)
    assert result["samples"]==1024 and result["queue_overflows"]==476
    q.submit(1500,34)
    result = q.measure(34)
    assert result["long_intervals"]==1 and "matched" not in result
    q.submit(1502,61)
    result = q.measure(61)
    assert result["samples"]==2 and result["diagnostic_gaps"]==1
    assert q.measure(92)=={}


def test_delay_and_offline():
    q = QualityWindow(SimpleNamespace(cfg=dict(delay=400,tolerance=40),
                                     snapshot=lambda:[],freed=None))
    q.submit(1,10)
    assert not q.measure(10.2)
    report = q.measure(10.5)
    assert report["matched"]==0 and report["trailing_missing"]==1
    assert report["skew_p95_ms"] is None and len(describe(report))==5


def test_late_arrivals_are_counted_once_without_rewriting_live_decision():
    frames = []
    q = QualityWindow(SimpleNamespace(cfg=dict(delay=0,tolerance=40),
                                     snapshot=lambda:frames,freed=None))
    for i in range(3):
        q.submit(i,10+i*.1)
    assert q.measure(10.3)["pending_rechecks"]==3
    frames.extend([(10.,None),(10.1,None)])
    q.submit(3,10.6)
    a = q.measure(10.7)
    assert (a["missing"],a["late_matches"],a["pending_rechecks"])==(4,2,2)
    frames.append((10.2,None))
    q.submit(4,11.4)
    b = q.measure(11.5)
    assert (b["missing"],b["late_matches"])==(5,2)
    q.submit(5,41)
    c = q.measure(41.1)
    assert c["late_matches"]==0 and c["pending_rechecks"]==1


def test_report_freezes_at_dialog_open(tk_cleanup,tmp_path,monkeypatch):
    import tkinter as tk
    from tkinter import filedialog
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        panel = QualityPanel(root)
        panel.open()
        q = QualityWindow(None)
        q.submit(2,3)
        panel.update(q.measure(3))
        out = tmp_path/"qa.json"
        def dialog(**_):
            q.submit(3,4)
            panel.update(q.measure(4))
            return str(out)
        monkeypatch.setattr(filedialog,"asksaveasfilename",dialog)
        panel.export()
        assert json.loads(out.read_text())["metrics"]["last_seq"]==2
        assert panel.data["last_seq"]==3
        panel.close()
    finally:
        root.destroy()
