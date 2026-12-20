"""Offline rig planner: projection, calibrated optics and draft-only UI."""
from types import SimpleNamespace

import numpy as np
import pytest

from bt.canon import angles
from bt.rig_plan import DEFAULTS,Projection,coverage,values,views,zoom_lens


def profiles():
    a = dict(size=[640,360],camera_id=2,zoom=100,focus=11,f=[500,505],
             c=[315,176],rms=.2,nodal_mm=[10,0,100],coeff=[.08,0,0,0,0])
    return [a,dict(a,zoom=300,f=[900,905])]


def test_analytic_front_and_rear_coverage():
    cfg = dict(DEFAULTS,front=90,rear=90,width=4,depth=4)
    a,b = views(cfg)
    points = np.array([[0,0,-3],[0,0,1],[0,0,-7],[2,0,-1],[2,0,-5],[4,0,-3]])
    assert a.contains(points).tolist()==[True,False,True,False,True,False]
    assert b.contains(points).tolist()==[True,True,False,True,False,False]
    ids,p = coverage(cfg,(a,b))
    assert set(np.unique(ids))=={1,2,3}
    # Each end loses two right triangles of area 0.5 m² out of 16 m².
    np.testing.assert_allclose(p,[0,6.25,6.25,87.5],atol=.17)
    cfg["level"] = 20
    assert coverage(cfg,views(cfg))[1][0]==100


def test_canon_aim_and_offset_consistent():
    cfg = dict(DEFAULTS,x=-1,y=.8,z=-8,yaw=176,tilt_bias=2.2)
    point = np.array([.6,-.65,-2.8])
    cfg["pan"],cfg["tilt"] = angles(cfg,point)
    a,b = views(cfg)
    assert b.axes[2]@((point-b.center)/np.linalg.norm(point-b.center))>.999999
    np.testing.assert_allclose(b.axes@b.axes.T,np.eye(3),atol=1e-10)
    near,far = [zoom_lens(profiles(),z) for z in [100,200]]
    assert far["f"]==[700,705]
    cam = views(cfg,lens=far)[1]
    np.testing.assert_allclose(cam.center,b.center+np.array([.01,0,.1])@b.axes)
    assert coverage(cfg,views(cfg,lens=near))[1][3]>coverage(cfg,views(cfg,lens=far))[1][3]
    with pytest.raises(ValueError):
        zoom_lens(profiles(),99)


@pytest.mark.parametrize("az,el",[(0,90),(90,22),(-131,45)])
def test_drag_on_independent_height(az,el):
    proj = Projection([0,0,-3],az,el,44,(800,600))
    np.testing.assert_allclose(proj.pick(proj.screen([-1,1.3,-4]),1.3),[-1,-4])


def test_optics_and_input_limits():
    for bad in (dict(width=0),dict(level="nan"),dict(pan=180),dict(front=""),dict(depth="inf")):
        with pytest.raises(ValueError):
            values(dict(DEFAULTS,**bad))
    custom = [640,360,800,600,150,120]
    cam = views(DEFAULTS,custom)[0]
    assert cam.contains(np.array([[-1,0,-2],[1,0,-2]])).tolist()==[False,True]


def test_planner_restore_apply_and_cancel(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.rig_plan_ui import Planner
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    errors = []
    root.report_callback_exception = lambda *args:errors.append(args)
    fields = {k:tk.StringVar(root,str(v)) for k,v in DEFAULTS.items()}
    def tick():
        root.after(100,root.quit)
        root.mainloop()
    try:
        p = Planner(root,fields)
        tick()
        assert p.marker is not None
        p.remember()
        prior = [v["text"] for v in p.numbers.values()]
        x,y = p.marker
        p.press(SimpleNamespace(x=x,y=y))
        p.motion(SimpleNamespace(x=x+60,y=y))
        p.release(None)
        tick()
        assert [v["text"] for v in p.numbers.values()]!=prior
        p.restore()
        tick()
        assert [v["text"] for v in p.numbers.values()]==prior
        p.use_profiles(profiles())
        p.slider.set(200)
        tick()
        assert "200" in p.lens_label["text"]
        assert p.timer is None
        p.params["x"].set("5")
        p.close()
        assert fields["x"].get()=="0"
        p = Planner(root,fields)
        p.params["z"].set("-9")
        p.params["pan"].set("14")
        p.params["y"].set("nan")
        p.apply()
        assert fields["z"].get()=="-6"
        p.params["y"].set("0")
        p.apply()
        assert float(fields["z"].get())==-9 and fields["pan"].get()=="0"
        assert not errors
    finally:
        root.destroy()
