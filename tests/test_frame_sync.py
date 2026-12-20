"""Mixed-rate, jitter and dropped-frame QA, without camera hardware."""
import io
import json
import struct
from types import SimpleNamespace

import pytest
from PIL import Image

from bt.frame_sync import MediaClock,limit,lookahead,rate
from bt.canon import match_frames,save_pair
from bt.ue_live import packet


def cfg(**kw):
    return dict(dict(source="test",delay=120,tolerance=40,x=0,y=0,z=0,yaw=0),**kw)


@pytest.mark.parametrize("front,rear",[(30,60000/1001),(30,30000/1001),(60,30000/1001),
                                        (30,25),(60,50),(15,60000/1001)])
def test_ten_minutes(front,rear):
    # Fractional rates and a 65 ppm oscillator difference must not accumulate
    # into frame-number drift.
    rear *= 1.000065
    times = [n/front for n in range(600*front)]
    frames = [(n/rear+.12,None) for n in range(int(rear*601))]
    window = limit(frames,cfg())
    pairs = list(match_frames(times,frames,120,window))
    assert all(i is not None for i,e in pairs)
    assert max(abs(e) for _,e in pairs)<=500/rear+.001
    if rear<front:
        assert len({i for i,_ in pairs})<len(times)
    assert pairs[-1][0]==round(times[-1]*rear)


@pytest.mark.parametrize("fps",[15,30,60])
def test_decoder_burst_does_not_shrink_window_or_project_into_future(fps):
    clock = MediaClock()
    arrival = [100+i*.0002 for i in range(15)]+[100+.0028+i/fps for i in range(1,8)]
    times = [clock.map(a,i/fps) for i,a in enumerate(arrival)]
    assert all(t<=a and a-t<.001 for t,a in zip(times,arrival))
    assert rate(times,max_fps=120)==fps
    assert limit([(t,None) for t in times],cfg())==pytest.approx(550/fps)


def test_jitter_and_reset():
    clock = MediaClock()
    aligned = []
    for n in range(800):
        pts = n/60
        # Bursts of 12 ms extra delivery delay.
        aligned.append(clock.map(5+pts+(.012 if n%3==1 else 0),pts))
    assert max(abs(t-5-i/60) for i,t in enumerate(aligned))<.0001
    assert rate(aligned)==60
    assert clock.map(20,0)==20
    assert clock.map(20.1,float("nan"))==20.1
    assert clock.map(20.2,None)==20.2
    assert lookahead(cfg(freed_delay=220,freed_port=5000))==pytest.approx(.31)
    assert limit([(1,None)],cfg())==40


def test_missing_and_repeated_are_explicit(tmp_path):
    ticks = [SimpleNamespace(sync_time=i/60,received=i/60+.08) for i in range(60)]
    rear = [(i/30+.12,b"data") for i in range(31) if i!=10]
    report = save_pair(tmp_path,ticks,20,rear,cfg())
    assert report["zed_fps"]==60 and report["canon_fps"]==30
    assert report["missing"]==1 and not report["event_matched"]
    assert report["frames"][20]["file"] is None
    assert report["reused"]>0
    assert report["unique_rear"]+report["reused"]==report["matched"]==59
    assert report["skew_p95_ms"]<=16.668


def test_unreal_packet_excludes_stale_video_and_selects_freed():
    jpg = io.BytesIO()
    Image.new("RGB",(1280,720),"blue").save(jpg,"JPEG")
    frames = [(1.12,jpg.getvalue())]
    sample = dict(camera_id=1,pan=0,tilt=3,roll=0,zoom=0,focus=1)
    hybrid = SimpleNamespace(cfg=cfg(freed_delay=80),snapshot=lambda:frames,
                             freed=SimpleNamespace(snapshot=lambda:[(1.08,sample)]))
    for t,valid in [(1,True),(1.1,False)]:
        raw = packet(9,t,b"front",hybrid)
        tag,m,a,b = struct.unpack("!4sIII",raw[:16])
        info = json.loads(raw[16:16+m])
        assert tag==b"ORB1" and len(raw)==16+m+a+b and bool(b)==valid
        assert bool(info["freed"])==valid
        if valid:
            assert info["freed"]["dt_ms"]==0
            assert Image.open(io.BytesIO(raw[-b:])).size==(640,360)
        else:
            assert "rear_stamp" not in info
