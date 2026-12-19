import json
import socket
import time
from types import SimpleNamespace

import numpy as np
import pytest

from bt import rear_fusion as rf
from bt.canon import save_pair
from bt.freed import Receiver,decode
from bt.rear_calibration import inputs,calibrate,aligned_camera,project
from bt.render_fusion import prepare
from bt.rig_quality import load,check_prefix
from tools.mock_canon import make


def packet():
    raw = bytes([0xd1,7])
    for v in (-12*32768,4*32768,0,0,0,0,63000,42000):
        raw += v.to_bytes(3,"big",signed=True)
    raw += bytes(2)
    return raw+bytes([(64-sum(raw))%256])


def test_d1_receive_and_sync(tmp_path):
    with pytest.raises(ValueError):
        decode(packet()[:-1])
    receiver = Receiver("127.0.0.1",0,"127.0.0.1")
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as tx:
            for msg in [packet()[:-1]+bytes([packet()[-1]^1]),packet()]:
                tx.sendto(msg,receiver.sock.getsockname())
        for _ in range(30):
            if receiver.latest():
                break
            time.sleep(.01)
        sample = receiver.snapshot()
        assert len(sample)==1
        stamp,p = sample[0]
        assert (p["pan"],p["tilt"],p["zoom"])==(-12,4,63000)
        ticks = [SimpleNamespace(received=stamp+i*.2) for i in range(2)]
        cfg = dict(delay=100,tolerance=10,source="mock",x=0,y=0,z=-6,yaw=180)
        meta = save_pair(tmp_path,ticks,0,[(stamp+.1,b"a"),(stamp+.3,b"b")],cfg,sample)
        assert meta["frames"][0]["freed"]["camera_id"]==7
        assert "freed" not in meta["frames"][1]
    finally:
        receiver.close()


@pytest.fixture
def scene(tmp_path):
    root = tmp_path/"take"
    rear = make(root,240,136)
    data = inputs(root)
    pairs = np.asarray(load(root/"pairs.json"))
    return root,rear,data,pairs


def test_calibration_with_bad_landmarks(scene):
    root,rear,data,pairs = scene
    pairs[:4,2:] = 20
    pairs[4:,2:] = np.round(pairs[4:,2:])
    c = calibrate(data,pairs)
    assert c["inliers"]>=50 and c["mean_px"]<1.
    cam = aligned_camera(c,data)
    assert np.linalg.norm(cam.position-rear.position)<.08
    assert abs(cam.fx/rear.fx-1)<.03
    with pytest.raises(ValueError):
        calibrate(data,pairs[:9])
    with pytest.raises(ValueError):
        calibrate(data,np.tile(pairs[0],(12,1)))
    with pytest.raises(ValueError):
        aligned_camera(dict(c,reference="wrong"),data)


def test_freed_projection_and_rejection(scene):
    root,rear,data,pairs = scene
    c = calibrate(data,pairs)
    other = inputs(root,2)
    fd = other[4]["freed"]
    fd["pan"] = 10
    changed = aligned_camera(c,other)
    local = rear.pose[:3,:3].T@changed.pose[:3,2]
    assert np.degrees(np.arctan2(local[0],local[2]))==pytest.approx(10,abs=.001)
    fd["zoom"] = 234
    with pytest.raises(ValueError,match="zoom"):
        aligned_camera(c,other)
    del other[4]["freed"]
    with pytest.raises(ValueError,match="FreeD"):
        aligned_camera(c,other)


def test_correction_and_measured_mesh_protection(scene,tmp_path):
    root,rear,data,pairs = scene
    truth = np.load(root/"truth.npy")
    c = calibrate(data,pairs)
    corrected,stats = rf.correct_depth(truth*.72,rear,c)
    assert stats["median_relative_after"]<.02
    assert np.median(abs(corrected[truth>0]-truth[truth>0]))<.1
    result = rf.combine(data,c,truth*.72,tmp_path)
    assert result["rear_coverage_after"]>result["rear_coverage_before"]
    assert result["front_after"]["nearer_15mm"]<=result["front_before"]["nearer_15mm"]
    base = rf.read_source(tmp_path/"front.glb")
    check_prefix(rf.read_source(tmp_path/"combined.glb"),base)
    m = prepare(root,tmp_path/"combined.glb",tmp_path/"render")
    assert [a["name"] for a in m["object_layers"]]==["front","rear"]
    assert m["plan"][-1]["yaw_deg"]==pytest.approx(120,abs=.01)
    with pytest.raises(ValueError,match="landmarks"):
        rf.correct_depth(truth*0,rear,c)


def test_failed_inference_leaves_no_result(scene,tmp_path,monkeypatch):
    root,rear,data,pairs = scene
    args = SimpleNamespace(take=root,out=tmp_path/"run",freeze=None,pairs=root/"pairs.json",calibration=None)
    def fail(*args):
        raise RuntimeError("offline")
    monkeypatch.setattr(rf,"estimate",fail)
    with pytest.raises(RuntimeError,match="offline"):
        rf.main(args)
    assert not args.out.exists()
    args.out.mkdir()
    prior = args.out/"combined.glb"
    prior.write_bytes(b"prior")
    with pytest.raises(ValueError,match="new output"):
        rf.main(args)
    assert prior.read_bytes()==b"prior"
    sync = load(root/"canon/sync.json")
    sync["frames"][1]["skew_ms"] = 105
    (root/"canon/sync.json").write_text(json.dumps(sync))
    with pytest.raises(ValueError,match="synchronized"):
        inputs(root)


def test_picker_load_pairs_and_launch(scene,monkeypatch,tmp_path, tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.control import Console
    from bt import rear_picker
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    try:
        path,_,_,_ = scene
        app = Console(root,tmp_path)
        app.refresh("take")
        calls = []
        app.start = lambda argv,done:calls.append(argv)
        monkeypatch.setattr(rear_picker.filedialog,"askopenfilename",lambda **kw:str(path/"pairs.json"))
        app.freeze.set("")
        app.process("rear-fusion")
        win = root.grab_current()
        def walk(w):
            for child in w.winfo_children():
                yield child
                yield from walk(child)
        buttons = {b["text"]:b for b in walk(win) if isinstance(b,tk.Button)}
        buttons["보정 불러오기"].invoke()
        buttons["오차 확인"].invoke()
        buttons["후면 통합 시작"].invoke()
        [args] = calls
        assert args[0]=="rear-fusion" and args[args.index("--freeze")+1]=="1"
        from pathlib import Path
        assert load(Path(args[args.index("--calibration")+1]))["mean_px"]<.01
    finally:
        root.destroy()


def test_d1_reject_unconfigured_peer():
    rx = Receiver("127.0.0.2",0,"127.0.0.1")
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as tx:
            tx.sendto(packet(),rx.sock.getsockname())
        time.sleep(.04)
        assert rx.latest() is None
    finally:
        rx.close()
