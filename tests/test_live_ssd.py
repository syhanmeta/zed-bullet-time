"""Run with the detector interpreter. No pretrained weights or network needed."""
from types import SimpleNamespace

import pytest


def test_live_class_selection():
    torch = pytest.importorskip("torch")
    from tools.live_ssd import enable
    model = SimpleNamespace(score_thresh=.001,nms_thresh=.5,detections_per_img=10,
                            topk_candidates=10,postprocess_detections=lambda *_:"fallback",
                            box_coder=SimpleNamespace(decode_single=lambda boxes,_:boxes))
    enable(model)
    # Same anchor can have person and ball scores above the final thresholds.
    logits = torch.full((1,3,91),-30.)
    logits[0,0,1] = logits[0,0,37] = 1
    logits[0,1,1] = 1
    logits[0,2,4] = 1
    head = dict(cls_logits=logits,bbox_regression=torch.tensor(
        [[[0.,0.,10.,10.],[0.,0.,10.,10.],[10.,0.,20.,10.]]]))
    def detect():
        return model.postprocess_detections(head,[None],[(32,32)])
    row, = detect()
    assert row["labels"].tolist()==[1,37]
    assert row["scores"].tolist()==[1.,.5]
    model.detections_per_img = 2
    assert detect()=="fallback"
    logits.fill_(0)
    row, = detect()
    assert not len(row["labels"])
