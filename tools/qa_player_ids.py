"""Compare annotated sample IDs with Orbit tracks.jsonl (normalized boxes)."""
import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.association import assign
from bt.court import overlap


def frames(stream):
    last = 0
    for line in stream:
        row = json.loads(line)
        sample = row["sample"]
        if type(sample)!=int or sample<=last:
            raise ValueError("samples must be positive and strictly increasing")
        last = sample
        players = {}
        for player in row["players"]:
            key = player["id"]
            if type(key) not in (str,int) or key in players:
                raise ValueError("invalid or duplicate ID")
            box = player["box"][:4]
            if len(box)!=4 or not all(math.isfinite(v) for v in box) or not (
                    0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1):
                raise ValueError("invalid box")
            players[key] = box
        yield sample,players


def compare(tracks,labels):
    truth = iter(frames(labels))
    target = next(truth,None)
    if target is None:
        raise ValueError("empty annotations")
    tp = fp = fn = switches = samples = 0
    previous = {}
    for sample,found in frames(tracks):
        if not target or target[0]>sample:
            continue
        if target[0]!=sample:
            raise ValueError("missing annotated sample")
        actual = target[1]
        ious = [[overlap(a,b) for b in found.values()] for a in actual.values()]
        matches = assign([[1-i if i>=.5 else None for i in row] for row in ious])
        for i,j in matches.items():
            key,observed = list(actual)[i],list(found)[j]
            switches += key in previous and previous[key]!=observed
            previous[key] = observed
        samples += 1
        tp += len(matches)
        fp += len(found)-len(matches)
        fn += len(actual)-len(matches)
        target = next(truth,None)
    if target:
        raise ValueError("missing annotated sample")
    return dict(samples=samples,tp=tp,fp=fp,fn=fn,id_switches=switches)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tracks",type=Path)
    parser.add_argument("labels",type=Path)
    args = parser.parse_args()
    with args.tracks.open(encoding="utf-8-sig") as tracks,args.labels.open(encoding="utf-8-sig") as labels:
        print(json.dumps(compare(tracks,labels)))
