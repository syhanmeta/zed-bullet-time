import csv

import numpy as np
import pytest

from bt.motion_review import (HZ, STEPS, positions, project, reason, render_rear,
                              review, save_report)
from bt.rig_plan import DEFAULTS, views


def test_bounded_pan_per_axis_and_delay():
    cfg = dict(DEFAULTS, pan=-10)
    rows = review(cfg,selected=1,speed=6,delay_ms=500)
    assert all(r[0].pan == -10 for r in rows)
    assert all(r[2].pan == -10 for r in rows[:6])
    assert rows[6][2].pan == pytest.approx(-9.5)
    assert rows[6][2].note == "회전 중"
    for a,b in zip(rows,rows[1:]):
        assert abs(a[2].pan-b[2].pan) <= 6/HZ+1e-8
        assert abs(a[2].tilt-b[2].tilt) <= 6/HZ+1e-8
    for i in (80+6,98+6):
        assert rows[i][2].note.endswith("누락")
        assert rows[i][2].pan == rows[i-1][2].pan


def test_slower_response_and_visibility_diagnostics():
    fast = review(DEFAULTS,selected=2)
    slow = review(DEFAULTS,selected=2,delay_ms=1000,speed=5)
    assert all(a[:2]==b[:2] for a,b in zip(fast,slow))
    assert sum(r[2].clear for r in fast)>sum(r[2].clear for r in slow)
    zed, rear = views(DEFAULTS)
    assert "겹침" in reason(zed, positions(DEFAULTS,60), [0,1])
    assert reason(rear, positions(DEFAULTS,0), [0,1])
    assert fast[0][0].rear


@pytest.mark.parametrize("delay,speed",[(float("nan"),30),(0,0),(-1,5),(3001,5),(0,181)])
def test_bad_motion_settings(delay,speed):
    with pytest.raises(ValueError):
        review(DEFAULTS,speed=speed,delay_ms=delay)


def test_rear_projection_with_lens_and_backfaces():
    lens = dict(size=[640,360],f=[400,400],c=[319.5,179.5],coeff=[.05,0,0,0,0])
    rear = views(DEFAULTS,lens=lens)[1]
    screen, depth = project(rear, [[0,0,-3],[1,0,-3],[0,0,-9]])
    np.testing.assert_allclose(screen[0],[.5,.5])
    assert screen[1,0] < .5-400/3/640
    assert depth[2]<0 and np.isnan(screen[2]).all()
    rows = review(DEFAULTS,lens=lens)
    assert render_rear(DEFAULTS,lens,32,rows[32][2]).size == (640,360)


def test_limits_and_missing_aim():
    cfg = dict(DEFAULTS,yaw=0)
    rows = review(cfg)
    assert rows[60][1].pan is None and not rows[60][1].clear
    assert render_rear(cfg,None,60,rows[60][1]).size == (640,360)
    assert all(r[2].pan==0 for r in rows)


def test_csv_does_not_include_sources(tmp_path):
    cfg = dict(DEFAULTS,source="private-url",host="private-address")
    path = tmp_path/"report.csv"
    rows = review(cfg)
    save_report(path,rows,cfg,0,250,30,False)
    text = path.read_text(encoding="utf-8-sig")
    assert "private" not in text
    records = list(csv.DictReader(text.splitlines()))
    assert len(records) == (STEPS+1)*3
    assert float(records[-1]["time_s"]) == 10
    assert records[-1]["mode"] == "지연 추적"
    assert records[-1]["delay_ms"] == "250"
    assert records[-1]["speed_deg_s"] == "30"
