"""Local D1 input and zoom-specific rear reconstruction. No physical camera."""
import json
import socket
import time

import numpy as np
import pytest

from bt.freed import stable_pose
from bt.lens import resolve,warp,undistort
from bt.rear_calibration import inputs,calibrate,aligned_camera
from tools.mock_canon import make


def test_stable_window():
    reading = dict(camera_id=7,zoom=0,focus=40,pan=11.33,tilt=-2.15,roll=0)
    samples = [(i/20,dict(reading,pan=11.33+.01*(-1)**i)) for i in range(19)]
    assert stable_pose(samples,0,.91)["pan"]==pytest.approx(11.33,abs=.011)
    assert stable_pose(samples,.5,.91) is None
    assert stable_pose(samples,0,1.2) is None
    assert stable_pose(samples[:10]+samples[-3:],0,.91) is None
    for k,v in (("pan",12),("zoom",1),("focus",50),("roll",1.1),("camera_id",6)):
        assert not stable_pose(samples[:-1]+[(.9,dict(reading,**{k:v}))],0,.91)


def test_capture_ui_local_udp(tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.canon_ui import alignment
    from bt.canon import validate
    from bt.canon_preflight import example
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1",0))
        port = probe.getsockname()[1]
    config = dict(validate(example()),host="127.0.0.1",freed_port=port)
    fields = {k:tk.StringVar(root,str(v)) for k,v in config.items()}
    rows = [[tk.StringVar(root,"") for _ in range(5)] for i in range(4)]
    def send(zoom,pan):
        raw = bytes([0xd1,7])
        for v in (pan*32768,-2*32768,0,0,0,0,zoom,100):
            raw += v.to_bytes(3,"big",signed=True)
        raw += bytes(2)
        tx.sendto(raw+bytes([(64-sum(raw))%256]),("127.0.0.1",port))
        root.update()
        time.sleep(.035)
    try:
        alignment(root,fields,rows)
        body = root.grab_current().winfo_children()[0]
        table = body.winfo_children()[3]
        buttons = [w for w in table.winfo_children() if isinstance(w,tk.Button)]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as tx:
            buttons[0].invoke()
            for i in range(22):
                send(40,i%2)
            assert rows[0][3].get()==""
            for i in range(30):
                send(40,12)
            assert float(rows[0][3].get())==12 and float(rows[0][4].get())==-2
            buttons[1].invoke()
            for i in range(30):
                send(41,15)
            assert not rows[1][3].get() and buttons[1]["text"]=="각도 받기"
            buttons[2].invoke()
            buttons[2].invoke()
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1",port))
    finally:
        root.destroy()


@pytest.fixture
def scene(tmp_path):
    path = tmp_path/"take"
    cam = make(path,240,136)
    meta = path/"canon/sync.json"
    info = json.loads(meta.read_text())
    for row in info["frames"]:
        row["freed"].update(focus=111,zoom=200 if row["frame"]==2 else 100)
    meta.write_text(json.dumps(info))
    a = dict(size=[240,136],camera_id=1,zoom=100,focus=111,f=[cam.fx,cam.fy],c=[cam.cx,cam.cy],
             coeff=[-.08,.011,.002,0,0],rms=.3,nodal_mm=[0,0,50])
    b = dict(a,zoom=500,f=[cam.fx*1.4,cam.fy*1.4],c=[cam.cx+4,cam.cy-2],
             coeff=[0,.015,.002,0,0],nodal_mm=[4,0,90])
    return path,a,b


def test_zoom_guards(scene):
    path,a,b = scene
    data = inputs(path,2)
    for changed in [dict(zoom=100),dict(zoom=150),dict(focus=112),dict(camera_id=2),
                    dict(coeff=[-9,0,0,0,0]),dict(size=[640,360]),dict(rms=2)]:
        with pytest.raises(ValueError):
            resolve({"profiles":[a,dict(b,**changed)]},data)
    data[4]["freed"]["zoom"]=501
    with pytest.raises(ValueError,match="range"):
        resolve({"profiles":[a,b]},data)


def test_zoom_pose_and_distortion(scene,tmp_path):
    from bt import rear_fusion
    path,a,b = scene
    ref = inputs(path)
    profile = dict(profiles=[b,a])
    assert resolve(profile,ref)==a
    pairs = np.asarray(json.loads((path/"pairs.json").read_text()))
    pairs[:,2:] = warp(pairs[:,2:],a)
    cal = calibrate(ref,pairs,profile)
    first = aligned_camera(cal,ref)
    data = inputs(path,2)
    data[4]["freed"]["pan"]=7
    lens = resolve(profile,data)
    assert lens["bracket"]==[100,500] and lens["weight"]==.25
    assert lens["coeff"][0]==pytest.approx(-.06)
    assert lens["nodal_mm"]==[1,0,60]
    grid = np.array([[14.,4.],[210.,58.],[90.,77.]])
    np.testing.assert_allclose(undistort(warp(grid,lens),lens),grid,atol=.002)
    cam = aligned_camera(cal,data)
    assert cam.fx==pytest.approx(first.fx*1.1)
    assert cam.cx==pytest.approx(first.cx+1)
    np.testing.assert_allclose(first.position-first.pose[:3,2]*.05,
                               cam.position-cam.pose[:3,:3]@np.array([.001,0,.06]))
    data[4]["freed"]["pan"]=0
    report = rear_fusion.combine(data,cal,np.load(path/"truth.npy"),tmp_path)
    assert report["active_lens"]==lens
    assert (tmp_path/"combined.glb").stat().st_size>1000


def test_cli_zoom_reuse_and_output(scene,tmp_path,monkeypatch):
    from bt.__main__ import main
    from bt import rear_fusion
    from bt.lens import rectify
    path,a,b = scene
    pairs = np.asarray(json.loads((path/"pairs.json").read_text()))
    pairs[:,2:] = warp(pairs[:,2:],a)
    for name,value in (("a",a),("b",b),("marks",pairs.tolist())):
        (tmp_path/name).write_text(json.dumps(value))
    received = []
    def estimate(rgb,cam,out):
        received.append((rgb,cam.fx))
        return np.load(path/"truth.npy")
    monkeypatch.setattr(rear_fusion,"estimate",estimate)
    command = ["rear-fusion","--take",str(path)]
    assert not main(command+["--out",str(tmp_path/"first"),"--pairs",str(tmp_path/"marks"),
                             "--lens",str(tmp_path/"a"),str(tmp_path/"b")])
    assert not main(command+["--out",str(tmp_path/"next"),"--freeze","2",
                             "--calibration",str(tmp_path/"first/calibration.json")])
    effective = json.loads((tmp_path/"next/active_lens.json").read_text())
    assert effective["weight"]==.25 and effective["zoom"]==200
    assert received[-1][1]==pytest.approx(a["f"][0]*1.1)
    np.testing.assert_array_equal(received[-1][0],rectify(inputs(path,2)[3],effective)[0])
