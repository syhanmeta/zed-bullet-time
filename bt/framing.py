"""Read-only virtual framing from normalized detector boxes and matched ZED samples."""
import base64
from collections import deque
from dataclasses import dataclass
import math
from types import SimpleNamespace

import numpy as np

from .canon import angles
from .director import centre, focus

FULL = (0., 0., 1., 1.)
MAX_AGE = .45


def depth_packet(cam, depth):
    """Nearest pixel at each sample centre. Only used by the preview encoder."""
    h, w = depth.shape
    small = cam.scaled(min(192, w), min(108, h))
    def indices(a, b):
        return ((np.arange(b)+.5)*(a/b)).astype(int)
    plane = depth[np.ix_(indices(h, small.height), indices(w, small.width))]
    return dict(width=small.width, height=small.height, fx=float(small.fx), fy=float(small.fy),
                cx=float(small.cx), cy=float(small.cy), pose=np.asarray(cam.pose).tolist(),
                data=base64.b64encode(plane.astype('<u2').tobytes()).decode('ascii'))


def rear_advice(sample, boxes, cfg):
    """Estimate aim and 16:9 horizontal FOV using front-facing planes at torso depth."""
    if not sample or not boxes or not cfg:
        return None
    cam = SimpleNamespace(**sample)
    cam.pose = np.asarray(cam.pose)
    depth = np.frombuffer(base64.b64decode(cam.data), '<u2').reshape(cam.height, cam.width)
    corners, people = [], []
    for box in boxes:
        x, y, r, b = box[:4]
        if min(x, y, 1-r, 1-b) < .005:
            return None
        pt = focus(cam, depth, box[:4])
        if pt is None:
            return None
        people.append(pt)
        z = np.dot(np.asarray(pt)-cam.pose[:3, 3], cam.pose[:3, 2])
        for u in (x, r):
            for v in (y, b):
                corners.append((cam.pose @ [(u*cam.width-.5-cam.cx)*z/cam.fx,
                                            (v*cam.height-.5-cam.cy)*z/cam.fy, z, 1])[:3])
    target = angles(cfg, np.mean(people, axis=0))
    if target is None:
        return None
    from .rig_plan import views, DEFAULTS
    rear = views({**DEFAULTS, **cfg, 'pan': target[0], 'tilt': target[1]})[1]
    local = (np.asarray(corners)-rear.center) @ rear.axes.T
    if np.min(local[:, 2]) < .25:
        return None
    extent = np.max(np.abs(local[:, :2]/local[:, 2:])*[1, 16/9])
    return (*target, math.degrees(2*math.atan(1.15*extent)))


def overlaps(a, b):
    area = max(0, min(a[2], b[2])-max(a[0], b[0]))*max(0, min(a[3], b[3])-max(a[1], b[1]))
    return area > .42*min((p[2]-p[0])*(p[3]-p[1]) for p in (a, b))


@dataclass(frozen=True)
class Shot:
    rect: tuple = FULL
    state: str = "waiting"
    ids: tuple = ()
    advice: tuple = None


class Framer:
    """Smooth a square in normalized coordinates (same aspect as the input)."""
    def __init__(self, selected=None):
        self.selected = selected
        self.last = self.good = None
        self.motion = deque(maxlen=10)
        self.recent = {}
        self.shot = Shot()
        self.reselect = False

    def update(self, now, tracks, sample=None, cfg=None):
        if self.last is not None and now <= self.last:
            return self.shot
        if self.last is not None and now-self.last > MAX_AGE:
            expired = self.reselect or self.good is not None
            self.__init__(self.selected)
            self.reselect = expired and self.selected is not None
        dt = now-self.last if self.last is not None else 0.
        self.last = now
        people = {i: b for i, b in tracks if len(b) >= 5 and b[4] >= .35 and
                  0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1}
        chosen = people if self.selected is None else {i:b for i,b in people.items() if i == self.selected}
        blocked = self.selected is not None and self.selected in chosen and any(
            overlaps(chosen[self.selected], b) for i,b in people.items() if i != self.selected)
        if blocked:
            self.reselect = True
        if not chosen or self.reselect:
            self.motion.clear()
            if self.good is not None and now-self.good <= .32:
                self.shot = Shot(self.shot.rect, "blocked" if self.reselect else "hold")
            else:
                if self.good is not None and self.selected is not None:
                    self.reselect = True
                self.shot = Shot(state="lost" if self.selected is not None else "waiting")
                self.good = None
            return self.shot

        retained = []
        if self.selected is None:
            self.recent = {i:pair for i,pair in self.recent.items() if now-pair[0] <= .32}
            self.recent.update({i:(now,b) for i,b in chosen.items()})
            retained = [box for i,(_,box) in self.recent.items() if i not in chosen]
        boxes = list(chosen.values())+retained
        ids = tuple(sorted(chosen))
        left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
        right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
        x, y = centre((left, top, right, bottom))
        if ids != self.shot.ids:
            self.motion.clear()
        self.motion.append((now, x, y))
        while now-self.motion[0][0] > .4:
            self.motion.popleft()
        t0, x0, y0 = self.motion[0]
        span = now-t0
        size = min(1., max(.32, 1.25*(right-left), 1.22*(bottom-top)))
        if span >= .1:
            lead = min(.18/span, 1.)
            x += np.clip((x-x0)*lead, -.08*size, .08*size)
            y += np.clip((y-y0)*lead, -.06*size, .06*size)
        y -= .02*size
        if self.good is not None:
            old = self.shot.rect
            ox, oy = centre(old)
            alpha = 1-math.exp(-dt/.16)
            x, y = ox+alpha*(x-ox), oy+alpha*(y-oy)
            size = max(size, (old[2]-old[0])*math.exp(-dt/.42)+size*(1-math.exp(-dt/.42)))
        # Widen immediately for entrants. Never smooth past an actual subject edge.
        def edge(mid, low, high):
            return float(np.clip(mid-size/2, max(0., high-size), min(low, 1.-size)))
        a, b = edge(x, left, right), edge(y, top, bottom)
        self.good = now
        advice = rear_advice(sample, boxes, cfg) if not retained and not any(
            overlaps(p, q) for i,p in enumerate(boxes) for q in boxes[:i]) else None
        self.shot = Shot((a, b, a+size, b+size), "hold" if retained else "active", ids, advice)
        return self.shot
