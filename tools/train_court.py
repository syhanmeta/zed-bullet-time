"""Local supervised training. Invoke from the project root with detector Python."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor
import cv2
import numpy as np
import torch
from court_net import CourtNet, HEIGHT, WIDTH, peaks, load


def dataset(path,split,device):
    import random
    with ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if n.startswith("yolo/") and n.endswith(".jpg"))
        games = sorted({Path(n).stem.split("_")[0] for n in names})
        if len(games)!=60:
            raise ValueError("expected 60 E-BARD games")
        random.Random(42).shuffle(games)
        selected = {"train":games[:48],"valid":games[48:54],"test":games[54:]}[split]
        names = [n for n in names if Path(n).stem.split("_")[0] in selected]

        def read(name):
            im = cv2.imdecode(np.frombuffer(z.read(name),np.uint8),cv2.IMREAD_COLOR)
            im = cv2.resize(im,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA)
            labels = np.full((2,2),-1,np.float32)
            for line in z.read(name.replace("/images/","/labels/")[:-4]+".txt").splitlines():
                cls,x,y,w,h = map(float,line.split())
                if cls in (0,1):
                    labels[int(cls)] = x,y
            return cv2.cvtColor(im,cv2.COLOR_BGR2RGB),labels

        with ThreadPoolExecutor(6) as pool:
            images,labels = zip(*pool.map(read,names))
    print(split,len(images),flush=True)
    return torch.from_numpy(np.stack(images)).to(device),torch.from_numpy(np.stack(labels)).to(device)


def local_frames(folders,device):
    images,targets = [],[]
    for folder in folders:
        if not folder.is_dir():
            raise ValueError("Expected a CourtLabels folder")
        for annotation in sorted(folder.glob("*.json")):
            row = json.loads(annotation.read_text(encoding="utf8"))
            points = []
            for key in ("ball","hoop"):
                p = row[key]
                if p is not None and (len(p)!=2 or not all(0<=v<=1 for v in p)):
                    raise ValueError("Invalid coordinates in "+str(annotation))
                points.append([-1,-1] if p is None else p)
            buf = np.frombuffer(annotation.with_suffix(".jpg").read_bytes(),np.uint8)
            rgb = cv2.cvtColor(cv2.imdecode(buf,cv2.IMREAD_COLOR),cv2.COLOR_BGR2RGB)
            images.append(cv2.resize(rgb,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA))
            targets.append(points)
    if not images:
        raise ValueError("No labelled frames")
    return torch.from_numpy(np.stack(images)).to(device),torch.tensor(targets,dtype=torch.float32,device=device)


def evaluate(model,x,y):
    model.eval()
    with torch.inference_mode():
        outputs = torch.cat([peaks(model(norm(part))) for part in x.split(16)])
    errors = ((outputs[:,:,:2]-y[:,:,:2])*y.new_tensor([WIDTH,HEIGHT])).norm(dim=-1)
    valid = y[:,:,0]>=0
    correct = valid & (errors<=y.new_tensor([8,14]))
    rows = []
    for j in range(2):
        scores = []
        for cutoff in (.15,.25,.35,.45,.55,.65,.75,.85,.9):
            pred = outputs[:,j,2]>=cutoff
            tp = int((pred&correct[:,j]).sum())
            p,n = int(pred.sum()),int(valid[:,j].sum())
            scores.append(dict(threshold=cutoff,tp=tp,fp=p-tp,fn=n-tp,
                               precision=round(tp/max(p,1),4),recall=round(tp/max(n,1),4),
                               f1=round(2*tp/max(n+p,1),4)))
        rows.append(scores)
    return rows


def norm(x):
    return x.permute(0,3,1,2).float()/127.5-1


def train(args):
    torch.manual_seed(42)
    torch.set_num_threads(3)
    cv2.setNumThreads(1)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    args.out.mkdir(parents=True,exist_ok=False)
    model = CourtNet().to(device,memory_format=torch.channels_last)
    x,y = dataset(args.data,"train",device)
    if args.extra:
        extra,labels = local_frames(args.extra,device)
        x,y = torch.cat((x,extra)),torch.cat((y,labels))
    vx,vy = dataset(args.data,"valid",device)
    optimizer = torch.optim.AdamW(model.parameters(),lr=.002)
    scheduler = torch.optim.lr_scheduler.OneCycleLR(optimizer,max_lr=.003,epochs=args.epochs,
                    steps_per_epoch=(len(x)+15)//16,pct_start=.12)
    grid_y,grid_x = torch.meshgrid(torch.arange(HEIGHT//4,device=device),
                                  torch.arange(WIDTH//4,device=device),indexing="ij")
    best = -1
    for epoch in range(args.epochs):
        model.train()
        for ids in torch.randperm(len(x),device=device).split(16):
            inp = norm(x[ids])
            batch = y[ids]
            # Flip both the image and centres. Missing centres stay outside the image.
            if torch.rand(()).item()<.5:
                inp = inp.flip(3)
                batch[:,:,0] = 1-batch[:,:,0]
            inp = inp*torch.empty(len(ids),1,1,1,device=device).uniform_(.8,1.2)
            inp = inp+torch.empty(len(ids),3,1,1,device=device).uniform_(-.14,.14)
            cx = batch[:,:,0,None,None]*(WIDTH//4)-.5
            cy = batch[:,:,1,None,None]*(HEIGHT//4)-.5
            dist = (grid_x-cx).square()+(grid_y-cy).square()
            weight = torch.exp(-dist/2)
            pos = dist<=.6
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device,dtype=torch.float16,enabled=device=="cuda"):
                logits = model(inp)
            prob = logits.float().sigmoid().clamp(1e-6,1-1e-6)
            loss = -torch.where(pos,(1-prob)**2*prob.log(),
                    (1-weight)**4*prob.square()*torch.log1p(-prob)).sum()/len(ids)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),10.)
            optimizer.step()
            scheduler.step()
        results = evaluate(model,vx,vy)
        metrics = [max(k,key=lambda m:m['f1']) for k in results]
        print(epoch+1,round(loss.item(),4),metrics,flush=True)
        score = sum(m['f1'] for m in metrics)
        if score>best:
            best = score
            np.savez_compressed(args.out/'court_net.npz',
                                **{k:v.cpu().numpy() for k,v in model.state_dict().items()})
            (args.out/'valid.json').write_text(json.dumps(results,indent=2))
    tx,ty = dataset(args.data,"test",device)
    results = evaluate(load(args.out/'court_net.npz',device),tx,ty)
    (args.out/'test.json').write_text(json.dumps(results,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--data",type=Path)
    p.add_argument("--extra",type=Path,action="append")
    p.add_argument("--review",type=Path,action="append")
    p.add_argument("--weights",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--epochs",type=int,default=20)
    args = p.parse_args()
    if args.review:
        if args.extra or args.data:
            p.error("Review a separate set without --extra or --data")
        args.out.mkdir(parents=True,exist_ok=False)
        torch.set_num_threads(3)
        model = load(args.weights) if args.weights else load()
        result = evaluate(model,*local_frames(args.review,"cpu"))
        (args.out/"review.json").write_text(json.dumps(result,indent=2),encoding="utf8")
        print([next(m for m in scores if m["threshold"]==.55) for scores in result])
    elif args.data and args.epochs>0 and not args.weights:
        train(args)
    else:
        p.error("Specify --data for training or --review for evaluation")
