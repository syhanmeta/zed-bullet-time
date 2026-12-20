"""Court crops in original pixel coordinates and per-class duplicate suppression."""
import math


def regions(w,h):
    yield 0,0,w,h
    width = min(w,max(round(w*.50),round(h*.95)))
    for x in sorted({0,(w-width)//2,w-width}):
        if width<w:
            yield x,0,x+width,h


def restore(box, region, size):
    l,t,r,b = region
    w,h = size
    x,y,u,v,p = box
    return [(l+x)/w,(t+y)/h,(l+u)/w,(t+v)/h,p]


def overlap(a,b):
    x,y,r,d = a[:4]
    i,j,u,v = b[:4]
    intersection = max(0,min(r,u)-max(x,i))*max(0,min(d,v)-max(y,j))
    return intersection/max(1e-9,(r-x)*(d-y)+(u-i)*(v-j)-intersection)


def merge(boxes):
    kept = []
    for box in sorted(boxes,key=lambda b:-b[4]):
        if not all(math.isfinite(n) for n in box) or not 0<box[4]<=1:
            continue
        x,y,r,b = box[:4]
        if 0<=x<r<=1 and 0<=y<b<=1 and all(overlap(box,k)<.48 for k in kept):
            kept.append(box)
    return kept


# Normalized centre confidence thresholds, selected on the validation games.
BALL_SCORE = .55
HOOP_SCORE = .55


def accepted(point,cutoff):
    return (point is not None and len(point)==3 and
            0<=point[0]<=1 and 0<=point[1]<=1 and cutoff<=point[2]<=1)


class BallTrack:
    """Display only. Estimates never become evidence for a mark, camera or score."""
    def __init__(self):
        self.history = []
        self.last = None

    def update(self,now,point):
        if self.last is not None and (now<=self.last or now-self.last>.2):
            self.history.clear()
        self.last = now
        if self.history and now-self.history[-1][0]>.2:
            self.history.clear()
        if point:
            if self.history:
                t,x,y = self.history[-1]
                if math.hypot(x-point[0],y-point[1])>min(.24,.04+2*(now-t)):
                    self.history.clear()
            self.history = self.history[-1:]+[(now,point[0],point[1])]
        elif len(self.history)==2:
            (t,x,y),(end,u,v) = self.history
            dt = end-t
            if .012<=dt<=.2 and now-end<=min(.2,2*dt):
                k = (now-end)/dt
                a,b = u+(u-x)*k,v+(v-y)*k
                if 0<=a<=1 and 0<=b<=1:
                    return [a,b]
        return None


def restore_gaps(rows):
    """Offline only. Retain measured endpoints and never feed estimates back."""
    previous = None
    for i,row in enumerate(rows):
        point = row["ball"]
        if point is None:
            continue
        if previous is not None and i > previous+1:
            first = rows[previous]
            start = first["ball"]
            dt = row["time"]-first["time"]
            if (0 < dt <= .2+1e-9 and
                    math.hypot(start[0]-point[0],start[1]-point[1]) <= min(.24,.04+2*dt)):
                for gap in rows[previous+1:i]:
                    k = (gap["time"]-first["time"])/dt
                    if 0 < k < 1:
                        gap["restored"] = [a+(b-a)*k for a,b in zip(start[:2],point[:2])]
        previous = i


def court_measurement(now,row,tracker):
    ball,hoop = row.pop("centres")
    if not accepted(ball,BALL_SCORE):
        ball = None
    if not accepted(hoop,HOOP_SCORE):
        hoop = None
    # Analyst consumes measured centres only. Box size is a display approximation.
    row.pop("orange",None)
    row["balls"] = []
    if ball:
        x,y,p = ball
        dx,dy = min(.011,x,1-x),min(.02,y,1-y)
        row["balls"] = [[x-dx,y-dy,x+dx,y+dy,p]]
    obs = dict(ball=ball,hoop=hoop,predicted=tracker.update(now,ball))
    board = row.pop("backboard",None)
    obs["backboard"] = board if hoop else None
    obs["joints"] = row.pop("joints",{})
    if "referee_scores" in row:
        obs["referee_scores"] = row.pop("referee_scores")
    if "poses" in row:
        obs["poses"] = row.pop("poses")
    if obs["predicted"]:
        obs["expires"] = tracker.history[-1][0]+.2
    return obs


def visible_prediction(obs, now):
    if now <= obs.get("expires", -math.inf):
        return obs.get("predicted")


class Confirmation:
    """Prefer moving orange candidates seen twice. Keep classic detector fallback."""
    def __init__(self):
        self.last = -1e9
        self.tracker = BallTrack()
        self.previous = []
        self.people = []
        self.tracked = []

    @staticmethod
    def plausible(b,players,rim):
        x,y = (b[0]+b[2])/2,(b[1]+b[3])/2
        diameter = b[3]-b[1]
        if rim:
            rx,ry,rw = rim
            if abs(x-rx)<rw and abs(y-ry)<1.5*rw and .15*rw<b[2]-b[0]<.9*rw:
                return True
        for left,top,right,bottom,_ in players:
            h = bottom-top
            if (bottom<.98 and .065*h<diameter<.22*h and top-.4*h<y<bottom-.10*h
                    and left-.18*h<x<right+.18*h):
                return True
        return False

    def filter(self,now,row,rim=None):
        if "centres" in row:
            row["court"] = court_measurement(now,row,self.tracker)
            return row
        proposals = merge([b for b in row.pop("orange",[]) if b[4]>=.95])
        self.people = [(t,p) for t,p in self.people if 0<now-t<=.20][-4:]
        nearby = row["players"]+[p for _,boxes in self.people for p in boxes]
        confirmed = []
        if 0<now-self.last<=.32:
            def consistent(b,a):
                dx = (b[0]+b[2]-a[0]-a[2])/2
                dy = (b[1]+b[3]-a[1]-a[3])/2
                d = math.hypot(dx,dy)
                return (max(.006,.35*(b[2]-b[0]))<d<min(.17,.025+(now-self.last)*1.25)
                        and .6<(b[2]-b[0])/max(1e-8,a[2]-a[0])<1.7)
            confirmed = [b for b in proposals if any(
                consistent(b,a) and ((a in self.tracked and abs(b[0]-a[0])<3*(a[2]-a[0])) or (
                    # Seed only with clear vertical motion to reject pans and jersey badges.
                    abs(b[1]-a[1])>.65*(b[3]-b[1]) and
                    (self.plausible(b,nearby,rim) or self.plausible(a,nearby,rim))))
                for a in self.previous)]
            if len(confirmed)>1:
                # Suppress likely shoe-level clutter when the ball is in free flight.
                confirmed = [b for b in confirmed if any(
                    consistent(b,a) and abs(b[1]-a[1])>b[3]-b[1] for a in self.previous)]
                if len(confirmed)>1:
                    confirmed = []
            row["balls"] = merge(row["balls"]+[b[:4]+[b[4]*.45] for b in confirmed])
        self.tracked = confirmed
        self.people.append((now,row["players"]))
        self.previous,self.last = proposals,now
        return row
