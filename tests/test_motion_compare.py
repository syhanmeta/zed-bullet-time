import csv
from threading import Event
import time

import pytest

from bt.motion_compare import compare_options, save_summary
from bt.rig_plan import DEFAULTS

OPTIONS = [DEFAULTS,dict(DEFAULTS,z=-8,tilt=-8)]


def test_summary_order_gaps_and_output(tmp_path):
    args = 0,250,30,0
    result = compare_options(OPTIONS,None,None,*args)
    assert result[0].index==1 and result[1].index==0
    assert result[1].longest==10 and result[1].first_bad==0
    assert result[0].total==31 and len(result[0].flags)==121
    assert result[0].travel==2
    assert not result[0].flags[result[0].first_bad]
    path = tmp_path/"qa.csv"
    save_summary(path,result,*args)
    rows = list(csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines()))
    assert rows[0]["rank"]=="1" and rows[0]["candidate_0_current"]=="1"
    assert rows[1]["longest_gap_s"]=="10.0"


def test_tie_and_cancel():
    stop = Event()
    stop.set()
    assert compare_options(OPTIONS,None,None,0,250,30,2,stop) is None
    with pytest.raises(ValueError):
        compare_options(OPTIONS,None,None,0,250,30,4)
    results = compare_options([DEFAULTS,DEFAULTS.copy()],None,None,2,1000,5,2)
    assert results[0].index==0 and results[0].counts==results[1].counts
    assert results[0].counts[2]<results[0].counts[1]


@pytest.mark.parametrize("scenario",[0,3])
def test_modal_rehearsal_restore_and_cancel(tk_cleanup,scenario):
    tk = pytest.importorskip("tkinter")
    from bt.rig_plan_ui import Planner
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    def wait(win):
        deadline = time.monotonic()+8
        while win.timer is not None and time.monotonic()<deadline:
            root.update()
            time.sleep(.02)
        assert win.timer is None
    fields = {k:tk.StringVar(root,str(v)) for k,v in DEFAULTS.items()}
    try:
        p = Planner(root,fields)
        root.update()
        q = p.search()
        wait(q)
        old = q.compare()
        old.close()
        old.worker.join(3)
        assert root.grab_current()==q.win and not old.worker.is_alive()
        z = q.compare()
        z.delay.set("nan")
        z.start()
        assert z.results is None and str(z.open["state"])=="disabled"
        z.delay.set("500")
        z.speed.set("15")
        z.path.current(scenario)
        z.start()
        wait(z)
        row = z.results[0]
        assert row.index!=0
        demo = z.rehearse()
        assert demo.conditions[:3]==(0,500.,15.)
        assert demo.path.current()==scenario and demo.cfg["path_index"]==scenario
        assert demo.step==(row.first_bad or 0)
        assert demo.rows[demo.step][2].clear == (row.first_bad is None)
        assert all(r[2].clear for r in demo.rows[:demo.step])
        assert demo.timer is None
        demo.close()
        assert float(p.params["x"].get())==row.config["x"]
        p.restore()
        assert float(p.params["z"].get())==DEFAULTS["z"]
        p.close()
        assert all(float(fields[k].get())==v for k,v in DEFAULTS.items())
    finally:
        root.destroy()


@pytest.mark.parametrize("path",range(4))
def test_motion_scenarios_match_geometry_and_reports(path,tmp_path):
    from bt.motion_review import positions, PATHS, review, save_report
    from bt.framing_demo import scene, camera
    cfg = dict(DEFAULTS,path_index=path)
    start = positions(cfg,0)
    mid = positions(cfg,60)
    end = positions(cfg,120)
    if path==0:
        assert start[0,0]<start[1,0] and end[0,0]>end[1,0]
    elif path==1:
        assert (end[:,0]>start[:,0]).all() and end[0,0]<end[1,0]
    elif path==2:
        assert (mid[:,2]>start[:,2]).all()
    else:
        assert mid[0,1]-start[0,1]==pytest.approx(.62)
        assert mid[1,1]==start[1,1]
        assert positions(cfg,55)[0,1]==start[0,1]
        before = dict(scene(cfg,camera(cfg),55)[1])[1]
        apex = dict(scene(cfg,camera(cfg),60)[1])[1]
        assert apex[1]<before[1] and apex[3]<before[3]
    report = tmp_path/"trajectory.csv"
    save_report(report,review(cfg),cfg,0,250,30,False)
    with report.open(encoding="utf-8-sig") as stream:
        assert next(csv.DictReader(stream))["scenario"]==PATHS[path]


def test_front_clearance_with_principal_point_and_retreat():
    from bt.motion_compare import front_clearance
    from bt.motion_review import review
    from bt.rig_plan import pinhole
    cfg = dict(DEFAULTS,path_index=2)
    extra = front_clearance(cfg,None,0)
    assert extra==pytest.approx(.563,abs=.003)
    front = pinhole(100)
    front[5]+=80
    assert front_clearance(cfg,front,0)>extra
    assert any(r[2].front for r in review(cfg))
    moved = dict(cfg,center_z=cfg["center_z"]-extra-.001)
    assert all(not r[2].front for r in review(moved))
    assert front_clearance(DEFAULTS,None,0)==0
