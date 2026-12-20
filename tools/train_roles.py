"""Train the optional role classifier on the E-BARD game split."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
from zipfile import ZipFile

import cv2
import torch
import numpy as np
from court_roles import crop,network,normalized


def prepare(path,device):
    with ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if n.startswith("yolo/") and n.endswith(".jpg"))
        games = sorted({Path(n).stem.split("_")[0] for n in names})
        if len(games)!=60:
            raise ValueError("expected 60 games")
        random.Random(42).shuffle(games)
        samples = [[],[],[]]
        def read(name):
            game = games.index(Path(name).stem.split("_")[0])
            im = cv2.imdecode(np.frombuffer(z.read(name),np.uint8),cv2.IMREAD_COLOR)
            im = cv2.resize(im,(640,360),interpolation=cv2.INTER_AREA)
            im = cv2.imdecode(cv2.imencode(".jpg",im,[cv2.IMWRITE_JPEG_QUALITY,85])[1],cv2.IMREAD_COLOR)
            rgb = cv2.cvtColor(im,cv2.COLOR_BGR2RGB)
            records = []
            for line in z.read(name.replace("/images/","/labels/")[:-4]+".txt").splitlines():
                cls,x,y,w,h = map(float,line.split())
                if cls not in (2,3):
                    continue
                patch = crop(rgb,[x-w/2,y-h/2,x+w/2,y+h/2])
                if patch is not None:
                    records.append((patch,int(cls==3)))
            return (0 if game<48 else 1 if game<54 else 2),records
        with ThreadPoolExecutor(5) as pool:
            for i,records in pool.map(read,names):
                samples[i].extend(records)
    for rows in samples:
        x,y = zip(*rows)
        yield torch.from_numpy(np.stack(x)).to(device),torch.tensor(y,device=device).float()


@torch.inference_mode()
def metrics(net,frames,target):
    net.eval()
    scores = torch.cat([net(normalized(x)).flatten().sigmoid() for x in frames.split(128)])
    ref = target.bool()
    output = []
    for threshold in (.5,.7,.8,.9,.95,.98,.99):
        pred = scores>=threshold
        tp,fp,fn,tn = [int(v.sum()) for v in (pred&ref,pred&~ref,~pred&ref,~pred&~ref)]
        output.append(dict(threshold=threshold,tp=tp,fp=fp,fn=fn,tn=tn,
                           precision=tp/max(1,tp+fp),recall=tp/max(1,tp+fn)))
    return output


def train(data,out):
    out.mkdir(parents=True,exist_ok=False)
    torch.manual_seed(42)
    torch.set_num_threads(3)
    cv2.setNumThreads(1)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    (x,y),valid,test = prepare(data,device)
    print("samples",len(y),len(valid[1]),len(test[1]),flush=True)
    net = network().to(device)
    opt = torch.optim.AdamW(net.parameters(),lr=.002)
    best = -1e10
    for epoch in range(18):
        net.train()
        for idx in torch.randperm(len(y),device=device).split(128):
            z = normalized(x[idx])
            if torch.rand(()).item()<.5:
                z = z.flip(3)
            # Slight translation simulates imperfect person boxes.
            z = torch.roll(z,(int(torch.randint(-3,4,())),int(torch.randint(-2,3,()))),(2,3))
            z = z*torch.empty(len(z),1,1,1,device=device).uniform_(.8,1.2)
            z += torch.empty(len(z),3,1,1,device=device).uniform_(-.15,.15)
            opt.zero_grad(set_to_none=True)
            loss = torch.nn.functional.binary_cross_entropy_with_logits(net(z).flatten(),y[idx])
            loss.backward()
            opt.step()
        val = metrics(net,*valid)
        metric = val[3]
        score = metric["tp"]-5*metric["fp"]
        if score>best:
            best = score
            np.savez_compressed(out/"roles.npz",**{k:v.cpu().numpy() for k,v in net.state_dict().items()})
            (out/"valid.json").write_text(json.dumps(val,indent=2))
        print(epoch+1,metric,flush=True)
    with np.load(out/"roles.npz",allow_pickle=False) as weights:
        net.load_state_dict({k:torch.from_numpy(weights[k]) for k in weights.files})
    scores = metrics(net,*test)
    (out/"test.json").write_text(json.dumps(scores,indent=2))
    print("test",scores[3])


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a = p.parse_args()
    train(a.data,a.out)
