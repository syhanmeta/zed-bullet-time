"""Two-colour jersey estimates for a single basketball game."""
from collections import Counter, deque
import math

import numpy as np


def torso(rgb,pose):
    h,w = rgb.shape[:2]
    joints = [pose.get(side+"_"+part) for part in ("shoulder","hip")
              for side in ("left","right")]
    if not all(joints):
        return None
    left,right,hip1,hip2 = np.array(joints)[:,:2]*[w,h]
    shoulders = (left+right)/2
    waist = (hip1+hip2)/2
    if waist[1]-shoulders[1]<6:
        return None
    x,y = shoulders*.55+waist*.45
    dx = max(2,round(abs(left[0]-right[0])*.27))
    dy = max(2,round((waist[1]-shoulders[1])*.26))
    patch = rgb[max(0,round(y)-dy):round(y)+dy,max(0,round(x)-dx):round(x)+dx]
    if patch.size<36:
        return None
    return np.median(patch,axis=(0,1)).tolist()


def palette(samples):
    if len(samples)<12:
        return None
    data = np.array(samples)
    # Start with a well separated pair even for equally bright uniforms.
    a = data[np.argmax(np.linalg.norm(data-np.median(data,axis=0),axis=1))]
    b = data[np.argmax(np.linalg.norm(data-a,axis=1))]
    for _ in range(6):
        mask = np.linalg.norm(data-a,axis=1)<np.linalg.norm(data-b,axis=1)
        if min(mask.sum(),(~mask).sum())<len(data)*.23:
            return None
        a,b = (np.median(data[m],axis=0) for m in (mask,~mask))
    if math.dist(a,b)<95:
        return None
    return sorted([a.tolist(),b.tolist()],key=sum)


class Jerseys:
    def __init__(self,reid=False):
        self.reid = reid
        self.appearance = {}
        self.recovered = 0
        self.samples = deque(maxlen=80)
        self.colors = None
        self.votes = {}
        self.history = {}
        self.counts = Counter()

    def observe(self,image,boxes,poses):
        rgb = np.asarray(image)
        self.labels = {}
        colors = {id(b):torso(rgb,poses[id(b)]) for b in boxes if b[3]-b[1]>=.08}
        self.current = colors
        if not self.colors:
            self.samples.extend(c for c in colors.values() if c is not None)
            self.colors = palette(self.samples)
        if self.colors:
            for key,color in colors.items():
                if color is None:
                    continue
                a,b = [math.dist(c,color) for c in self.colors]
                if min(a,b)<100 and abs(a-b)>45:
                    self.labels[key] = "A" if a<b else "B"

    def team(self,ident):
        votes = self.votes.get(ident,())
        for label in ("A","B"):
            if votes.count(label)>=2 and votes.count(label)>len(votes)/2:
                return label
        return None

    def mismatch(self,box,ident):
        label = self.labels.get(id(box))
        return bool(label and self.team(ident) not in (None,label))

    def record(self,tracks,active):
        if self.reid:
            self.appearance = {i:v for i,v in self.appearance.items() if i in active}
        self.votes = {i:v for i,v in self.votes.items() if i in active}
        self.history = {i:v for i,v in self.history.items() if i in active}
        for ident,box in tracks:
            label = self.labels.get(id(box))
            if self.reid and label:
                self.appearance.setdefault(ident,deque(maxlen=7)).append(
                    (label,self.current[id(box)]))
            self.votes.setdefault(ident,deque(maxlen=7)).append(label)
            # Keep the prior for matching, but don't publish it on obscured frames.
            observed = label if label == self.team(ident) else None
            track = active[ident]
            self.history.setdefault(ident,deque(maxlen=track.maxlen)).append(
                (track[-1][1],observed))
            self.counts[observed or "unknown"] += 1

    def at(self,ident,seq):
        return next((team for n,team in reversed(self.history.get(ident,())) if n==seq),None)

    def report(self):
        result = dict(colors_rgb=self.colors,observations=dict(self.counts))
        if self.reid:
            result["reconnections"] = self.recovered
        return result

    def distance(self,box,ident):
        label = self.labels.get(id(box))
        if not label or label!=self.team(ident):
            return None
        colors = [c for team,c in self.appearance.get(ident,()) if team==label]
        if len(colors)<3:
            return None
        return math.dist(self.current[id(box)],np.median(colors,axis=0))
