import json
import shutil
import subprocess

import pytest

from bt import rehearsal
from bt.director import Analyst, clip_window, parse_mark
from bt.highlight_library import Library


def play(kind):
    x = .22 if kind=="shot" else .5
    path = [(.20,.50),(.20,.44),(.22,.37),(.23,.29),(.25,.21),(.34,.18),(.43,.22),(.50,.34)]
    if kind=="block":
        path = [(.2,.5),(.2,.48),(.31,.4),(.39,.30),(.5,.19),(.42,.29),(.33,.35),(.33,.36)]
    for i,top in enumerate([.39,.39,.34,.28,.21,.25,.30,.36]):
        players = [[x-.08,top,x+.08,top+.48,.9]]
        if kind=="block":
            players.append([.16,.4,.32,.88,.8])
        a,b = path[i]
        yield dict(players=players,balls=[[a-.02,b-.02,a+.02,b+.02,.8]])


@pytest.mark.parametrize("kind",["shot","block"])
def test_actions(kind):
    analyst = Analyst(rim=(.5,.32,.11))
    events = [analyst.update(i+1,i/10,**row)[2] for i,row in enumerate(play(kind))]
    event, = filter(None,events)
    assert event["kind"]==kind and event["seq"]==5
    assert event["framing"]==90 and event["importance"]>=65


def test_mark_and_window():
    line = "mark 21 ue shot basketball .1 .2 .3 .4 "
    assert not parse_mark(line+"101 100")
    assert not parse_mark(line+"1 -1")
    mark = parse_mark(line+"70 82")
    frames = list(range(60))
    assert clip_window(40,frames,mark,10)==(30,frames[10:51])
    assert clip_window(2,frames,mark,10)==(2,frames[:13])
    assert clip_window(40,frames,None,10)==(40,frames)


def test_replay_metrics():
    row = dict(kind="jump",time=3,importance=56)
    rehearsal.enrich(row,[-30]*6+[-12])
    assert row["importance"]==61
    m = rehearsal.evaluate([row,row],[row,dict(kind="shot",time=3)])
    assert m["tp"]==m["fp"]==m["fn"]==1 and m["precision"]==m["recall"]==.5


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="ffmpeg required")
def test_clips(tmp_path,monkeypatch):
    from bt.__main__ import main
    video = tmp_path/"경기.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=size=320x180:duration=3",
                    "-f","lavfi","-i","sine=duration=3",str(video)],check=True)
    monkeypatch.setattr(rehearsal,"detect",lambda *_:play("shot"))
    out = tmp_path/"review"
    assert main(["rehearse","--video",str(video),"--out",str(out),"--rim",".5",".32",".11",
                 "--clips","--audio"])==0
    report = json.loads((out/"report.json").read_text())
    assert report["audio"] and report["events"][0]["time"]==.4
    lib = Library(tmp_path)
    lib.register(out/"0000"/"highlight.mp4")
    assert lib.rows("shot","all")[0]["event"]=="shot"


def test_analysis_independent_of_preview(monkeypatch):
    from bt import live
    import numpy as np
    lines = []
    monkeypatch.setattr(live,"emit",lines.append)
    channel = live.AnalysisFeed()
    channel.submit(42,1,np.zeros((90,160,3),dtype=np.uint8))
    channel.close()
    assert json.loads(lines[0][10:])["seq"]==42


def test_detector_keeps_event_while_preview_stalls(monkeypatch):
    import io
    from types import SimpleNamespace
    from bt import director_worker
    rows = list(play("shot"))+[dict(players=[],balls=[])]*40
    proc = SimpleNamespace(stdin=io.StringIO(),stdout=io.StringIO("".join(json.dumps(row)+"\n" for row in rows)),
                           wait=lambda:0,poll=lambda:0)
    monkeypatch.setattr(director_worker,"worker",lambda *a,**kw:proc)
    worker = director_worker.Detector()
    worker.analyst = Analyst(rim=(.5,.32,.11))
    for i in range(len(rows)):
        worker.pending.put((i+1,i/10,"jpeg",worker.analyst),timeout=2)
    _,event = worker.events.get(timeout=2)
    assert event["kind"]=="shot" and event["seq"]==5 and worker.results.qsize()==2
    worker.close()


def test_depth_coverage():
    import numpy as np
    from bt.director import depth_coverage
    depth = np.zeros((10,20),dtype="uint16")
    depth[:5,:10] = 2000
    assert depth_coverage(depth,[0,0,.5,1])==50


def test_scoreboard(tmp_path):
    from PIL import Image, ImageDraw
    from bt.scoreboard import Scoreboard, POINTS, SEGMENTS
    config = tmp_path/"digits.json"
    config.write_text(json.dumps({"digits":{"clock":[[i/4,0,(i+1)/4,1] for i in range(4)]}}))
    board = Scoreboard(config)
    image = Image.new("RGB",(96,40))
    draw = ImageDraw.Draw(image)
    for k,digit in enumerate("0957"):
        for bit,(x,y) in zip(SEGMENTS[int(digit)],POINTS):
            if bit=="1":
                i,j = int(x*24)+24*k,int(y*40)
                draw.rectangle((i-1,j-1,i+1,j+1),fill="red")
    board.observe(image,0)
    assert board.at(0)=={}
    board.observe(image,.1)
    assert board.at(.12)=={"clock":"09:57"}
    assert board.at(.6)=={}
    assert board.digit(Image.new("RGB",(24,40)),[0,0,1,1]) is None


def test_soak_three_simulated_hours():
    a = Analyst(rim=(.5,.32,.11))
    hits = []
    for i in range(216000):
        k = min(i%1200,9)
        top = [.39,.39,.34,.28,.21,.25,.30,.36,.39,.39][k]
        y = [.58,.51,.41,.31,.23,.27,.34,.39,.50,.61][k]
        event = a.update(i+1,i/20,[[.42,top,.58,top+.48,.9]],[[.48,y-.02,.52,y+.02,.8]])[2]
        if event:
            hits.append((event["kind"],event["seq"]))
    assert hits==[("dunk",i*1200+5) for i in range(180)]
    assert len(a.tracks)==1 and len(a.tracks[1])<=40 and len(a.balls)<=48
