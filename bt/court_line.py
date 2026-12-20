"""Far sideline proposals for wide shots of wooden basketball courts."""
import numpy as np
from PIL import Image


def far_line(image):
    """Return normalized left/right heights or None. Never extrapolate sidelines."""
    if image.width<160 or image.height<90 or image.width<image.height:
        return None
    # Normalize for a fixed cost. A floor transition survives a thin painted
    # stripe, unlike a single bright row on a jersey or advertising panel.
    rgb = np.asarray(image.convert("RGB").resize((320,180),Image.BILINEAR),dtype=np.int16)
    r,g,b = rgb.transpose(2,0,1)
    wood = ((r>=140)&(g>=105)&(r-b>=24)&(r-g>=2)&(r-g<=85)&(g-b>=9))
    if wood[100:160].mean()<.20:
        return None
    sums = np.vstack([np.zeros(320),wood.cumsum(axis=0)])
    # Each column votes for the first floor pixel after a non-floor region.
    votes = np.zeros_like(wood,dtype=bool)
    votes[10:150] = (wood[10:150]&~wood[9:149]&
                     (sums[10:150]-sums[:140]<=3)&
                     (sums[22:162]-sums[10:150]>=9))
    y,x = np.nonzero(votes)
    if len(x)<90:
        return None
    best = None
    # Scan slopes up to a 30% height change across the frame.
    for delta in range(-54,55):
        intercept = np.rint(y-x*delta/320).astype(int)
        hist = np.bincount(intercept+60,minlength=300)
        peaks = np.convolve(hist,[1,1,1,1,1],mode="same")
        start = int(peaks.argmax())-60
        if min(start,start+delta)<18 or max(start,start+delta)>119:
            continue
        used = abs(intercept-start)<=2
        cols = x[used]
        if len(cols)<90 or np.ptp(cols)<145:
            continue
        # Reject one compact graphic or lines with no floor beneath them.
        if np.count_nonzero(np.bincount(cols//40)>=10)<4:
            continue
        xs = np.arange(320)
        ys = start+np.rint(xs*delta/320).astype(int)
        floor = (sums[ys+26,xs]-sums[ys+3,xs]).mean()/23
        above = (sums[ys-2,xs]-sums[ys-14,xs]).mean()/12
        if floor<.36 or above>.28:
            continue
        score = len(cols)+30*(floor-above)-abs(delta)*.05
        if best is None or score>best[0]:
            best = score,start,start+delta
    return None if best is None else (best[1]/180,best[2]/180)


def line_zone(line):
    """Leave space above the estimated sideline for jumps and detector jitter."""
    left,right = (round(max(0,y-.09),4) for y in line)
    return [0,left,1,right,1,1,0,1]


class BoundaryTracker:
    """Only restrict the image after two compatible observations."""
    def __init__(self):
        self.previous = None
        self.filtered = None
        self.counts = dict(active=0,missing=0,acquiring=0,jump=0)

    def update(self,line):
        old = self.previous
        self.previous = line
        if line is None:
            state = "missing"
        elif old is None:
            state = "acquiring"
        elif max(abs(a-b) for a,b in zip(old,line))>.06:
            state = "jump"
        else:
            state = "active"
        self.counts[state] += 1
        if state!="active":
            self.filtered = None
            return state,None
        # Expand immediately if the far edge moves up. Tighten gradually
        # only where both observations agree, including during zoom changes.
        anchor = self.filtered or old
        self.filtered = tuple(min(a,b,.55*c+.45*b) for a,b,c in zip(old,line,anchor))
        return state,line_zone(self.filtered)
