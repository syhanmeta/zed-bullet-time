import io
from types import SimpleNamespace

from PIL import Image
import pytest

from bt.highlight_time import plan,write


@pytest.mark.parametrize("fps",[15,25,30000/1001,30,50,60000/1001,60])
def test_preserve_rate_and_exact_cut(fps):
    take = SimpleNamespace(frame_count=500,fps=fps,timestamps_ms=[round(i*1000/fps) for i in range(500)])
    report = plan(take,250,None,True,23)
    cuts = report["cuts"]
    assert report["clock"]=="timestamps_ms" and report["gap_frames"]==0
    assert cuts[0]["frame"]==250-round(3*fps) and cuts[-1]["frame"]==250+round(fps)
    freeze,insert = [c for c in cuts if c["kind"]!="camera"]
    assert freeze["frame"]==insert["frame"]==250 and insert["frames"]==23
    assert freeze["start"]+freeze["frames"]==insert["start"]
    assert cuts[-1]["start"]+cuts[-1]["frames"]==report["output_frames"]


def test_drop_is_not_compressed_and_bad_clocks_fall_back():
    take = SimpleNamespace(frame_count=4,fps=10,timestamps_ms=[0,100,200,300])
    info = dict(frames=[dict(elapsed_ms=t) for t in (0,100,400,500)])
    report = plan(take,2,info,True)
    assert report["clock"]=="elapsed_ms" and report["gap_frames"]==4
    assert [r["frame"] for r in report["cuts"]]==[0,1,None,None,2,3]
    info["frames"][1]["elapsed_ms"] = float("nan")
    assert plan(take,2,info,True)["clock"]=="timestamps_ms"
    take.timestamps_ms = [0]*4
    assert plan(take,2,info,True)["clock"]=="nominal_fps"


def test_reject_wrong_insert_size(tmp_path):
    take = SimpleNamespace(frame_count=1,fps=30,timestamps_ms=[])
    report = plan(take,0,None,False,1)
    png = tmp_path/"Fusion.0000.png"
    Image.new("RGB",(640,360)).save(png)
    with pytest.raises(ValueError,match="size"):
        write(io.BytesIO(),report,[png],lambda i:b"")
