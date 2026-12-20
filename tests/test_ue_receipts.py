import io
import json
import socket
import struct
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from bt.ue_live import Bridge,preview
from bt.ue_receipts import Receipts,ACK


def ack(seq,flags=1):
    return ACK.pack(b"ORA1",seq,flags)


def test_reordered_fragmented_and_invalid():
    r = Receipts(.1)
    for i in range(5):
        r.record(i,10+i*.05,10.11+i*.05)
    assert r.status(10.15)==dict(state="waiting")
    r.accept(ack(1)[:3],10.17)
    assert not r.history
    r.accept(ack(1)[3:]+ack(0),10.18)
    assert r.status(10.18)["total_ms"]==130
    r.accept(ack(4,3)+ack(4)+ack(1000),10.35)
    status = r.status(10.35)
    assert status["skipped"]==2 and status["sequence"]==4
    assert status["freed"] and status["rear"] and status["ack_ms"]==40
    assert r.status(11.2)["state"]=="stale"
    with pytest.raises(ValueError):
        r.accept(ack(2,2),11.3)


def test_stale_and_bounded():
    r = Receipts(0)
    for i in range(300):
        r.record(i,i,i+.05)
    assert len(r.sent)==256
    r.accept(ack(299),301)
    assert not r.history


@pytest.mark.parametrize("size",[(480,360),(360,640),(800,480)])
def test_aspect_fit(size):
    data = preview(Image.new("RGB",size,"red"))
    image = Image.open(io.BytesIO(data))
    assert image.size==(640,360)
    mask = np.asarray(image)[:,:,0]>125
    y,x = np.where(mask)
    assert (np.ptp(x)+1)/(np.ptp(y)+1)==pytest.approx(size[0]/size[1],abs=.01)
    assert mask[180,320]


def test_real_tcp_ack_and_reconnect():
    bridge = Bridge(port=0)
    address = bridge.server.getsockname()
    def wait(predicate):
        deadline = time.monotonic()+3
        while not predicate() and time.monotonic()<deadline:
            time.sleep(.005)
        assert predicate()
    try:
        for i in (7,8):
            with socket.create_connection(address,timeout=2) as client:
                wait(lambda:bridge.connected)
                assert bridge.receipts.status(time.monotonic())["state"]=="waiting"
                bridge.submit(SimpleNamespace(sync_time=time.monotonic(),rgb=[np.zeros((90,160,3),np.uint8)]),i)
                with client.makefile("rb") as stream:
                    magic,n,a,b = struct.unpack("!4sIII",stream.read(16))
                    assert magic==b"ORB1" and b==0
                    meta = json.loads(stream.read(n))
                    assert meta["sequence"]==i and meta["ack_version"]==1
                    assert len(stream.read(a))==a
                    client.sendall(ack(i,0))
                    wait(lambda:bool(bridge.receipts.history))
                    assert not bridge.receipts.status(time.monotonic())["rear"]
            wait(lambda:not bridge.connected)
    finally:
        bridge.close()
