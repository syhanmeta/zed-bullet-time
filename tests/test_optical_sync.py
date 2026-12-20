import base64
import io
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from bt.capture_zed import command_for_line
from bt.optical_sync import estimate, luminance, from_jpeg, Meter, parse_measure

PULSES = [(1.92,2.48),(3.27,4.21),(5.1,5.66),(7.12,8.24),(9,9.54)]


def signal(rate,delay=0,pulses=PULSES):
    rng = np.random.default_rng(int(rate*100))
    rows = []
    for i in range(round(rate*12)):
        t = i/rate
        bright = any(a<=t<b for a,b in pulses)
        rows.append((t+delay+rng.uniform(-.001,.001), (195 if bright else 32)+rng.normal(0,4)))
    return rows


@pytest.mark.parametrize("front,rear",[(15,29.97),(30,25),(60,59.94),(29.97,60),(24,15)])
@pytest.mark.parametrize("lag",[-.48,0,.125,1.3])
def test_mixed_rates_and_sign(front,rear,lag):
    result = estimate(signal(front),signal(rear,lag))
    assert result["delay_ms"] == pytest.approx(lag*1000,abs=500/front+500/rear+2)
    assert result["matched"]==10


def test_missing_event_and_periodic_ambiguity():
    result = estimate(signal(30),signal(25,.3,PULSES[1:]))
    assert result["matched"]==8
    assert result["delay_ms"]==pytest.approx(300,abs=35)
    periodic = [(i,i+.5) for i in range(2,10)]
    with pytest.raises(ValueError,match="주기"):
        estimate(signal(30,0,periodic),signal(25,.15,periodic))


def test_invalid_measurements():
    valid = signal(30)
    for broken in ([],valid[:12],valid[:100]+valid[130:],[(t,10) for t,x in valid],
                   valid[::-1],valid+[(13,np.nan)],signal(30,2.3)):
        with pytest.raises(ValueError):
            estimate(valid,broken)


def jpg(value):
    buf = io.BytesIO()
    Image.new("RGB",(128,72),(value,)*3).save(buf,"JPEG")
    return buf.getvalue()


def test_command_and_pixels():
    cmd = "light 101 .2 .3 .4 .6 0 0 1 1"
    assert command_for_line(cmd)==cmd
    assert command_for_line("light stop")=="light stop"
    assert parse_measure(cmd)[0]=="101"
    for other in ("light 0","light start","light 1 nan 0 1 1 0 0 1 1",
                  "light 1 0 0 0.001 .5 0 0 1 1",cmd+" 2"):
        assert command_for_line(other)=="help"
    arr = np.zeros((80,128,3),np.uint8)
    arr[:,64:]=180
    assert luminance(arr,(.5,0,1,1))==180
    assert from_jpeg(jpg(80),(.25,.25,.75,.75))==80


def test_threaded_meter_and_cancel():
    meter = Meter("1",[[0,0,1,1]]*2)
    try:
        images = {v:jpg(v) for v in (30,195)}
        frames = {v:np.full((72,128,3),v,np.uint8) for v in images}
        for t,light in signal(15):
            v = 30 if light<100 else 195
            while meter.inbox.qsize()>8:
                time.sleep(.001)
            meter.submit(0,meter.start+max(0,t),frames[v])
            meter.submit(1,meter.start+t+.15,images[v])
        meter.end = time.monotonic()
        meter.worker.join(2)
        assert meter.progress["state"]=="done"
        assert meter.progress["delay_ms"]==pytest.approx(150,abs=1)
    finally:
        meter.stop.set()
        meter.worker.join(1)
    other = Meter("2",[[0,0,1,1]]*2)
    other.stop.set()
    other.worker.join(1)
    assert not other.worker.is_alive()


def test_light_panel_never_changes_current_session(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.optical_sync_ui import LightPanel
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    try:
        calls = []
        config = dict(delay=10)
        app = SimpleNamespace(canon_config=config,signal=calls.append)
        pic = base64.b64encode(jpg(80)).decode()
        packet = dict(clock=time.monotonic(),views=[dict(image=pic)],canon=dict(image=pic,mode="fixed"))
        monitor = SimpleNamespace(window=root,app=app,director=SimpleNamespace(packet=packet),
                                  tracking=SimpleNamespace(enabled=False))
        panel = LightPanel(monitor)
        panel.open()
        root.update()
        for i in range(2):
            panel.press(i,SimpleNamespace(x=120,y=80))
            panel.drag(i,SimpleNamespace(x=180,y=120))
        panel.start()
        assert parse_measure(calls[-1])
        result = estimate(signal(30),signal(30,.15))
        packet["canon"]["light"] = dict(token="bad",state="done",drops=0,**result)
        panel.show(packet)
        assert panel.result is None
        packet["canon"]["light"]["token"] = panel.token
        panel.show(packet)
        assert panel.result==150 and config["delay"]==10
        panel.commit()
        assert panel.original==10 and config["delay"]==150
        assert calls[-1]=="light stop\n" and len(calls)==2
        panel.close()
    finally:
        root.destroy()


def test_repeat_and_sanitized_export(tmp_path):
    from bt.optical_sync import save_csv, summarize
    result = estimate(signal(30),signal(30,.1))
    results = [dict(result,delay_ms=value,drops=0,source="private") for value in (450,100,105,90)]
    assert not summarize(results[:3])[2]
    assert summarize(results)==(100,15,True)
    path = tmp_path/"sync.csv"
    save_csv(path,results)
    text = path.read_text(encoding="utf-8-sig")
    assert len(text.splitlines())==5 and "private" not in text


def test_offline_rehearsal_and_retry(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.optical_sync_ui import Simulator
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    try:
        s = Simulator(root)
        assert "일치" in s.status["text"]
        s.periodic.set(True)
        s.run()
        assert "주기" in s.status["text"]
        s.values[0].set("nan")
        s.run()
        assert "FPS" in s.status["text"]
        s.close()
        assert root.grab_current()==root
    finally:
        root.destroy()
