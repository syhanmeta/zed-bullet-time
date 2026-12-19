"""Isolation, tracking loss and UE viewport spatial sound."""
import array
import struct

import numpy as np
import pytest

from bt.concert import scan
from bt.concert_live import LiveStage
from bt.mock_capture import generate
from bt.performer import isolate
from unreal.concert_audio import gains,stereo


def test_isolation_drops_room_and_no_track():
    body = {"id":2,"keypoints":[[0,0,-3],[.1,0,-3],[.2,0,-3]]}
    pivot = np.array([0,0,-3])
    near = struct.pack("<hhhBBBB",120,0,0,250,120,60,5)
    wall = struct.pack("<hhhBBBB",120,0,-800,250,120,60,5)
    assert isolate(near+wall,[body],pivot,[(0,1),(1,2)])==near
    assert not isolate(near,[],pivot,[])
    assert not isolate(near,[dict(body,id=-1)],pivot,[])
    assert not isolate(near,[dict(body,confidence=[100,0,100])],pivot,[])


def test_only_people_on_wire_and_scan(tmp_path):
    import time
    take = generate(tmp_path/"source",frames=3,cameras=1,width=180,height=102,noise=False)
    out = tmp_path/"scan"
    scan(take.root,out,people=True)
    data = (out/"0.bin").read_bytes()
    assert 0<len(data)<180*102*10//3
    stage = LiveStage(take.cameras,take.pivot,"rehearsal",people=True,bones=take.body_info["bones"])
    for seq,bodies in enumerate([take.read_bodies(0),[]]):
        stage.publish([take.read_rgb("cam0",0)],[take.read_depth_m("cam0",0)],bodies,time.monotonic())
        raw = stage.after(seq)
        n, = struct.unpack_from("!I",raw)
        assert raw[4+n:]==(data if bodies else b"")
    stage.close()


def test_spatial_routing_and_distance():
    eye = (0,0,0)
    right = (0,1,0)
    a = gains(eye,right,(0,300,0))
    b = gains(eye,right,(0,-300,0))
    assert a==(0.,1.) and b==(1.,0.)
    assert gains(eye,right,(0,600,0))==(0.,.5)
    assert gains(eye,right,(300,0,0))==pytest.approx([.5**.5]*2)
    mono = array.array("h",[12000]*100)
    output = array.array("h",stereo(mono.tobytes(),a,b))
    assert len(output)==200 and output[0]<output[1]
    assert list(output[-2:])==[12000,0]
