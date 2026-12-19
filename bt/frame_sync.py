"""Map independent media clocks into local monotonic seconds, without assuming equal FPS."""
from collections import deque
from statistics import median
import math


class MediaClock:
    def __init__(self):
        self.offsets = deque(maxlen=120)
        self.last = self.media = self.offset = None
        self.fallbacks = 0

    def map(self,arrival,pts):
        # The lower decile filters decoder stalls. Limit correction to avoid jumping
        # to an early/late packet when the rolling window changes.
        valid = pts is not None and math.isfinite(pts) and pts>=0
        if valid and self.media is not None and pts<=self.media:
            valid = False
        if valid:
            delta = arrival-pts
            if self.offset is None or abs(delta-self.offset)>.5:
                self.offsets.clear()
                self.offset = delta
            self.offsets.append(delta)
            target = sorted(self.offsets)[len(self.offsets)//10]
            self.offset += max(-.0005,min(.0005,target-self.offset))
            stamp = pts+self.offset
        else:
            self.offsets.clear()
            self.offset = None
            self.fallbacks += 1
            stamp = arrival
        self.media = pts if valid else None
        if self.last is not None:
            stamp = max(self.last+.000001,stamp)
        self.last = stamp
        return stamp


def rate(times):
    steps = [b-a for a,b in zip(times,times[1:]) if b>a]
    return round(1/median(steps),3) if len(steps)>=4 else None


def limit(frames,config):
    fps = rate([f[0] for f in frames[-121:]])
    # Don't fill a dropped 60 Hz frame with a neighbour up to 40 ms away.
    return min(config["tolerance"],550/fps) if fps else config["tolerance"]


def lookahead(config):
    return max(0,config["delay"]+config["tolerance"],
               config.get("freed_delay",0)+config["tolerance"]+50 if config.get("freed_port") else 0)/1000
