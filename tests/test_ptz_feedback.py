import csv
from types import SimpleNamespace
import socket
import time

import pytest

from bt.ptz_feedback import Log, measure

MOVE = (10.,20.,-5.,"manual")


def sample(t,x):
    return t,dict(camera_id=3,pan=20*x,tilt=-5*x)


def series():
    return [sample(10+i*.05,min(1,max(0,(i-3)/20))) for i in range(-8,32)]


def test_settled_and_drift():
    rows = series()
    result = measure(rows,11.6,MOVE)
    assert result["state"]=="settled"
    assert result["response_ms"]==200
    assert result["arrival_ms"]==1150
    assert result["speed"]==pytest.approx(20.0)
    assert result["fps"]==20
    assert result["pan_error"]==result["tilt_error"]==0
    drift = measure(rows+[sample(11.6,1.1)],11.61,MOVE)
    assert drift["state"]=="drift"
    assert drift["pan_error"]==2
    assert drift["tilt_error"]==-.5


def test_missing_changed_camera_or_unstable():
    rows = series()
    assert measure(rows[:10]+rows[15:],11.6,MOVE)["state"]=="gap"
    assert measure(rows[7:],11.6,MOVE)["state"]=="baseline"
    rows[6]=sample(9.9,.05)
    assert measure(rows,11.6,MOVE)["state"]=="baseline"
    rows = series()
    rows[10][1]["camera_id"]=4
    assert measure(rows,11.6,MOVE)["state"]=="gap"


def test_no_inferred_metrics_when_continuous_or_invalid():
    assert measure([],1,None)["state"]=="waiting"
    assert measure(series(),14,MOVE)=={"state":"stale"}
    assert measure(series(),11.6,None)["state"]=="idle"
    for mode in ("hybrid","zed"):
        result = measure(series(),11.6,(*MOVE[:3],mode))
        assert result["state"]=="following" and "speed" not in result
    assert measure(series(),11.6,(10,1,0,"manual"))["state"]=="small"
    assert measure(series(),11.6,(10,-20,5,"manual"))["state"]=="reverse"
    assert measure([sample(10+i*.05,0) for i in range(-8,202)],20.1,MOVE)["state"]=="timeout"
    assert measure([sample(10+i*.05,int(i>=2)) for i in range(-8,10)],10.5,MOVE)["state"]=="undersampled"


def test_csv_bounded_and_redacted(tmp_path):
    log = Log()
    for i in range(1600):
        log.add(i/10,dict(state="idle",camera_id=1,host="private",password="private"))
    log.add(1,dict(state="bad"))
    assert len(log.rows)==1500
    path = tmp_path/"feedback.csv"
    log.save(path)
    text = path.read_text(encoding="utf-8-sig")
    assert "private" not in text and "bad" not in text
    assert next(csv.DictReader(text.splitlines()))["seconds"]=="10.0"


def test_udp_to_preview_and_successful_command_only(monkeypatch):
    from bt import canon
    from bt.canon_tracking import Driver
    from bt.freed import Receiver
    monkeypatch.setattr(canon.Hybrid,"receive",lambda self:None)
    monkeypatch.setattr(canon.Hybrid,"drive",lambda self:None)
    cfg = dict(source="rtsp://127.0.0.1/test",host="127.0.0.1",delay=0,tolerance=40,
               x=0,y=0,z=-6,yaw=180)
    h = canon.Hybrid(cfg,2)
    h.freed = Receiver("127.0.0.1",0,"127.0.0.1")
    try:
        actions = []
        driver = Driver(h,move=lambda cfg,pos:actions.append(pos))
        h.mode = "zed"
        driver.position((20.007,-5))
        assert h.motion[1:]==(20.01,-5,"zed")
        raw = bytes([0xd1,3])+int(19*32768).to_bytes(3,"big")+bytes(23)
        packet = raw+bytes([(64-sum(raw))%256])
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as tx:
            tx.sendto(packet,h.freed.sock.getsockname())
        for _ in range(40):
            if h.freed.latest():
                break
            time.sleep(.01)
        data = h.metadata()["feedback"]
        assert data["pan_error"]==-1.01 and data["tilt_error"]==5
        driver.stop_position()
        assert h.motion is None
        def failed(cfg,pos):
            raise OSError()
        driver.move = failed
        with pytest.raises(OSError):
            driver.position((1,2))
        assert h.motion is None
    finally:
        h.close()


def test_ui_measurement_to_rehearsal(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.ptz_feedback_ui import Feedback
    from bt.rig_plan import DEFAULTS
    from bt.rig_plan_ui import Planner
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    try:
        app = SimpleNamespace()
        ui = Feedback(root,app)
        ui.open()
        ui.paint(measure(series(),11.6,MOVE))
        ui.use.invoke()
        assert app.rehearsal_response==(200.,20.0)
        ui.paint({"state":"stale"})
        assert str(ui.use["state"])=="disabled" and ui.cells["pan"]["text"]=="—"
        ui.close()
        p = Planner(root,{k:tk.StringVar(root,str(v)) for k,v in DEFAULTS.items()},
                    response=app.rehearsal_response)
        r = p.rehearse()
        assert r.conditions[1:3]==app.rehearsal_response
        r.close()
        p.close()
    finally:
        root.destroy()


def test_completed_move_survives_window_and_resets():
    from bt.ptz_feedback import Observer
    now = time.monotonic()
    base = now-11.6
    obs = Observer()
    rows = [(t+base,row) for t,row in series()]
    rx = SimpleNamespace(recent=lambda seconds: rows)
    motion = (base+10,20,-5,"manual")
    assert obs.read(rx,motion)["state"]=="settled"
    rows[:] = [sample(now,1)]
    assert obs.read(rx,motion)["speed"]==20
    rows[:] = [sample(now,.5)]
    assert obs.read(rx,motion)["state"]=="drift"
    rows[:] = []
    assert "speed" not in obs.read(rx,motion)
    rows[:] = [sample(now,1)]
    assert "speed" not in obs.read(rx,None)
    assert "speed" not in obs.read(rx,(now,5,10,"manual"))
