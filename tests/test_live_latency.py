import queue
import threading
from collections import deque
from types import SimpleNamespace

import numpy as np
import pytest

from bt.director import Analyst
from bt.director_ui import Director
from bt.director_worker import Detector
from bt.live import AnalysisFeed


def sampler():
    feed = AnalysisFeed.__new__(AnalysisFeed)
    feed.next_sample = None
    feed.frames = queue.Queue(1)
    return feed


@pytest.mark.parametrize("fps",[15,24,25,30,50,60])
def test_rate_and_dunk(fps):
    feed = sampler()
    analyst = Analyst(rim=(.5,.32,.11))
    events = []
    seen = []
    for i in range(fps*3):
        t = i/fps
        feed.submit(i+1,t,None)
        if feed.frames.empty():
            continue
        seq,stamp,_ = feed.frames.get_nowait()
        seen.append(seq)
        top = np.interp(t,np.arange(10)/10,[.39,.39,.34,.28,.21,.25,.30,.36,.39,.39])
        y = np.interp(t,np.arange(10)/10,[.58,.51,.41,.31,.23,.27,.34,.39,.50,.61])
        event = analyst.update(seq,stamp,[[.42,top,.58,top+.48,.9]],[[.48,y-.02,.52,y+.02,.7]])[2]
        if event:
            events.append(event)
    assert len(seen)==min(fps,20)*3
    assert len(events)==1 and events[0]["kind"]=="dunk"
    assert abs(events[0]["time"]-.4)<=.05


def test_latest_only_and_event_fifo():
    feed = sampler()
    worker = Detector.__new__(Detector)
    worker.closed = False
    worker.lock = threading.Lock()
    worker.pending = queue.Queue(1)
    worker.replaced = 0
    worker.analyst = Analyst()
    worker.events = queue.Queue(16)
    worker.events.put((.2,dict(seq=1)))
    for seq in range(1,101):
        feed.submit(seq,seq/20,None)
        worker.submit(dict(seq=seq,clock=seq/20,views=[dict(image="x")]))
    assert feed.frames.get_nowait()[0]==100
    assert worker.pending.get_nowait()[0]==100 and worker.replaced==99
    assert worker.events.get_nowait()[1]["seq"]==1
    worker.timings = deque((i/20,i) for i in range(100))
    assert worker.performance()==(20.,94,99)
    worker.closed = True
    worker.submit({})
    assert worker.pending.empty()


def test_fast_event_poll_ignores_previous_settings():
    events = queue.Queue()
    events.put((1,{"seq":1}))
    events.put((2,{"seq":2}))
    delivered = []
    timers = []
    ui = Director.__new__(Director)
    ui.since = 1.5
    ui.packet = {"seq":3}
    ui.worker = SimpleNamespace(events=events)
    ui.monitor = SimpleNamespace(window=SimpleNamespace(after=lambda ms,cb:timers.append(ms)))
    ui.suggest = delivered.append
    ui.check_events()
    ui.drain_events()
    assert delivered==[{"seq":2}] and timers==[20]
