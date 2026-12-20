from PIL import Image,ImageDraw
import pytest

from bt.court_line import far_line,line_zone
from bt.court_zone import polygon,inside


@pytest.mark.parametrize("left,right",[(70,70),(90,54),(40,87)])
def test_boundary(left,right):
    image = Image.new("RGB",(320,180),"#212337")
    draw = ImageDraw.Draw(image)
    draw.polygon([(0,left),(319,right),(319,179),(0,179)],fill="#e2b975")
    draw.line((0,left-1,319,right-1),fill="white",width=2)
    # Broken edges from players and a central floor logo.
    for x in (32,97,155,210,290):
        draw.rectangle((x,20,x+13,128),fill="#154188")
    draw.ellipse((115,95,195,135),fill="#154188")
    line = far_line(image)
    assert line==pytest.approx((left/180,right/180),abs=.025)
    zone = polygon(line_zone(line))
    assert inside(zone,[.4,0,.6,(left+right)/360-.05])
    assert not inside(zone,[.4,0,.6,(left+right)/360-.15])


@pytest.mark.parametrize("color",["#000000","#e2b975","#003366"])
def test_no_boundary(color):
    image = Image.new("RGB",(320,180),color)
    assert far_line(image) is None
    ImageDraw.Draw(image).rectangle((90,35,235,70),fill="white")
    assert far_line(image) is None


def test_unsupported_images():
    assert far_line(Image.new("L",(100,50))) is None
    assert far_line(Image.new("RGB",(200,320))) is None
