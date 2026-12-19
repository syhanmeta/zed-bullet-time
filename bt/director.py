"""Live replay decisions in capture sequence numbers (one-based, independent of GUI latency)."""
import math
from collections import deque

OUTPUTS = ("web", "video", "ue", "rig", "orbit", "save", "pose", "hybrid", "dual-ue")
PRESETS = {"basketball": .12, "volleyball": .16, "dance": .10}


def parse_mark(line):
    fields = line.split()
    if len(fields) not in (5,9) or fields[0] != "mark":
        return None
    _, seq, output, kind, sport = fields[:5]
    if (not seq.isdecimal() or len(seq)>15 or output not in OUTPUTS
            or kind not in ("manual","jump","dunk","spike") or sport not in PRESETS):
        return None
    mark = dict(seq=int(seq), output=output, kind=kind, sport=sport)
    if len(fields)==9:
        try:
            x,y,r,b = map(float,fields[5:])
        except ValueError:
            return None
        if not (0<=x<r<=1 and 0<=y<b<=1):
            return None
        mark["box"] = [x,y,r,b]
    return mark


def focus(cam,depth_mm,box):
    """Estimate athlete centre from a robust torso depth or defer to the take pivot."""
    import numpy as np
    x,y,r,b = box
    u,v = (x+r)*cam.width/2-.5,(y+b)*cam.height/2-.5
    dx,dy = (r-x)*cam.width*.17,(b-y)*cam.height*.14
    samples = depth_mm[max(0,round(v-dy)):round(v+dy)+1,max(0,round(u-dx)):round(u+dx)+1]
    valid = samples[samples>0]*.001
    if len(valid)<max(12,samples.size*.3):
        return None
    z = float(np.median(valid))
    if np.median(np.abs(valid-z))>.25:
        return None
    return (cam.pose @ [(u-cam.cx)*z/cam.fx,(v-cam.cy)*z/cam.fy,z,1.])[:3].tolist()


def mark_index(mark, pushed, size):
    target = (mark or {}).get("seq") or pushed
    index = size-1-(pushed-target)
    return index if 0 <= index < size else None


def centre(box):
    x,y,r,b = box[:4]
    return (x+r)/2, (y+b)/2


class Analyst:
    """Fixed camera. All coordinates are normalized, Y down. Scores are not probabilities."""
    def __init__(self, sport="basketball", rim=None):
        self.sport, self.rim = sport, rim
        self.tracks = {}
        self.balls = deque(maxlen=24)
        self.next_id = 1
        self.last = self.triggered = -100.

    def update(self, seq, now, players, balls):
        if now <= self.last:
            return [],None,None
        self.last = now
        self.tracks = {i:t for i,t in self.tracks.items() if now-t[-1][0]<.5}
        used = set()
        tagged = []
        events = []
        if self.balls and now-self.balls[-1][0]>.45:
            self.balls.clear()
        ball = None
        if balls:
            def rank(box):
                x,y = centre(box)
                if self.balls:
                    return box[4]-2*math.dist((x,y),self.balls[-1][1:])
                return box[4]
            ball = max(balls,key=rank)
            if self.balls and math.dist(centre(ball),self.balls[-1][1:]) > .24:
                self.balls.clear()
            self.balls.append((now,*centre(ball)))
        for box in sorted(players,key=lambda b:-b[4]):
            x,y = centre(box)
            height = box[3]-box[1]
            if height < .08:
                continue
            matches = [(math.dist((x,y),centre(t[-1][2])),i) for i,t in self.tracks.items()
                       if i not in used and .56 < height/(t[-1][2][3]-t[-1][2][1]) < 1.8]
            dist,ident = min(matches,default=(1,None))
            if dist > min(.19,.4*height):
                ident = self.next_id
                self.next_id += 1
                self.tracks[ident] = deque(maxlen=40)
            used.add(ident)
            tagged.append((ident,box))
            track = self.tracks[ident]
            track.append((now,seq,box))
            rows = [r for r in track if now-r[0] <= 1.6]
            if len(rows)<4 or now-self.triggered < 2.:
                continue
            peak = min(rows, key=lambda r:centre(r[2])[1])
            before = [r for r in rows if .12 <= peak[0]-r[0] <= 1.]
            if not before or not .07 <= now-peak[0] < .65 or peak[0] <= self.triggered:
                continue
            top = peak[2]
            px,py = centre(top)
            base = max(before,key=lambda r:centre(r[2])[1])[2]
            gain = min(centre(base)[1]-py,base[3]-top[3])/height
            if gain < PRESETS[self.sport] or y-py < height*.035:
                continue
            kind = "jump"
            if self.sport=="basketball" and self.rim:
                rx,ry,rw = self.rim
                near = [b for b in self.balls if abs(b[0]-peak[0])<.45 and abs(b[1]-rx)<=rw*.7]
                crossed = any(a[2]<ry and b[2]>=ry and 0<b[0]-a[0]<.36
                              for a in near for b in near)
                if (crossed and abs(px-rx)<.42*height and top[0]-rw<rx<top[2]+rw and
                        top[1]-.12*height<ry<py):
                    kind = "dunk"
            elif self.sport=="volleyball" and any(abs(t-peak[0])<.25 and
                    abs(bx-px)<height*.4 and by<top[1]+.08*height for t,bx,by in self.balls):
                kind = "spike"
            if kind=="jump" and self.rim and self.sport=="basketball" and now-peak[0]<.27:
                continue
            events.append(dict(seq=peak[1],kind=kind,player=ident,box=top[:4],gain=round(gain,3),time=peak[0]))
        if events:
            event = max(events,key=lambda e:(e["kind"]!="jump",e["gain"]))
            self.triggered = now
            return tagged,ball,event
        return tagged,ball,None
