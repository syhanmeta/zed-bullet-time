"""Observe successful XC commands against incoming FreeD, on one monotonic clock."""
from collections import deque
import csv
from math import hypot
from statistics import median

COLUMNS = ("seconds","camera_id","mode","pan","tilt","target_pan","target_tilt",
           "pan_error","tilt_error","age_ms","fps","state","response_ms","arrival_ms","speed")


def delta(target, actual):
    return (target-actual+180)%360-180


def measure(samples, now, motion):
    """Report encoder minus requested angle. Only measure isolated manual moves."""
    result = dict(state="waiting")
    if not samples:
        return result
    latest, fd = samples[-1]
    age = now-latest
    if age < 0 or age >= .5:
        return dict(state="stale")
    result.update(age_ms=round(age*1000,1),camera_id=fd["camera_id"],
                  pan=round(fd["pan"],3),tilt=round(fd["tilt"],3),state="idle")
    tail = [t for t,_ in samples if latest-t <= 1]
    if len(tail)>1 and tail[0]<tail[-1]:
        result["fps"] = round((len(tail)-1)/(tail[-1]-tail[0]),1)
    if not motion:
        return result
    sent,pan,tilt,mode = motion
    result.update(mode=mode,target_pan=pan,target_tilt=tilt,state="pending")
    if latest<sent:
        return result
    def error(row):
        return delta(row["pan"],pan),row["tilt"]-tilt
    ep,et = error(fd)
    result.update(pan_error=round(ep,3),tilt_error=round(et,3),state="following")
    if mode!="manual":
        return result
    # Ignore the prior direction of travel if the head was still moving at issue time.
    before = [(t,row) for t,row in samples if sent-.4<=t<sent]
    after = [(t,row) for t,row in samples if sent<=t<=sent+10]
    if len(before)<3 or before[-1][0]-before[0][0]<.15 or sent-before[-1][0]>.12:
        return dict(result,state="baseline")
    previous = None
    for t,row in before+after:
        if (row["camera_id"]!=fd["camera_id"] or
                (previous is not None and not 0<t-previous<=.15)):
            return dict(result,state="gap")
        previous = t
    start = [median(row[k] for _,row in before) for k in ("pan","tilt")]
    if any(hypot(delta(row["pan"],start[0]),row["tilt"]-start[1])>.1 for _,row in before):
        return dict(result,state="baseline")
    dx,dy = pan-start[0],tilt-start[1]
    distance = hypot(dx,dy)
    if distance<2:
        return dict(result,state="small")
    onset = arrival = None
    start_axis = end_axis = 0.
    axis = 'pan' if abs(dx)>=abs(dy) else 'tilt'
    for t,row in after:
        x,y = row["pan"]-start[0],row["tilt"]-start[1]
        progress = (dx*x+dy*y)/distance
        if progress < -.5:
            return dict(result,state="reverse")
        if progress>=.25 and onset is None:
            onset = t
            start_axis = row[axis]
        if hypot(*error(row))>.5:
            arrival = None
        elif arrival is None:
            arrival = t
            end_axis = row[axis]
        elif t-arrival>=.2 and onset is not None:
            if arrival<=onset:
                return dict(result,state="undersampled")
            result.update(response_ms=round(1000*(onset-sent),1),
                          arrival_ms=round(1000*(arrival-sent),1),
                          speed=round(abs(end_axis-start_axis)/(arrival-onset),2),
                          state="settled" if hypot(ep,et)<=.5 else "drift")
            return result
    if onset is not None:
        result["response_ms"] = round(1000*(onset-sent),1)
    result["state"] = "timeout" if now-sent>=10 else "moving" if onset else "pending"
    return result


class Observer:
    """Retain a finished measurement only for the same uninterrupted manual move."""
    def __init__(self):
        self.current = None
        self.finished = None

    def read(self, receiver, motion):
        from time import monotonic
        if motion != self.current:
            self.current = motion
            self.finished = None
        manual = motion and motion[3]=="manual"
        history = receiver.recent(12 if manual and not self.finished else 1)
        now = monotonic()
        result = measure(history,now,motion)
        if result["state"]=="settled":
            self.finished = {k:result[k] for k in ("response_ms","arrival_ms","speed","camera_id")}
        if self.finished and self.finished["camera_id"]==result.get("camera_id") and "pan_error" in result:
            result.update(self.finished)
            result["state"] = ("settled" if hypot(result["pan_error"],result["tilt_error"])<=.5
                               else "drift")
        return result


class Log:
    """Bounded, numeric-only except for the known state and mode labels."""
    def __init__(self):
        self.rows = deque(maxlen=1500)
        self.start = None

    def add(self,stamp,reading):
        if self.start is None:
            self.start = stamp
        seconds = round(stamp-self.start,3)
        if self.rows and seconds<=self.rows[-1]["seconds"]:
            return
        row = {k:reading[k] for k in COLUMNS[1:] if k in reading}
        row["seconds"] = seconds
        self.rows.append(row)

    def save(self,path):
        with open(path,"w",encoding="utf-8-sig",newline="") as stream:
            writer = csv.DictWriter(stream,fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(self.rows)
