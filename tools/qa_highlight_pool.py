"""Audit a consecutive series of pooled UE 5.8 render directories, in order."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def audit(folders):
    jobs = []
    refs = {}
    for folder in folders:
        meta = json.loads((folder/"import.json").read_text(encoding="utf8"))
        manifest = json.loads((folder/"runtime.json").read_text(encoding="utf8"))
        report = json.loads((folder/"render.json").read_text(encoding="utf8"))
        slot = meta["runtime_slot"]
        frames = sorted((folder/"png").glob("Fusion.*.png"))
        if not report["success"] or not frames or len(frames)!=len(manifest["plan"]):
            raise ValueError("Incomplete MRQ output")
        if meta["level"]!="/Game/OrbitRuntime58/Orbit_Persistent" or slot not in ("A","B"):
            raise ValueError("Expected a runtime slot on the persistent map")
        if jobs and (slot==jobs[-1]["slot"] or jobs[-1]["pid"]!=meta["worker_pid"]):
            raise ValueError("Worker changed or slot was not rotated")
        for name in ("mesh","material","sequence"):
            if not meta[name].startswith("/Game/OrbitRuntime58/OrbitSlot"+slot+"/"):
                raise ValueError("Unexpected slot asset")
        with Image.open(frames[len(frames)//2]) as image:
            pixels = np.array(image.convert("RGB"),dtype=np.float32)
        if pixels.shape!=(720,1280,3) or pixels.std()<1:
            raise ValueError("Invalid output frame")
        source = (manifest["source_mesh"],json.dumps(manifest["plan"],sort_keys=True))
        error = None
        if source in refs:
            error = float(np.mean(np.abs(refs[source]-pixels)))
            if error>2:
                raise ValueError("Repeated reference scene changed by more than 2 RGB levels")
        elif len(refs)<2:
            refs[source] = pixels
        jobs.append(dict(slot=slot,pid=meta["worker_pid"],frames=len(frames),
                         frame=manifest["fusion"]["frame"],repeat_mae=error))
    if len(jobs)<4 or len(refs)!=2 or not any(j["repeat_mae"] is not None for j in jobs):
        raise ValueError("Supply four or more jobs with two distinct reference scenes and a repeat")
    a,b = refs.values()
    if np.mean(np.abs(a-b))<1:
        raise ValueError("Use visibly distinct inputs to detect stale frames")
    return jobs


if __name__=="__main__":
    print(json.dumps(audit(list(map(Path,sys.argv[1:]))),indent=2))
