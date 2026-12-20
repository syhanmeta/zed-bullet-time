"""Local review, media sampling and held-out peak classification."""
from bisect import bisect_left, bisect_right
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import uuid

import numpy as np
from PIL import Image, ImageOps

from .training_index import read_session

LABELS = {"dunk":"덩크", "shot":"슛", "block":"블록", "jump":"점프", "spike":"스파이크",
          "reject":"오탐", "pending":"미검수"}


def save(path, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        dest = Path(tmp)/path.name
        dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        dest.replace(path)


class Review:
    def __init__(self, folder):
        self.folder = folder
        header, frames, events, self.end, self.rows, self.times = read_session(folder)
        self.header = header
        self.window = header["window_seconds"]
        if not self.rows or not all(math.isfinite(t) for t in self.times) or self.window != 1:
            raise ValueError("빈 세션 또는 잘못된 시간 정보")
        self.positions = {r["seq"]:i for i,r in enumerate(self.rows)}
        self.original = {}
        self.invalid = 0
        self.labels = {}
        for item in events.values():
            event = item["event"]
            seq = event["seq"]
            if seq not in frames or frames[seq]["clock"] != event["time"]:
                self.invalid += 1
                continue
            i = self.positions[seq]
            self.original.setdefault(i, []).append(item)
            kind = event["kind"]
            result = "pending"
            if item["review"] == "rejected":
                result = "reject"
            elif item["candidate"] and item["review"] == "confirmed" and kind in LABELS:
                result = kind
            self.labels[i] = result if len(self.original[i]) == 1 else "pending"
        self.path = folder/"studio.json"
        self.key = hashlib.sha256((folder/"samples.jsonl").read_bytes()).hexdigest()
        self.raw = self.path.read_bytes() if self.path.exists() else None
        self.data = json.loads(self.raw) if self.raw is not None else dict(
            version=1, source=self.key, game=folder.name, edits={})
        if self.data["version"] != 1 or self.data["source"] != self.key:
            raise ValueError("검수본과 원본 불일치")
        for seq, kind in self.data["edits"].items():
            if kind not in LABELS:
                raise ValueError(kind)
            self.labels[self.positions[int(seq)]] = kind

    def edit(self, game, i=None, kind=None):
        game = game.strip()
        if not game or (i is not None and kind not in LABELS):
            raise ValueError("경기 ID와 분류를 확인하세요")
        if (self.path.read_bytes() if self.path.exists() else None) != self.raw:
            raise ValueError("다른 창에서 수정됨 · 다시 열어 주세요")
        edits = self.data["edits"].copy()
        if i is not None:
            edits[str(self.rows[i]["seq"])] = kind
        updated = dict(self.data, game=game, edits=edits)
        save(self.path, updated)
        self.raw = self.path.read_bytes()
        self.data = updated
        if i is not None:
            self.labels[i] = kind

    def bounds(self, i):
        t = self.times[i]
        return bisect_left(self.times,t-self.window), bisect_right(self.times,t+self.window)

    def image(self, i):
        with Image.open(self.folder/self.rows[i]["file"]) as im:
            return im.convert("RGB")

    def quality(self):
        counts = Counter(self.labels.values())
        short = sum(a == i or b == i+1 for i in self.labels for a,b in [self.bounds(i)])
        return ("  ".join("%s %d"%(v,counts[k]) for k,v in LABELS.items())+
                "\n%d장   전후 부족 %d   정점 불일치 %d   큐 누락 %d   최대 간격 %.2fs"%
                (len(self.rows),short,self.invalid,self.end["dropped"],
                 max((b-a for a,b in zip(self.times,self.times[1:])),default=0)))

    def audit(self):
        seen = set()
        broken, duplicates = [], []
        for i,row in enumerate(self.rows):
            try:
                key = hashlib.sha256(self.image(i).tobytes()).digest()
            except OSError:
                broken.append(row["seq"])
                continue
            if key in seen:
                duplicates.append(row["seq"])
            seen.add(key)
        save(self.folder/"quality.json",dict(source=self.key,broken=broken,duplicates=duplicates))
        return "손상 %d장 · 동일 픽셀 중복 %d장 · quality.json"%(len(broken),len(duplicates))

    def confirmed(self):
        for i,kind in sorted(self.labels.items()):
            if kind in ("pending","reject"):
                continue
            a,b = self.bounds(i)
            yield i,dict(session=self.folder.name,game=self.data["game"],label=kind,
                         source=self.header, seq=self.rows[i]["seq"],time=self.times[i],original=self.original.get(i,[]),
                         frames=[dict(file=r["file"],seq=r["seq"],offset_s=r["clock"]-self.times[i])
                                 for r in self.rows[a:b]])

    def export(self):
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            path = Path(temp)/"studio-confirmed.jsonl"
            count = 0
            with path.open("w",encoding="utf8") as f:
                for i,item in self.confirmed():
                    for row in item["frames"]:
                        self.image(self.positions[row["seq"]])
                    f.write(json.dumps(item,ensure_ascii=False)+"\n")
                    count += 1
            if not count:
                raise ValueError("확정된 정점이 없습니다")
            path.replace(self.folder/path.name)
            return count


def import_media(root, source, start=0):
    root.mkdir(parents=True,exist_ok=True)
    target = root/("import-"+uuid.uuid4().hex[:10])
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp)/"session"
        folder.mkdir()
        if source.is_dir():
            paths = sorted(p for p in source.iterdir() if p.suffix.lower() in (".jpg",".jpeg",".png"))
            if len(paths)>1500:
                raise ValueError("폴더당 1500장 이하로 나누세요")
            for seq,p in enumerate(paths,1):
                with Image.open(p) as im:
                    im.thumbnail((960,960))
                    ImageOps.exif_transpose(im).convert("RGB").save(folder/("%010d.jpg"%seq),quality=90)
            fps = 1
        else:
            fps = 5
            subprocess.run(["ffmpeg","-nostdin","-v","error","-ss",str(start),"-i",str(source),
                            "-t","300","-vf","fps=5,scale=960:960:force_original_aspect_ratio=decrease",
                            "-q:v","3",str(folder/"%010d.jpg")],check=True,timeout=600)
            paths = sorted(folder.glob("*.jpg"))
        if not paths:
            raise ValueError("읽을 영상 또는 이미지가 없습니다")
        with (folder/"samples.jsonl").open("w",encoding="utf8") as f:
            def emit(**row):
                f.write(json.dumps(row)+"\n")
            emit(type="session",version=1,window_seconds=1,source=source.name,start=start,fps=fps)
            for seq,p in enumerate(paths,1):
                emit(type="frame",seq=seq,clock=start+(seq-1)/fps,file="%010d.jpg"%seq,source=p.name)
            emit(type="end",saved=len(paths),dropped=0)
        folder.rename(target)
    return target


def compare(root, selected):
    """Compare nearest centroid and nearest neighbour on the same held-out game."""
    train, test = [], []
    seen = {}
    sources = {}
    for path in sorted(root.glob("*/samples.jsonl")):
        if not (path.parent/"studio.json").is_file():
            continue
        session = Review(path.parent)
        sources[path.parent.name] = session.data
        game = session.data["game"].casefold()
        for i,item in session.confirmed():
            if len(train)+len(test)>=10000:
                raise ValueError("비교 실행당 확정 정점 10,000건 이하로 나누세요")
            image = session.image(i)
            key = hashlib.sha256(image.tobytes()).digest()
            if seen.setdefault(key,game) != game:
                raise ValueError("경기 간 동일 이미지 · 경기 ID 확인")
            x = np.asarray(image.resize((12,12)),dtype=np.float32).flatten()/255
            (test if game == selected.casefold() else train).append((x,item["label"],game))
    classes = sorted({k for _,k,_ in train})
    if len(classes)<2 or not test or any(k not in classes for _,k,_ in test):
        raise ValueError("다른 경기에서 두 분류 이상과 평가할 모든 분류를 확정하세요")
    x = np.stack([v for v,_,_ in train])
    y = np.array([k for _,k,_ in train])
    centers = np.stack([x[y==k].mean(axis=0) for k in classes])
    result = dict(sessions=sources, game=selected, training_games=sorted({g for _,_,g in train}),
                  train=len(train),test=len(test),scores={},confusion={})
    for name,features,labels in (("centroid",centers,classes),("1NN",x,y)):
        pairs = Counter()
        for v,k,_ in test:
            pred = labels[np.argmin(np.sum((features-v)**2,axis=1))]
            pairs[k,str(pred)] += 1
        result["scores"][name] = sum(n for (a,b),n in pairs.items() if a==b)/len(test)
        result["confusion"][name] = {a+" → "+b:n for (a,b),n in pairs.items()}
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp)/"model"
        folder.mkdir()
        np.savez(folder/"model.npz",centers=centers,classes=classes,x=x,y=y)
        save(folder/"metrics.json",result)
        folder.rename(root/("run-"+uuid.uuid4().hex[:10]))
    return result
