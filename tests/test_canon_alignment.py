"""Calibration of a surveyed level mount. No physical PTZ or sockets."""
import pytest

from bt.canon import angles,validate
from bt.canon_alignment import fit
from bt.canon_preflight import example,rehearse

ROWS = [(-1.5,0,-3,29.07,-1.2),(0,0,-3,2.5,-1.2),
        (1.5,.5,-3,-24.07,7.28),(.6,-.3,-2,-6.03,-5.44)]


def test_fit_and_reapply():
    cfg = validate(example())
    report = fit(cfg,ROWS)
    assert not report["reason"]
    assert report["yaw"]==177.5 and report["tilt_bias"]==-1.2
    assert report["before"]>2.7 and report["after"]<.01
    assert cfg["yaw"]==180 and cfg["tilt_bias"]==0
    adjusted = dict(cfg,yaw=report["yaw"],tilt_bias=report["tilt_bias"])
    assert angles(adjusted,ROWS[-1][:3])==ROWS[-1][3:]
    assert "-6.03" in str(rehearse(adjusted,ROWS[-1][:3]))
    assert fit(adjusted,ROWS)["reason"]


def test_across_wrap_with_noise():
    base = dict(validate(example()),yaw=179,tilt_bias=.5)
    true = dict(base,yaw=-178.5,tilt_bias=1.3)
    rows = []
    for row,noise in zip(ROWS,[.05,-.12,.03,-.06]):
        pan,tilt = angles(true,row[:3])
        rows.append((*row[:3],pan+noise,tilt-noise))
    result = fit(base,rows)
    assert not result["reason"] and result["after"]<.2
    assert result["yaw"]==pytest.approx(-178.5,abs=.1)


def test_independent_check_and_invalid_data():
    cfg = validate(example())
    bad = ROWS[:3]+[(.6,-.3,-2,-8.53,-4.24)]
    assert fit(cfg,bad)["reason"]
    noisy = ROWS[:2]+[(1.5,.5,-3,-22,7.28),ROWS[-1]]
    assert fit(cfg,noisy)["reason"]
    for rows in (ROWS[:3],ROWS[:3]+[ROWS[0]],ROWS[:3]+[(0,0,-6,1,1)],
                 ROWS[:3]+[(0,0,-4,0,float("nan"))],
                 [(0,0,-3-i*.3,0,0) for i in range(4)]):
        with pytest.raises(ValueError):
            fit(cfg,rows)
    with pytest.raises(ValueError):
        fit(dict(cfg,yaw=160),ROWS)


@pytest.mark.parametrize("value",[11,-11,"NaN","inf"])
def test_bias_limits(value):
    with pytest.raises(ValueError):
        validate(dict(example(),tilt_bias=value))


def test_ui_validation_and_atomic_apply(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.canon_ui import alignment
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    try:
        fields = {k:tk.StringVar(root,str(v)) for k,v in validate(example()).items()}
        rows = [[tk.StringVar(root,str(v)) for v in row] for row in ROWS]
        def show():
            alignment(root,fields,rows)
            top = root.grab_current()
            root.update()
            assert top.winfo_reqwidth()<880
            buttons = top.winfo_children()[0].winfo_children()[-1].winfo_children()
            return buttons[-2:]
        cancel,apply = show()
        assert apply["state"]=="normal"
        rows[-1][-1].set("12")
        assert apply["state"]=="disabled"
        cancel.invoke()
        assert float(fields["yaw"].get())==180
        rows[-1][-1].set("-5.44")
        cancel,apply = show()
        apply.invoke()
        assert float(fields["yaw"].get())==177.5
        assert float(fields["tilt_bias"].get())==-1.2
    finally:
        root.destroy()
