from types import SimpleNamespace
import numpy as np
import pytest

from bt.bundle import CameraInfo
from bt.virtual_rig import geometry_pass, consensus, rig_plan, compare


def camera():
    return CameraInfo("cam0", 9, 9, 4, 4, 4, 4, np.eye(4).tolist())


def test_rig_layout():
    take = SimpleNamespace(cameras=[camera()],pivot=[0,0,2])
    shots = rig_plan(take,22,30)
    assert [s["yaw_deg"] for s in shots] == [-30,-25,-20,-15,-10,-5,5,10,15,20,25,30]
    assert len({tuple(np.array(s["world_from_cam"])[:3,3]) for s in shots}) == 12
    for s in shots:
        pose = np.array(s["world_from_cam"])
        np.testing.assert_allclose(pose[:3,3]+2*pose[:3,2],take.pivot,atol=1e-6)
    with pytest.raises(ValueError):
        rig_plan(take,0,90)


def test_depth_and_world_normal_nearest_surface():
    points = np.array([[-1,-1,1],[-1,1,1],[1,-1,1]],dtype=float)
    mesh = dict(positions=np.vstack((points*2,points)),indices=np.array([[0,1,2],[3,4,5]]))
    z,n = geometry_pass(mesh,np.eye(4),camera())
    assert z[2,2] == 1 and z[7,7] == 0
    np.testing.assert_allclose(n[2,2],[0,0,-1])
    mesh["indices"] = mesh["indices"][:,::-1]
    assert not geometry_pass(mesh,np.eye(4),camera())[0].any()


def test_consensus_rejects_observed_free_space_and_disagreement():
    def view(distance):
        return dict(mask=np.ones((9,9),bool),pose=np.eye(4),ref=np.zeros((9,9)),
                    depth=np.full((9,9),distance),rgb=np.full((9,9,3),50,np.uint8))
    a,b,base = view(1.),view(1.01),view(0.)
    b["mask"][1,1] = False
    b["depth"][2,2] = 1.5
    b["rgb"][3,3] = 255
    base["ref"][4,4] = 2.
    a["mask"][5,5] = False
    depth,_ = consensus([a,b],0,camera(),base)
    assert np.all(depth.diagonal()[1:6]==0)
    assert depth[6,6] == 1
    assert not consensus([a],0,camera(),base)[0].any()


def test_refuse_unmatched_render_pair(tmp_path):
    for i in range(2):
        d = tmp_path/str(i)
        d.mkdir()
        (d/"manifest.json").write_text('{"camera": %d}'%i)
    with pytest.raises(ValueError,match="mismatched"):
        compare(tmp_path,"0","1","report")


def test_two_round_chain(tmp_path,monkeypatch):
    from bt import virtual_rig as rig
    args = SimpleNamespace(take=tmp_path,mesh=tmp_path/"input.glb",out=tmp_path/"run",
                           sweep=True,arc=30,expand_to=45)
    recorded, sweeps = [], []
    monkeypatch.setattr(rig.Take,"load",lambda path: SimpleNamespace(cameras=["cam0"]))
    monkeypatch.setattr(rig,"generate_views",lambda *a: None)
    monkeypatch.setattr(rig,"compare",lambda *a: None)
    monkeypatch.setattr(rig,"expansion_report",lambda *a: None)
    monkeypatch.setattr(rig,"render",lambda a,mesh,out: recorded.append((mesh,a.arc)))
    monkeypatch.setattr(rig,"reconstruct",lambda a,m: a.out/"rig.glb")
    monkeypatch.setattr(rig.render_fusion,"main",lambda a:sweeps.append((a.mesh,a.degrees)))
    rig.expand(args)
    first, second = args.out/"inner/rig.glb", args.out/"rig.glb"
    assert recorded == [(args.mesh,30),(first,30),(first,45),(second,45)]
    assert sweeps == [(first,45),(second,45),(args.mesh,45)]
    assert args.arc == 30 and args.sweep


def test_expansion_blocks_geometry_changes(tmp_path,monkeypatch):
    import json
    from bt import virtual_rig as rig
    for stage in ("sweep_original","sweep_before","sweep_after"):
        folder = tmp_path/stage
        folder.mkdir()
        (folder/"manifest.json").write_text(json.dumps(dict(camera={},plan=[])))
    monkeypatch.setattr(rig,"read_source",lambda f:dict(colors=np.array([int(f.parent.name=="sweep_after")])))
    with pytest.raises(ValueError,match="source mesh changed"):
        rig.expansion_report(tmp_path)
