"""Concert soundtrack alignment and Unreal package regression tests."""
import io
import shutil
from urllib.request import urlopen
import wave

import numpy as np
import pytest

from bt.concert import scan,Room
from bt.concert_sound import pcm,prepare,theme
from bt.concert_ue import package
from bt.mock_capture import generate


def samples(data):
    with wave.open(io.BytesIO(data),"rb") as w:
        assert w.getframerate()==48000 and w.getnchannels()==2
        return np.frombuffer(w.readframes(w.getnframes()),"<i2").reshape(-1,2)


def test_demo_theme_and_isolation():
    room = Room(None,"Demo")
    try:
        with urlopen(room.url+"music.wav",timeout=5) as f:
            assert f.headers.get_content_type()=="audio/wav"
            data = f.read()
        assert data==theme()
        with wave.open(io.BytesIO(data),"rb") as w:
            assert w.getnframes()==w.getframerate()*24
            assert np.std(np.frombuffer(w.readframes(12000),"<i2"))>100
    finally:
        room.close()


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="ffmpeg unavailable")
def test_padding_offset_and_trim(tmp_path):
    song = tmp_path/"private.wav"
    song.write_bytes(pcm(np.r_[np.ones(4800)*.2,np.ones(4800)*.6],48000))
    delayed = samples(prepare(song,.4,100))
    assert len(delayed)==19200
    assert not delayed[:4800].any() and not delayed[14400:].any()
    assert np.all(delayed[4800:14400]>0)
    early = samples(prepare(song,.05,-100))
    assert len(early)==2400 and np.array_equal(early,delayed[9600:12000])
    for duration,offset in [(0,0),(1,1000),(601,0),(.2,-500)]:
        with pytest.raises(ValueError):
            prepare(song,duration,offset)


def test_ue_at_normal_speed(tmp_path):
    root = tmp_path/"take"
    stage = tmp_path/"stage"
    generate(root,frames=9,cameras=1,width=120,height=68)
    scan(root,stage)
    music = tmp_path/"sound.wav"
    music.write_bytes(pcm(np.zeros(14400),48000))
    out = tmp_path/"package"
    m = package(root,stage,out,"follow","0",music)
    assert len(m["plan"])==9 and len(m["frames"])==5
    assert m["fps"]==30
    assert [p["capture_frame"] for p in m["plan"]]==[0,0,2,2,4,4,6,6,8]
    assert (out/"music.wav").read_bytes()==music.read_bytes()
    assert all((out/f).is_file() for f in ["import_concert.py","import_bullet_time.py"])
    assert (out/"frames/frame_000008.glb").exists()
    assert m["plan"][0]["camera"]!=m["plan"][-1]["camera"]
    with pytest.raises(ValueError):
        package(root,stage,tmp_path/"invalid","follow","404")
    music.write_bytes(theme())
    with pytest.raises(ValueError):
        package(root,stage,tmp_path/"wrong",music=music)
    assert not (tmp_path/"wrong").exists()
    quiet = package(root,stage,tmp_path/"silent","front")
    assert quiet["music"] is None and quiet["plan"][0]["camera"]==quiet["plan"][-1]["camera"]
