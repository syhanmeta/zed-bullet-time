"""No test reads a physical input."""
from urllib import request,error
import struct
import time
import subprocess
import shutil

import pytest

from bt.concert import Room
from bt.concert_live import LiveStage
from bt.live_sound import LiveSound,BLOCK,PERIOD
from bt.mock_capture import generate


def test_demo_timer_jitter(monkeypatch):
    from types import SimpleNamespace
    from bt import live_sound
    ticks = iter([0.,0.,0.,.0799,.0799,.241,.241])
    monkeypatch.setattr(live_sound,"time",SimpleNamespace(monotonic=lambda:next(ticks)))
    sound = LiveSound.__new__(LiveSound)
    sound.origin,sound.proc = 0.,None
    stamps = []
    sound.stop = SimpleNamespace(is_set=lambda:len(stamps)>=3,wait=lambda _:False)
    sound.cv = live_sound.threading.Condition()
    sound.publish = lambda stamp,data:stamps.append(stamp)
    sound.run()
    assert stamps==pytest.approx([0.,PERIOD,2*PERIOD])


def test_stream_shared_clock_and_shutdown(tmp_path):
    take = generate(tmp_path/"scan",frames=2,width=120,height=68)
    stage = LiveStage(take.cameras,take.pivot,"rehearsal")
    stage.sound = sound = LiveSound(stage.started,offset_ms=50)
    stage.stage["pcmRate"] = 24000
    room = Room(None,"Music",live=stage)
    try:
        assert room.start==stage.started
        def read(seq):
            with request.urlopen(room.url+"sound/"+str(seq),timeout=3) as response:
                return response.read()
        first = read(0) or read(0)
        assert len(first)==12+2*BLOCK and any(first[12:])
        seq,stamp = struct.unpack_from("<Id",first)
        second = read(seq)
        assert read(seq)==second
        assert struct.unpack_from("<Id",second)[1]==pytest.approx(stamp+PERIOD)
        assert stamp%PERIOD==pytest.approx(.05)
        with pytest.raises(error.HTTPError) as exc:
            read("../bad")
        exc.value.close()
    finally:
        room.close()
    assert not sound.thread.is_alive() and not sound.blocks


def test_ffmpeg_pipe_and_loss(monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    launch = subprocess.Popen
    def generated(cmd,**kwargs):
        assert cmd[cmd.index("-i")+1]=="audio=Test input"
        return launch(["ffmpeg","-loglevel","error","-re","-f","lavfi","-i",
                       "sine=frequency=440:duration=0.48",*cmd[cmd.index("-ac"):]],**kwargs)
    monkeypatch.setattr(subprocess,"Popen",generated)
    sound = LiveSound(time.monotonic(),"Test input")
    try:
        first = sound.after(0) or sound.after(0)
        assert len(first)==12+2*BLOCK and any(first[12:])
        sound.thread.join(3)
        with pytest.raises(OSError):
            sound.after(1)
    finally:
        sound.close()
    assert sound.proc.stdout.closed and sound.proc.returncode==0
