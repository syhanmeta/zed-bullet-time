"""Time-only rolling diagnostics. No images, endpoints or credentials in reports."""
from collections import deque
from math import ceil
from statistics import median
import threading

from .canon import match_frames
from .frame_sync import limit, lookahead
from .freed import sample_at


def percentile(values):
    if not values:
        return None
    return round(sorted(values)[ceil(.95*len(values))-1],3)


def summarize(rows,dual,freed,window):
    n = len(rows)
    if not n:
        return {}
    duration = rows[-1][1]-rows[0][1]
    intervals = [(b[1]-a[1])*1000 for a,b in zip(rows,rows[1:])]
    base = median(intervals) if intervals else None
    missed = sum(max(0,b[0]-a[0]-1) for a,b in zip(rows,rows[1:]))
    result = dict(samples=n,seconds=round(duration,2),first_seq=rows[0][0],last_seq=rows[-1][0],
                  fps=round((n-1)/duration,2) if duration>0 else None,
                  diagnostic_gaps=missed,interval_p95_ms=percentile(intervals),
                  interval_max_ms=round(max(intervals),3) if intervals else None,
                  long_intervals=sum(v>1.5*base for v in intervals) if base else 0)
    if not dual:
        return result
    errors = []
    used = set()
    longest = run = poses = 0
    for seq,stamp,rear,error,pose in rows:
        if rear is None:
            run += 1
            longest = max(longest,run)
            continue
        run = 0
        used.add(rear)
        poses += int(pose)
        errors.append(abs(error))
    result.update(matched=len(errors),missing=n-len(errors),longest_missing=longest,
                  trailing_missing=run,reused=len(errors)-len(used),
                  skew_p95_ms=percentile(errors),skew_max_ms=max(errors,default=None),
                  last_window_ms=round(window,3),pose_matched=poses if freed else None)
    return result


class QualityWindow:
    def __init__(self,hybrid):
        self.hybrid = hybrid
        self.lag = lookahead(hybrid.cfg) if hybrid else 0
        self.lock = threading.Lock()
        self.pending = deque(maxlen=1024)
        self.rows = deque(maxlen=8192)
        self.recheck = deque()
        self.recovered = deque()
        self.summary = {}
        self.next_update = 0
        self.overflow = 0

    def submit(self,seq,stamp):
        with self.lock:
            if len(self.pending)==self.pending.maxlen:
                self.overflow += 1
            self.pending.append((seq,stamp))

    def measure(self,now):
        if now<self.next_update:
            return self.summary
        self.next_update = now+.25
        with self.lock:
            due = []
            while self.pending and self.pending[0][1]<=now-self.lag:
                due.append(self.pending.popleft())
            overflow = self.overflow
        h = self.hybrid
        window = 0
        if h and due:
            frames = h.snapshot()
            window = limit(frames,h.cfg)
            # Keep the original decision. Revisit misses for one more second
            # using the original tolerance, without changing the live feed.
            if self.recheck:
                checks,self.recheck = self.recheck,deque()
                retry = match_frames([r[1] for r in checks],frames,h.cfg["delay"],100)
                for (seq,stamp,expiry,tolerance),(i,error) in zip(checks,retry):
                    if now<=expiry and i is not None and abs(error)<=max(tolerance,round(tolerance,3)):
                        self.recovered.append((seq,stamp))
                    elif now<expiry:
                        self.recheck.append((seq,stamp,expiry,tolerance))
            poses = h.freed.snapshot() if h.freed else []
            times = [s[0] for s in poses]
            pairs = match_frames([stamp for _,stamp in due],frames,h.cfg["delay"],window)
            for (seq,stamp),(j,error) in zip(due,pairs):
                rear = frames[j][0] if j is not None else None
                if rear is None:
                    self.recheck.append((seq,stamp,now+1,window))
                ok = False
                if rear is not None and times:
                    target = rear+(h.cfg.get("freed_delay",0)-h.cfg["delay"])/1000
                    ok = sample_at(poses,times,target) is not None
                self.rows.append((seq,stamp,rear,error,ok))
        elif not h:
            self.rows.extend((seq,stamp,None,None,False) for seq,stamp in due)
        while self.rows and self.rows[0][1]<now-self.lag-30:
            self.rows.popleft()
        if not self.rows:
            self.summary = {}
        elif due:
            self.summary = summarize(list(self.rows),bool(h),bool(h and h.cfg.get("freed_port")),window)
            if h:
                first = self.rows[0][0]
                self.recovered = deque(r for r in self.recovered if r[0]>=first)
                self.summary.update(late_matches=len(self.recovered),
                                    pending_rechecks=sum(r[0]>=first for r in self.recheck))
            self.summary.update(queue_overflows=overflow,wait_ms=round(self.lag*1000,2))
        return self.summary
