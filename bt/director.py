"""Live replay decisions in capture sequence numbers (one-based, independent of GUI latency)."""
import math
from collections import deque

OUTPUTS = ("web", "video", "ue", "rig", "orbit", "save", "pose", "hybrid", "dual-ue")
PRESETS = {"basketball": .12, "volleyball": .16, "dance": .10}


def parse_mark(line):
    fields = line.split()
    if len(fields) not in (5,9,11) or fields[0] != "mark":
        return None
    _, seq, output, kind, sport = fields[:5]
    if (not seq.isdecimal() or len(seq)>15 or output not in OUTPUTS
            or kind not in ("manual","jump","dunk","spike","shot","block") or sport not in PRESETS):
        return None
    mark = dict(seq=int(seq), output=output, kind=kind, sport=sport)
    if len(fields)>=9:
        try:
            x,y,r,b = map(float,fields[5:9])
        except ValueError:
            return None
        if not (0<=x<r<=1 and 0<=y<b<=1):
            return None
        mark["box"] = [x,y,r,b]
    if len(fields)==11:
        if not all(v.isascii() and v.isdecimal() and len(v)<=3 and int(v)<=100 for v in fields[9:]):
            return None
        mark.update(importance=int(fields[9]), framing=int(fields[10]))
    return mark


def clip_window(index, frames, mark, fps):
    if mark and "importance" in mark:
        start = max(0, index-round(3*fps))
        return index-start, frames[start:index+round(fps)+1]
    return index, frames


def score(event, confidence):
    """Editorial priority and framing suitability. Neither measures depth accuracy."""
    x,y,r,b = event["box"]
    base = {"dunk":85,"block":75,"spike":75,"shot":65,"jump":35}[event["kind"]]
    event["importance"] = min(100,base + round(40*event["gain"]))
    visible = min(x,y,1-r,1-b) > .01
    event["framing"] = round(100*min(1,(b-y)/.4)*confidence*(1 if visible else .5))
    return event


def depth_coverage(depth_mm, box):
    """Percentage of measured pixels in the selected front-view box at freeze."""
    import numpy as np
    h,w = depth_mm.shape
    x,y,r,b = box
    crop = depth_mm[int(y*h):math.ceil(b*h),int(x*w):math.ceil(r*w)]
    return round(100*np.count_nonzero(crop>0)/max(1,crop.size))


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


def motion_centre(track,now):
    end,_,box = track[-1]
    x,y = centre(box)
    if len(track)>=2:
        start,_,old = track[-2]
        if .012<=end-start<=.21 and 0<now-end<=.3+1e-9:
            dx = (x-centre(old)[0])*min(3,(now-end)/(end-start))
            x += max(-.12,min(.12,dx))
    return x,y


def motion_matches(players,tracks,now,jerseys=None):
    from .association import assign
    keys = list(tracks)
    estimates = [motion_centre(tracks[k],now) for k in keys]
    costs = []
    for box in players:
        h = box[3]-box[1]
        row = []
        for ident,estimate in zip(keys,estimates):
            old = tracks[ident][-1][2]
            ratio = h/(old[3]-old[1])
            dist = math.dist(centre(box),estimate)
            limit = min(.19,.4*h)
            cost = None
            if h>=.08 and .56<ratio<1.8 and dist<=limit:
                cost = .85*dist/limit+.15*abs(math.log(ratio))
                if jerseys:
                    cost = (cost+.1*jerseys.mismatch(box,ident))/1.1
                    if jerseys.reid:
                        # Prefer a continuous trajectory over an older, stale prediction.
                        gap = now-tracks[ident][-1][0]
                        cost = (cost+.4*gap)/1.2
            row.append(cost)
        costs.append(row)
    return {index:keys[j] for index,j in assign(costs).items()}


def reconnect(players,matched,dormant,now,jerseys):
    """Only accept mutually unambiguous pairs after normal matching."""
    pairs = []
    for index,box in enumerate(players):
        h = box[3]-box[1]
        if index in matched or h<.08:
            continue
        for ident,track in dormant.items():
            end,_,old = track[-1]
            start,_,first = next(r for r in list(track)[-5:] if end-r[0]<=.8)
            ratio = h/(old[3]-old[1])
            if not .75<ratio<1.33 or not 0<end-start<=.8:
                continue
            x,y = centre(old)
            dx = (x-centre(first)[0])*min(2,(now-end)/(end-start))
            predicted = x+max(-.1,min(.1,dx)),y
            limit = min(.18,.65*h)
            dist = math.dist(centre(box),predicted)
            if dist>limit:
                continue
            color = jerseys.distance(box,ident)
            if color is not None and color<65:
                pairs.append((.7*dist/limit+.3*color/65,index,ident))
    for cost,index,ident in pairs:
        if cost>.72 or any(c<=cost+.12 and (i==index or k==ident)
                           and (i,k)!=(index,ident) for c,i,k in pairs):
            continue
        matched[index] = ident
        jerseys.recovered += 1


class Analyst:
    """Fixed camera. All coordinates are normalized, Y down. Scores are not probabilities."""
    def __init__(self, sport="basketball", rim=None, motion=False, sample_period=0.):
        self.motion = motion
        self.sample_period = sample_period
        self.sport, self.rim = sport, rim
        self.tracks = {}
        self.balls = deque(maxlen=48)
        self.next_id = 1
        self.last = self.triggered = -100.

    def update(self, seq, now, players, balls, jerseys=None):
        if now <= self.last:
            return [],None,None
        self.last = now
        reid = self.motion and jerseys and jerseys.reid
        active = {i:t for i,t in self.tracks.items()
                  if now-t[-1][0]<.5 or now-t[-1][0]<=self.sample_period}
        dormant = {i:t for i,t in self.tracks.items()
                   if i not in active and now-t[-1][0]<=1.5} if reid else {}
        self.tracks = {**active,**dormant}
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
        ordered = sorted(players,key=lambda b:-b[4])
        matched = motion_matches(ordered,active,now,jerseys) if self.motion else {}
        if dormant:
            reconnect(ordered,matched,dormant,now,jerseys)
        for index,box in enumerate(ordered):
            x,y = centre(box)
            height = box[3]-box[1]
            if height < .08:
                continue
            ident = matched.get(index)
            if not self.motion:
                matches = [(math.dist((x,y),centre(t[-1][2])),i) for i,t in self.tracks.items()
                           if i not in used and .56 < height/(t[-1][2][3]-t[-1][2][1]) < 1.8]
                dist,ident = min(matches,default=(1,None))
                if dist > min(.19,.4*height):
                    ident = None
            if ident is None:
                ident = self.next_id
                self.next_id += 1
                self.tracks[ident] = deque(maxlen=40)
            used.add(ident)
            tagged.append((ident,box))
            track = self.tracks[ident]
            if ident in dormant:
                track.clear()  # Never infer a jump across an unseen interval.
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
                else:
                    # A remote jump shot needs a release by this player and travel to the rim.
                    path = [p for p in self.balls if -.35 <= p[0]-peak[0] <= .65]
                    released = any(abs(bx-px)<.45*height and abs(by-top[1])<.4*height
                                   and t<=peak[0]+.1 and abs(bx-rx)>rw
                                   for t,bx,by in path)
                    if released and abs(px-rx)>rw and len(path)>=3 and ball:
                        if abs(path[-1][1]-rx)<rw and path[-1][2] >= ry and min(p[2] for p in path)<ry:
                            kind = "shot"
                        elif now-peak[0]<.50:
                            continue
                    # A reversal near a jumping defender, with a second player present.
                    if kind=="jump" and ball and len(path)>=3 and any(
                            other is not box and abs(centre(other)[0]-px)<height for other in players):
                        a,m,z = path[-3:]
                        if (z[0]-a[0]<.35 and abs(m[1]-px)<.35*height and
                                abs(m[2]-top[1])<.25*height and a[2]-m[2]>.025 and
                                z[2]-m[2]>.025 and (m[1]-a[1])*(z[1]-m[1])<-.0004):
                            kind = "block"
            elif self.sport=="volleyball" and any(abs(t-peak[0])<.25 and
                    abs(bx-px)<height*.4 and by<top[1]+.08*height for t,bx,by in self.balls):
                kind = "spike"
            if kind=="jump" and self.rim and self.sport=="basketball" and now-peak[0]<.27:
                continue
            events.append(score(dict(seq=peak[1],kind=kind,player=ident,box=top[:4],
                                     gain=round(gain,3),time=peak[0]),top[4]))
        if events:
            event = max(events,key=lambda e:(e["importance"],e["framing"]))
            self.triggered = now
            return tagged,ball,event
        return tagged,ball,None
