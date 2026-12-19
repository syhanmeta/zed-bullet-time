import argparse
import numpy as np
import pytest
from PIL import Image

from bt import object_layers as obj
from bt.mock_capture import generate
from bt.render_fusion import prepare


def test_robust_plane():
    y,x = np.indices((40,50))
    rays = np.stack((x/100,y/100,np.ones_like(x)),axis=2)
    want = 1/(rays@np.array([.1,-.2,.6]))
    noisy = want.copy()
    noisy[::4] = 6
    noisy[1::8] = 0
    p, info = obj.fit_plane(rays,noisy,want>0)
    np.testing.assert_allclose(p,want)
    assert info["inliers"] == 1250
    with pytest.raises(ValueError):
        obj.fit_plane(rays,noisy,want<0)


def test_casing():
    mesh = dict(positions=np.array([[0,0,0],[1,0,0],[0,1,0],[1,1,0]]),
                colors=np.ones((4,3)),indices=np.array([[0,1,2],[2,1,3]]))
    out = obj.panel_shell(mesh,.012)
    assert len(out["indices"]) == 12
    np.testing.assert_allclose(out["positions"][4:8,2],-.012)
    a,b,c = out["positions"][out["indices"]].transpose(1,0,2)
    assert (np.sum(np.cross(b-a,c-a)*((a+b+c)/3-[.5,.5,-.006]),axis=1)>0).all()
    with pytest.raises(ValueError):
        obj.panel_shell(mesh,-.01)


@pytest.fixture
def data(tmp_path):
    t = generate(tmp_path/"take",frames=3,width=128,height=80,noise=False)
    cam = t.cameras[0]
    y,x = np.indices((80,128))
    mask = (x>=20)&(x<60)&(y>=20)&(y<60)
    second = (x>=55)&(x<90)&(y>=20)&(y<60)
    z = np.where(mask,1.,np.where(second,1.1+.08*np.sin(x/6),2.))
    rgb = t.read_rgb(cam.id,1)
    t.write_frame(cam.id,1,rgb,z)
    mesh = obj.layer(cam,z,rgb,z>0)
    obj.write_mesh(tmp_path/"in.glb",mesh,dict(frame=1,cameras=1))
    for name,m in [("a",mask),("b",second)]:
        Image.fromarray(m).save(tmp_path/(name+".png"))
    parser = argparse.ArgumentParser()
    obj.register(parser.add_subparsers())
    return parser.parse_args(["object-layers","--take",str(tmp_path/"take"),
        "--mesh",str(tmp_path/"in.glb"),"--mask","plane",str(tmp_path/"a.png"),
        "--mask","surface",str(tmp_path/"b.png"),"--local-fill","--panel-mm","12",
        "--out",str(tmp_path/"objects")])


def test_independent_layers(data,tmp_path):
    scene = obj.reconstruct(data)
    report = obj.load(scene.with_suffix(".json"))
    assert report["reference_depth"]["after"]["nearer_15mm"] == 0
    assert report["objects"][0]["source"] == "ZED"
    assert [o["pixels"] for o in report["objects"]] == [1600,1200]
    curved = obj.read_source(data.out/"02_surface.glb")
    assert np.ptp(curved["positions"][:,2]) > .14
    m = prepare(data.take,scene,tmp_path/"render")
    assert [r["name"] for r in m["object_layers"]] == ["background","01_plane","02_surface"]
    (data.out/"02_surface.glb").write_bytes((data.out/"01_plane.glb").read_bytes())
    with pytest.raises(ValueError,match="disagree"):
        prepare(data.take,scene,tmp_path/"bad")


def test_sparse_depth(data):
    t = obj.Take.load(data.take)
    cam = t.cameras[0]
    z = t.read_depth_m(cam.id,1).copy()
    z[20:60,20:60] = 0
    t.write_frame(cam.id,1,t.read_rgb(cam.id,1),z)
    report = obj.load(obj.reconstruct(data).with_suffix(".json"))
    assert report["objects"][0]["source"] == "input mesh estimate"


def test_reject_duplicate(data):
    data.mask *= 2
    with pytest.raises(ValueError,match="hidden"):
        obj.reconstruct(data)


def test_clip_occluding_panel(data):
    t = obj.Take.load(data.take)
    cam = t.cameras[0]
    m = t.read_depth_m(cam.id,1).copy()
    m[28:31,28:31] = 2.
    t.write_frame(cam.id,1,t.read_rgb(cam.id,1),m)
    scene = obj.reconstruct(data)
    report = obj.load(scene.with_suffix(".json"))
    assert report["objects"][0]["clipped_faces"] > 0
    part = obj.read_source(data.out/"01_plane.glb")
    z,_ = obj.geometry_pass(part,cam.pose,cam)
    assert not ((z>0) & (z<m-.015)).any()
