import io
import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from bt.ue_lens import Projection, extrinsics, load_profiles, rectification
from bt.ue_live import packet
from bt.rig_plan import DEFAULTS, views
from bt.export_unreal import camera_to_ue

PROFILE = dict(size=[640,360],camera_id=7,zoom=100,focus=10,f=[500,500],c=[319.5,179.5],
               coeff=[0,0,0,0,0],rms=.25,nodal_mm=[0,0,100])
FD = dict(camera_id=7,zoom=100,focus=10,pan=0,tilt=0,roll=0)


@pytest.mark.parametrize("pan,tilt,bias",[(0,0,0),(47,10,2),(-115,-20,-1),(160,68,.4)])
def test_world_pose_matches_planner(pan,tilt,bias):
    cfg = dict(DEFAULTS,x=.8,y=.67,z=-6.5,yaw=155,pan=pan,tilt=tilt,tilt_bias=bias)
    pose = extrinsics(cfg,dict(FD,pan=pan,tilt=tilt),PROFILE)
    rear = views(cfg,lens=PROFILE)[1]
    expected = np.eye(4)
    expected[:3,:3] = rear.axes.T
    expected[:3,3] = rear.center
    assert camera_to_ue(expected)==pose


def test_identity_projection_and_optical_axis():
    projection = Projection(PROFILE)
    pixels = np.random.default_rng(2026).integers(0,256,(360,640,3),np.uint8)
    im = Image.fromarray(pixels)
    out,pose,state = projection.apply(im,FD,DEFAULTS)
    assert state=="ready" and pose["location"]==[0,-590,0]
    assert pose["hfov"]==pytest.approx(np.degrees(2*np.arctan(320/500)))
    np.testing.assert_allclose(np.asarray(out),pixels,atol=1)
    mesh = projection.mesh
    projection.apply(im,dict(FD,pan=3),DEFAULTS)
    assert mesh is projection.mesh


@pytest.mark.parametrize("patch", [dict(camera_id=2),dict(focus=20),dict(zoom=99),dict(roll=12),
                                    dict(pan=float("nan")),dict(tilt=-66)])
def test_invalid_data_falls_back_to_unmodified_image(patch):
    projection = Projection(PROFILE)
    im = Image.new("RGB",(640,360))
    assert projection.apply(im,FD,DEFAULTS)[2]=="ready"
    out,pose,state = projection.apply(im,dict(FD,**patch),DEFAULTS)
    assert out is im and pose is None and state!="ready"
    assert projection.apply(im,None,DEFAULTS)[2]=="no_pose"
    assert projection.apply(im.resize((320,180)),FD,DEFAULTS)[2]=="lens_mismatch"


def test_lens_interpolation_and_profile_validation(tmp_path):
    path = tmp_path/"lens.json"
    row = dict(PROFILE,zoom=300,f=[900,900],c=[325,175],coeff=[.08,0,0,0,0])
    path.write_text(json.dumps(dict(profiles=[PROFILE,row])))
    proj = Projection(load_profiles([path]))
    im = Image.new("RGB",(640,360))
    out,pose,state = proj.apply(im,dict(FD,zoom=200),DEFAULTS)
    assert state=="ready" and pose["hfov"]<rectification(PROFILE)[1]
    assert proj.lens["f"]==[700.,700.]
    assert out.size==(640,360)
    with pytest.raises(ValueError):
        load_profiles([path,path])
    path.write_text("[]")
    with pytest.raises(ValueError):
        load_profiles([path])


def test_packet_sends_no_paths_or_secrets():
    buf = io.BytesIO()
    Image.new("RGB",(640,360),"red").save(buf,"JPEG")
    hybrid = SimpleNamespace(cfg=dict(DEFAULTS,delay=0,tolerance=40,password="private",
                                      ue_lens_paths=["private.json"]),
                             snapshot=lambda:[(1,buf.getvalue())],
                             freed=SimpleNamespace(snapshot=lambda:[(1,FD)]))
    data = packet(10,1,b"front",hybrid,Projection(PROFILE))
    assert b"private" not in data
    _,n,_,_ = struct.unpack("!4sIII",data[:16])
    header = json.loads(data[16:16+n])
    assert header["lens_state"]=="ready"
    assert header["camera"]["rotation"]["yaw"]==90
