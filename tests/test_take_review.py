from dataclasses import replace
import json
import threading
import time

from PIL import Image
import pytest

from bt.bundle import Take
from bt.camera_profiles import DUAL, recorded
from bt.dual_replay import pair
from bt.rear_calibration import inputs
from bt.take_review import metadata,scan,nearest,read_rear,export
from tools.mock_canon import make


@pytest.fixture
def scene(tmp_path):
    path = tmp_path/"demo"
    make(path,w=192,h=108)
    take = Take.load(path)
    return take,metadata(take)


@pytest.mark.parametrize("patch,status",[
    ({"file":"../000001.jpg"},"index"),({"skew_ms":41},"time"),
    ({"skew_ms":float("nan")},"index"),({"frame":0},"index"),({"file":None},"missing"),
    ({"file":"123456.jpg"},"file")])
def test_consistent_rejection(scene,patch,status):
    take,info = scene
    info["frames"][1].update(patch)
    (take.root/"canon/sync.json").write_text(json.dumps(info))
    assert read_rear(take,info,1)==(None,status)
    assert DUAL not in recorded(take,1)
    with pytest.raises(ValueError):
        inputs(take.root,1)
    image = pair(take,1,info["frames"],True,info["tolerance_ms"])
    assert image.getpixel((680,200))==(12,16,24)


def test_jpeg_corruption_and_depth(scene):
    take,info = scene
    (take.root/"canon/000001.jpg").write_bytes(b"broken")
    assert DUAL not in recorded(take,1)
    path = take.frame_path(take.cameras[0].id,0,"depth")
    Image.new("L",(192,108),255).save(path)
    invalid = scan(take,info)
    assert invalid[0].front=="depth"
    assert invalid[1].rear=="decode"
    assert nearest(invalid,1,take.fps,True)==2
    Image.new("I;16",(192,108)).save(path)
    assert scan(take,info)[0].front=="empty"


def test_clock_and_reuse(scene,tmp_path):
    take,info = scene
    info["frames"][1]["file"]=None
    info["frames"][2]["file"]=info["frames"][0]["file"]
    for r,t in zip(info["frames"],[0,650,710]):
        r["elapsed_ms"] = t
    rows = scan(take,info)
    assert rows[2].reused
    assert nearest(rows,1,30,True)==2
    rows[2] = replace(rows[2],freed=False)
    assert nearest(rows,1,30,True,True) is None
    report = tmp_path/"quality.csv"
    export(report,rows)
    assert len(report.read_text(encoding="utf-8-sig").splitlines())==4
    flag = threading.Event()
    flag.set()
    assert scan(take,info,flag) is None


def test_saved_precision_and_missing_metadata(scene):
    take,info = scene
    info["tolerance_ms"] = 9.1758425
    info["frames"][1]["skew_ms"] = 9.176
    assert read_rear(take,info,1)[1]=="ok"
    info["frames"][1]["skew_ms"] = 9.177
    assert read_rear(take,info,1)[1]=="time"
    (take.root/"canon/sync.json").write_text("{")
    assert metadata(take)=={}
    assert all(r.rear=="index" for r in scan(take,{}))
    assert all(r.usable() and not r.usable(True) for r in scan(take,None))


def test_replay_clock_and_mount():
    from bt.ue_review import playback_index,valid_mount,lens_inputs
    assert [playback_index([0,18,155,201],1,t) for t in (0,.136,.137,.5)]==[1,1,2,3]
    cfg = dict(x=1,y=0,z=-3,yaw=180)
    assert not valid_mount(cfg)
    assert valid_mount(dict(cfg,tilt_bias=1.5))
    assert not valid_mount(dict(cfg,tilt_bias=float('nan')))
    fd = dict(camera_id=1,zoom=20,focus=11,pan=0,tilt=0,roll=0)
    assert lens_inputs(dict(fd,unrelated=4))==fd
    assert not lens_inputs(dict(fd,pan=float('nan')))


def test_review_ack_for_current_frame_only(scene):
    import socket,struct
    from bt.ue_review import Replay
    from bt.ue_receipts import ACK
    take,info = scene
    info["frames"][1]["file"] = None
    sender = Replay(take,info,port=0)
    try:
        with socket.create_connection(sender.server.getsockname(),timeout=2) as client:
            stream = client.makefile("rb")
            def draw(index,rear):
                deadline = time.monotonic()+2
                while not sender.connected and time.monotonic()<deadline:
                    time.sleep(.005)
                sender.show(index)
                assert "확인" not in sender.status()
                magic,n,a,b = struct.unpack("!4sIII",stream.read(16))
                meta = json.loads(stream.read(n))
                assert magic==b"ORB1" and meta["frame"]==index and meta["source"]=="review"
                assert a>0 and bool(b)==rear and len(stream.read(a+b))==a+b
                client.sendall(ACK.pack(b"ORA1",meta["sequence"],int(rear)))
                while "확인" not in sender.status() and time.monotonic()<deadline:
                    time.sleep(.005)
                assert "#%d"%index in sender.status()
                assert ("전후면" in sender.status())==rear
            draw(2,True)
            draw(1,False)
            draw(0,True)
            stream.close()
    finally:
        sender.close()
    assert not sender.thread.is_alive()


def test_frame_selection_does_not_rewrite_recording(tk_cleanup,scene):
    tk = pytest.importorskip("tkinter")
    from bt.control import Console
    take,info = scene
    info["frames"][1]["file"]=None
    path = take.root/"canon/sync.json"
    path.write_text(json.dumps(info))
    original = path.read_bytes()
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    try:
        app = Console(root,take.root.parent)
        app.refresh("demo")
        app.ui.seek(1)
        q = app.ui.review()
        deadline = time.monotonic()+5
        while q.timer is not None and time.monotonic()<deadline:
            root.update()
            time.sleep(.02)
        assert q.rows and str(q.pin["state"])=="disabled"
        q.toggle_play()
        assert q.play_timer is not None
        q.seek(1)
        assert q.play_timer is None
        q.jump()
        assert q.current!=1
        q.apply()
        assert app.freeze.get()==str(q.current)
        assert path.read_bytes()==original
    finally:
        root.destroy()
