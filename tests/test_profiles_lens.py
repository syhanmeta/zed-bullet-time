import json
from types import SimpleNamespace
import numpy as np
import pytest

from bt.camera_profiles import SINGLE,DUAL,MULTI,recorded,outputs,configure_capture,choose_render
from bt.canon import save_pair
from bt.freed import sample_at
from bt.rear_calibration import inputs,calibrate,aligned_camera
from bt.lens import warp,rectify,check
from tools.mock_canon import make


@pytest.fixture
def scene(tmp_path):
    path = tmp_path/"take"
    cam = make(path)
    data = inputs(path)
    profile = dict(f=[cam.fx,cam.fy],c=[cam.cx,cam.cy],size=[640,360],rms=.15,
                   coeff=[-.115,.032,.001,-.001,0],zoom=0,focus=None,camera_id=1)
    return path,data,profile


def test_modes_and_missing_frame(scene):
    path,data,_ = scene
    assert recorded(data[0],1)==[DUAL,SINGLE]
    (path/"canon/000001.jpg").unlink()
    assert recorded(data[0],1)==[SINGLE]
    assert recorded(SimpleNamespace(cameras=[1,2],frame_count=1),0)==[MULTI]
    assert "orbit" in outputs(MULTI) and "orbit" not in outputs(SINGLE)
    assert "pose" in outputs(SINGLE,True) and "pose" not in outputs(SINGLE)
    assert "rear-fusion" in outputs(DUAL) and "rear-fusion" not in outputs(DUAL,live=True)


def test_render_dialog(scene,monkeypatch, tk_cleanup):
    import tkinter as tk
    from tkinter import ttk
    from bt.control import Console
    path,data,_ = scene
    try:
        window = tk.Tk()
    except tk.TclError as e:
        pytest.skip(str(e))
    window.withdraw()
    try:
        app = Console(window,path.parent)
        app.camera_fps.set("60")
        sent = []
        monkeypatch.setattr(app,"start",lambda args,*_:sent.append(args))
        app.capture("capture")
        assert sent[-1][sent[-1].index("--fps")+1]=="60"
        app.resolution.set("HD2K")
        assert app.camera_fps.get()=="15"
        app.resolution.set("HD1080")
        assert app.camera_fps.get()=="30"
        app.canon_saved = {"source":"example"}
        configure_capture(app,DUAL)
        assert app.canon_config and app.ui.direct_capture["state"]=="disabled"
        configure_capture(app,MULTI)
        assert not app.canon_config and app.rig.get()
        configure_capture(app,SINGLE)
        assert not app.rig.get() and not app.canon_config
        called = []
        monkeypatch.setattr("bt.rear_picker.pick",lambda *args,**kwargs:called.append((args,kwargs)))
        for source,mode in [(1,0),(0,2)]:
            win = choose_render(app)
            widgets = win.winfo_children()[0].winfo_children()
            src,out = [w for w in widgets if isinstance(w,ttk.Combobox)]
            src.current(source)
            src.event_generate("<<ComboboxSelected>>")
            out.current(mode)
            next(w for w in widgets if isinstance(w,tk.Button)).invoke()
        assert app.auto_queue.pop()==(path,1,"web")
        assert called==[((app,path,1),{"render_default":True})]
    finally:
        window.destroy()


def test_freed_match_and_delay(tmp_path):
    a = dict(camera_id=1,zoom=1,focus=3,pan=179,tilt=5,roll=0)
    b = dict(a,pan=-179,tilt=7)
    samples = [(1.,a),(1.04,b)]
    times = [1.,1.04]
    pose = sample_at(samples,times,1.02)
    assert pose["pan"]==pytest.approx(180) and pose["tilt"]==pytest.approx(6)
    for changed in [dict(zoom=3),dict(camera_id=2),dict(focus=4),dict(pan=10)]:
        assert sample_at([(1.,a),(1.04,dict(b,**changed))],times,1.02) is None
    assert sample_at(samples,times,2.) is None
    cfg = dict(delay=0,tolerance=40,source="video",x=0,y=0,z=0,yaw=0,freed_delay=120)
    meta = save_pair(tmp_path,[SimpleNamespace(received=.9)],0,[(.9,b"jpg")],cfg,samples)
    assert meta["freed_matched"]==1 and meta["frames"][0]["freed"]["method"]=="interpolated"


def test_lens_pose_and_guard(scene):
    path,data,lens = scene
    pairs = np.asarray(json.loads((path/"pairs.json").read_text()))
    pairs[:,2:] = warp(pairs[:,2:],lens)
    cal = calibrate(data,pairs,lens)
    assert cal["inliers"]==60 and cal["mean_px"]<.05
    rgb = data[3]
    assert np.array_equal(rectify(rgb,dict(lens,coeff=[0]*5))[0],rgb)
    assert not rectify(rgb,dict(lens,coeff=[.05,0,0,0,0]))[1][0,0]
    for bad in [dict(size=[320,180]),dict(focus=3),dict(zoom=4),dict(coeff=[-1,0,0,0,0]),dict(rms=5)]:
        with pytest.raises(ValueError):
            check(dict(lens,**bad),data)
    other = inputs(path,2)
    other[4]["freed"]["focus"] = 8
    with pytest.raises(ValueError,match="focus"):
        aligned_camera(cal,other)
    with pytest.raises(ValueError,match="focus"):
        aligned_camera(dict(cal,lens=None),other)


def test_nodal_offset_preserves_pivot(scene):
    path,data,lens = scene
    lens.update(nodal_mm=[0,0,85],coeff=[0]*5)
    cal = calibrate(data,json.loads((path/"pairs.json").read_text()),lens)
    first = aligned_camera(cal,data)
    other = inputs(path,2)
    other[4]["freed"]["pan"] = 30
    last = aligned_camera(cal,other)
    assert np.linalg.norm(first.position-last.position)>.04
    np.testing.assert_allclose(first.position-first.pose[:3,2]*.085,
                               last.position-last.pose[:3,2]*.085)
