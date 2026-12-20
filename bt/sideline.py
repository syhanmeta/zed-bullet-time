"""Conservative pose-based sideline suppression for basketball wide shots."""
from statistics import median

from .court import overlap


class Sideline:
    def __init__(self):
        self.recent = []

    def split(self,now,boxes,poses,minimum=0):
        # A crouch or brief occlusion can hide a player's legs. Only reliable
        # full-body measurements renew the short protection window.
        self.recent = [(t,b) for t,b in self.recent if now-t<=.25]
        legs = ("left_ankle","right_ankle","left_knee","right_knee")
        counts = [sum(k in poses[id(b)] for k in legs) for b in boxes]
        anchors = [b for b,n in zip(boxes,counts)
                   if n>=3 and b[3]-b[1]>=.08 and (not minimum or b[4]>=minimum)]
        if len(anchors)<3:
            return boxes,[]
        height = median(b[3]-b[1] for b in anchors)
        kept,removed = [],[]
        for b,n in zip(boxes,counts):
            ratio = (b[3]-b[1])/height
            clipped = b[3]>=.98
            suspect = (n==0 and (ratio<.85 or clipped)) or (n==1 and ratio<.65)
            if suspect and not any(overlap(b[:4],old)>.4 for _,old in self.recent):
                removed.append(dict(box=b,leg_points=n,height_ratio=round(ratio,3)))
            else:
                kept.append(b)
        self.recent.extend((now,b[:4]) for b in anchors)
        return kept,removed
