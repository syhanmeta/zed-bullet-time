"""Suggest the far boundary of a fixed wide shot from prior pose tracks."""
from itertools import islice
import json
import math


def suggest(stream):
    # Do not infer sidelines or the near baseline from unoccupied areas.
    # Use the highest reliable foot per frame so dense scenes don't dominate.
    tops = []
    for line in islice(stream,600):
        row = json.loads(line)
        feet = []
        for p in row["players"]:
            if p.get("recovered"):
                continue
            pose = p.get("keypoints",{})
            if not all(pose.get(side+"_"+part) for side in ("left","right")
                       for part in ("knee","ankle")):
                continue
            x,y,r,b,score = p["box"]
            if not (0<=x<r<=1 and 0<=y<b<=1 and .9<=score<=1):
                continue
            if b-y>=.10:
                feet.append(max(0,b-.35*(b-y)))
        if len(feet)>=3:
            tops.append(min(feet))
    if len(tops)<12:
        raise ValueError("전신 관측 부족 · 영역 없이 관절 추적 후 다시 시도하세요.")
    tops.sort()
    top = math.floor(tops[len(tops)//20]*100)/100
    if not .05<=top<=.65:
        raise ValueError("안전한 경계를 찾지 못했습니다. 직접 네 점을 지정하세요.")
    return [0,top,1,top,1,1,0,1]


def load_zone(path,video):
    report = path.with_name("report.json")
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8-sig"))
        if data.get("zone") or data.get("dynamic_court") or data.get("source_name",video.name)!=video.name or (
                "source_bytes" in data and data["source_bytes"]!=video.stat().st_size):
            raise ValueError("같은 영상에서 영역 지정 없이 분석한 결과를 선택하세요.")
    with path.open(encoding="utf-8-sig") as stream:
        return suggest(stream)
