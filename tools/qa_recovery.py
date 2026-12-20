"""Compare player recovery and simulated zone filtering on saved pose tracks."""
import argparse
from collections import Counter
import csv
from itertools import zip_longest
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.qa_player_ids import frames
from bt.association import assign
from bt.court import overlap
from bt.court_suggest import suggest
from bt.court_zone import inside,polygon


def size(box):
    h = box[3]-box[1]
    return "small" if h<.18 else "medium" if h<.3 else "large"


def measure(tracks,labels,zone):
    stats = Counter()
    for line,target in zip_longest(tracks,frames(labels)):
        if line is None or target is None:
            raise ValueError("expected dense labels and tracks of equal length")
        sample,truth = target
        index,found = next(frames([line]))
        if sample!=index:
            raise ValueError("different sample numbers")
        restored = {p["id"] for p in json.loads(line)["players"] if p.get("recovered")}
        actual = list(truth.values())
        crowded = any(overlap(a,b)>=.15 for i,a in enumerate(actual) for b in actual[:i])
        group = "overlap" if crowded else "clear"
        for region in ("full","suggested"):
            for mode in ("base","recovered"):
                keys = [k for k,box in found.items() if (mode=="recovered" or k not in restored)
                        and (region=="full" or inside(zone,box))]
                scores = [[overlap(a,found[k]) for k in keys] for a in actual]
                pairs = assign([[1-s if s>=.5 else None for s in row] for row in scores])
                used = set(pairs.values())
                for i,a in enumerate(actual):
                    stats[region,mode,group,size(a),"tp" if i in pairs else "fn"] += 1
                for j,k in enumerate(keys):
                    bucket = region,mode,group,size(found[k])
                    if j not in used:
                        stats[bucket+("fp",)] += 1
                    if k in restored:
                        stats[bucket+("matched_recovery" if j in used else "false_recovery",)] += 1
    return stats


def export(folders,output):
    fields = ["tp","fp","fn","matched_recovery","false_recovery"]
    rows = []
    for folder in folders:
        path = folder/"tracks.jsonl"
        with path.open(encoding="utf-8-sig") as f:
            zone = polygon(suggest(f))
        with path.open(encoding="utf-8-sig") as f,(folder.parent/"truth.jsonl").open(encoding="utf-8-sig") as g:
            stats = measure(f,g,zone)
        for key in sorted({k[:4] for k in stats}):
            rows.append([folder.parent.name,zone[0][1],*key,*[stats[key+(field,)] for field in fields]])
    with output.open("x",encoding="utf-8-sig",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["clip","suggested_top","region","mode","scene","height",*fields])
        writer.writerows(rows)


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folders",nargs="+",type=Path)
    p.add_argument("--output",required=True,type=Path)
    args = p.parse_args()
    export(args.folders,args.output)
