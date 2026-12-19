from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from bt import rig_quality as q
from bt.gltf import write_glb


def test_islands():
    tri = np.array([[0,1,2],[4,5,6],[2,3,4],[10,11,12],[12,13,14]])
    assert q.islands(tri,3).tolist() == [False,False,False,True,True]
    assert q.islands(tri[::-1],3).tolist() == [True,True,False,False,False]


def test_adaptive():
    rows = [dict(yaw=i,error=.1 if i>0 else 0.) for i in [-45,-30,-15,15,30,45]]
    angles = q.choose_angles(rows,1)
    assert len(angles)==6 and 0<min(angles)<max(angles)<=45
    assert angles != q.choose_angles(rows,2)
    assert q.choose_angles([dict(row,error=0) for row in rows],1)==[]


def report(**kw):
    row = dict(before=.85,after=.90,lost=.0005,rgb_mae=.09)
    row.update(kw)
    return dict(row,frames=[row])


@pytest.mark.parametrize("change",[dict(after=.849),dict(rgb_mae=1.6),
                         dict(lost=.006),dict(after=float("nan")),dict(after=.8501)])
def test_guard(change):
    assert q.rejection(report()) is None
    assert q.rejection(report(**change))


def test_rollback_after_accepted(tmp_path,monkeypatch):
    mesh=dict(positions=np.eye(3), colors=np.eye(3),indices=np.array([[0,1,2]]))
    root = tmp_path/"rig"
    (root/"before").mkdir(parents=True)
    write_glb(root/"before/Fused.glb",[mesh])
    q.write_mesh(root/"rig.glb",mesh,dict(version=0))
    def prepare(args,root,dest,locked,i):
        dest.mkdir()
        return i
    def candidate(args,root,dest,i,locked):
        q.write_mesh(dest/"rig.glb",mesh,dict(version=i))
        return report(lost=.0001 if i==1 else .04)
    monkeypatch.setattr(q,"prepare",prepare)
    monkeypatch.setattr(q,"candidate",candidate)
    out = tmp_path/"result"
    best = q.refine(SimpleNamespace(),root,out,3)
    assert q.load(best.with_suffix(".json"))["version"]==1
    assert len(q.load(out/"quality.json")["passes"])==2
    assert not (out/"pass_3").exists()
    assert q.load(root/"rig.json")["version"]==0


def test_flicker(tmp_path):
    a,b = tmp_path/"a",tmp_path/"b"
    for folder in (a,b):
        (folder/"png").mkdir(parents=True)
        for i in [0,1]:
            c = 50 if folder==b and i else 0
            Image.new("RGBA",(8,8),(c,c,c,255)).save(folder/("png/Fusion.%04d.png"%i))
    assert q.motion_check(a,b,[{},{}])["changed_fraction"]==1
    assert q.motion_check(a,a,[{},{}])["changed_fraction"]==0


def test_geometry_ids():
    cam=SimpleNamespace(width=9,height=9,fx=4,fy=4,cx=4,cy=4)
    xyz=np.array([[-1,-1,1],[-1,1,1],[1,-1,1]],dtype=float)
    mesh=dict(positions=np.vstack((xyz*2,xyz)),indices=np.array([[0,1,2],[3,4,5]]))
    z,ids=q.rig.geometry_pass(mesh,np.eye(4),cam,face_ids=True)
    assert ids[2,2]==1 and ids[8,8]==-1 and z[2,2]==1
