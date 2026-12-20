import threading
import time

import numpy as np
import pytest

from bt.rig_plan import DEFAULTS, views, pinhole
from bt.rig_search import recommend, subjects


BOX = [[-3, 3], [0, 1.5], [-9, -5.5]]


def test_repeatable_search_and_constraints():
    cfg = DEFAULTS.copy()
    base, picks, n, feet = recommend(cfg, BOX)
    assert cfg == DEFAULTS
    assert picks == recommend(cfg, BOX)[1]
    assert n > 100 and len(picks) == 3
    assert picks[0].score > base.score and picks[0].overlap > base.overlap
    assert picks[0].dual == len(feet) == 4
    for r in picks:
        for axis, (low, high) in zip("xyz", BOX):
            assert low <= r.config[axis] <= high
        assert -168 <= r.config["pan"] <= 168
        assert -29 <= r.config["tilt"] <= 89


def test_angle_only_and_goal():
    cfg = dict(DEFAULTS, x=.125, tilt_bias=3)
    bounds = [[cfg[k]]*2 for k in "xyz"]
    scores = []
    for goal in ("공연 전신 촬영", "사각지대 최소화"):
        base, picks, _, _ = recommend(cfg, bounds, goal=goal, front=pinhole(85))
        assert len(picks) == 1
        assert all(picks[0].config[k] == cfg[k] for k in "xyz")
        assert picks[0].score >= base.score
        scores.append(base.score)
    assert scores[0] != scores[1]


def test_people_occlude_each_other():
    cam = views(DEFAULTS)[0]
    feet = np.array([[0., -1., -2.], [0., -1., -4.]])
    assert subjects(cam, feet[1:], 1.75)[0].tolist() == [True]
    assert subjects(cam, feet, 1.75)[0].tolist() == [True, False]


@pytest.mark.parametrize("kwargs", [dict(count=0), dict(count=41), dict(floor=np.nan),
                                   dict(height=-1), dict(goal="unknown")])
def test_invalid_conditions(kwargs):
    with pytest.raises(ValueError):
        recommend(DEFAULTS, BOX, **kwargs)


def test_no_room_and_cancel():
    with pytest.raises(ValueError):
        recommend(DEFAULTS, [[0, 0], [0, 1], [-3, -3]])
    stop = threading.Event()
    stop.set()
    assert recommend(DEFAULTS, BOX, cancel=stop) is None


def test_preview_restore_and_cancel(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.rig_plan_ui import Planner
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    fields = {k: tk.StringVar(root, str(v)) for k, v in DEFAULTS.items()}
    try:
        p = Planner(root, fields)
        root.update()
        q = p.search()
        q.params[0].set("0")
        deadline = time.monotonic()+10
        while q.timer is not None and time.monotonic() < deadline:
            root.update()
            time.sleep(.02)
        assert q.result is None and str(q.use["state"]) == "disabled"
        q.close()
        q = p.search()
        deadline = time.monotonic()+10
        while q.result is None and time.monotonic() < deadline:
            root.update()
            time.sleep(.02)
        assert q.result
        q.selection.set(1)
        q.choose()
        expected = q.result[1][1].config
        q.preview()
        assert all(float(p.params[k].get()) == expected[k] for k in ("x", "y", "z", "pan", "tilt"))
        p.restore()
        assert all(float(p.params[k].get()) == DEFAULTS[k] for k in "xyz")
        q = p.search()
        q.close()
        q.worker.join(5)
        assert not q.worker.is_alive()
        p.close()
        assert all(float(fields[k].get()) == v for k, v in DEFAULTS.items())
        assert not errors
    finally:
        root.destroy()
