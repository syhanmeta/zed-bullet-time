"""Offline short gaps. Only high-score observations can define endpoints."""
from .court import overlap


class PlayerRecovery:
    # Consider competing tracks over a longer interval than we allow for recovery.
    window = .40

    def __init__(self):
        self.last = {}
        self.recovered = self.extra_samples = 0

    def finish(self,row,future):
        now = row["time"]
        candidates = row.pop("_weak")
        players = row["players"]
        present = {p["id"] for p in players}
        self.last = {i:v for i,v in self.last.items()
                     if now-v[0]<self.window and i not in present}
        expected = {}
        spans = {}
        if candidates:
            for later in future:
                for p in later["players"]:
                    i = p["id"]
                    if i not in self.last or i in expected:
                        continue
                    start,box = self.last[i]
                    span = later["time"]-start
                    if span<=self.window+1e-9:
                        spans[i] = span
                        t = (now-start)/span
                        expected[i] = [a+t*(b-a) for a,b in zip(box[:4],p["box"][:4])]
        for p in players:
            self.last[p["id"]] = now,p["box"]
        pairs = []
        for k,p in enumerate(candidates):
            box = p["box"]
            if box[3]-box[1]<.08 or any(overlap(box,x["box"])>.45 for x in players):
                continue
            for i,target in expected.items():
                score = overlap(box,target)
                if score>=.40:
                    pairs.append((score,i,k))
        occupied = [p["box"] for p in players]
        for score,i,k in sorted(pairs,reverse=True):
            if score<.55 or any(s>=score-.10 and (j==i or n==k) and (j,n)!=(i,k)
                                for s,j,n in pairs):
                continue
            box = candidates[k]["box"]
            if any(overlap(box,other)>.45 for other in occupied):
                continue
            # An ambiguous alternative still matters even if too small or too old.
            occupied.append(box)
            if box[3]-box[1]<.18 or spans[i]>.32+1e-9:
                continue
            self.extra_samples += int(not players)
            self.recovered += 1
            players.append(dict(candidates[k],id=i,recovered=True))
