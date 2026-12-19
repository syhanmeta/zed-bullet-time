import numpy as np
import pytest
from bt.temporal import recover, anchor_front


class Clip:
    fps = 10
    frame_count = 5

    def __init__(self):
        self.rgb = np.full((5,10,12,3),100,np.uint8)
        self.depth = np.full((5,10,12),2.,np.float32)
        self.timestamps_ms = np.arange(5)*100
        self.depth[2,2:8,2:10] = 0

    def read_rgb(self,c,i):
        return self.rgb[i]

    def read_depth_m(self,c,i):
        return self.depth[i]

    def read_mask(self,c,i):
        return self.depth[i] > 0

    def run(self, r=2, mask=None):
        return recover(self,"cam0",2,self.rgb[2],self.depth[2],r,mask)


def test_static_recovery_robust_and_immutable():
    clip = Clip()
    clip.depth[0] = 8
    clip.depth[2,0,0] = 1
    z, report = clip.run()
    assert report["filled"] == 48
    assert z[0,0] == 1 and z[5,5] == 2
    assert clip.depth[2,5,5] == 0


def test_motion_and_depth_disagreement():
    clip = Clip()
    clip.rgb[1,4,4] = 0
    z,_ = clip.run()
    assert not z[3:6,3:6].any()
    assert z[6,7] == 2
    clip.depth[3:] = 4
    assert clip.run()[1]["filled"] == 0


def test_missing_future_and_mask():
    clip = Clip()
    mask = np.zeros((10,12),bool)
    mask[3:5,3:5] = True
    assert clip.run(1,mask)[1]["filled"] == 4
    clip.timestamps_ms[3:] += 5000
    assert clip.run()[1]["filled"] == 0
    with pytest.raises(ValueError):
        clip.run(23)


def test_endpoint_no_one_sided_fill():
    clip = Clip()
    z,report = recover(clip,"cam0",0,clip.rgb[0],clip.depth[2],2)
    assert report["filled"] == 0
    np.testing.assert_array_equal(z,clip.depth[2])


def test_front_anchor():
    measured = np.array([0.,1.,0.,0.])
    front = np.array([1.,0.,0.,3.])
    assert anchor_front(front,measured,np.array([1.01,1.,2.,1.])) == 2
    np.testing.assert_allclose(front,[1.005049505,0.,2.,3.])
