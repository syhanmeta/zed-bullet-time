import numpy as np
import pytest
from bt.depth_completion import calibrate, complete_front, guided_resize, add_front_layer
from bt.bundle import CameraInfo


def test_guided_edge_and_missing():
    grid = np.array([[1,2],[1,2]], np.float32)
    rgb = np.zeros((4,8,3),np.uint8)
    rgb[:,4:] = 250
    z = guided_resize(grid,rgb)
    np.testing.assert_allclose(z[:,:4],1)
    np.testing.assert_allclose(z[:,4:],2)
    assert not guided_resize(grid*0,rgb).any()


def test_calibration_holdout():
    y,x = np.indices((192,256))
    ref = (1 + .001*x).astype('f')
    pred = ref / (.9 + .15*x/256)
    hidden = (x//32+2*(y//32))%5==1
    fit,info = calibrate(pred,np.where(hidden,0,ref))
    assert np.median(abs(fit[hidden]-ref[hidden])) < .01
    assert info["global_error"] > info["median_relative_error"]


def test_completion_preserves_measured_and_rejects_mismatch():
    ref = np.ones((64,64),np.float32)
    ref[4:20,2:14] = 0
    pred = np.ones((32,32),np.float32)
    z,info = complete_front(pred,np.zeros((64,64,3),np.uint8),ref)
    assert info["candidate_pixels"] == 192
    assert np.all(z[ref>0]==0)
    with pytest.raises(ValueError,match="overlap"):
        calibrate(ref,ref*0)
    with pytest.raises(ValueError,match="inconsistent"):
        calibrate(np.ones_like(ref),np.tile(np.arange(1,65),(64,1)))


def test_layer_no_cross_edge_or_vertex_replacement():
    cam = CameraInfo("cam0",4,2,4,4,1.5,.5,np.eye(4).tolist())
    mesh = dict(indices=np.array([[0,1,2]]),positions=np.eye(3),colors=np.eye(3))
    depth = np.array([[1.,1.,2.,2.]]*2)
    n = add_front_layer(mesh,(cam,cam.pose,depth,np.full((2,4,3),255,np.uint8)))
    assert n == 4
    np.testing.assert_array_equal(mesh["positions"][:3], np.eye(3))
    assert np.all(mesh["colors"][3:]==1)
    assert mesh["indices"][1:].min() == 3
