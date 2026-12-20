"""Train a tiny patch classifier locally on procedural examples. No external data."""
from pathlib import Path
import random
import cv2
import numpy as np
import torch
from basketball import network


def example(rng, positive):
    r = rng.randint
    # Background fragments, jersey/floor colours and partial occlusions.
    def colour():
        return tuple(r(12,245) for _ in range(3))

    a = np.full((40,40,3),colour(),np.uint8)
    for _ in range(r(2,12)):
        cv2.rectangle(a,(r(0,39),r(0,39)),(r(0,39),r(0,39)),colour(),-1)
    v = r(85,235)
    orange = (v,int(v*rng.uniform(.37,.73)),int(v*rng.uniform(.13,.48)))
    x,y = r(17,23),r(17,23)
    rad = r(8,13)
    kind = 0 if positive else r(1,6)
    if kind==1:
        cv2.rectangle(a,(x-rad,y-r(3,12)),(x+rad,y+r(4,16)),orange,-1)
    elif kind==2:
        cv2.line(a,(0,y),(39,r(8,32)),orange,r(2,10))
    elif kind==3:  # head above a jersey
        cv2.ellipse(a,(x,y),(rad-2,rad+1),0,0,360,orange,-1)
        cv2.ellipse(a,(x,y-4),(rad,rad-2),0,180,360,(25,21,20),-1)
        cv2.rectangle(a,(0,y+rad-1),(39,39),colour(),-1)
    elif kind==4:
        cv2.ellipse(a,(x,y),(rad,r(2,6)),r(0,180),0,360,orange,-1)
    elif kind==5:
        cv2.circle(a,(x,y),rad,colour(),-1)
    elif kind==0:
        cv2.circle(a,(x,y),rad,orange,-1)
        dark = tuple(int(c*rng.uniform(.3,.7)) for c in orange)
        angle = r(0,179)
        for offset in (0,90):
            cv2.ellipse(a,(x,y),(rad-1,r(1,5)),angle+offset,0,180,dark,r(1,2))
        cv2.ellipse(a,(x,y),(rad,rad),0,20,150,dark,1)
    if r(0,4)==0:
        cv2.rectangle(a,(0,0),(r(5,13),39),colour(),-1)
    s = r(10,30)
    return cv2.resize(cv2.resize(a,(s,s),interpolation=cv2.INTER_AREA),(20,20))


def main():
    torch.set_num_threads(3)
    torch.manual_seed(41)
    rng = random.Random(41)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = network().to(device)
    opt = torch.optim.AdamW(model.parameters(),lr=.003)
    data = torch.tensor(np.stack([example(rng,i%3==0) for i in range(24000)]),device=device)
    data = data.permute(0,3,1,2).float()/255
    labels = (torch.arange(len(data),device=device)%3==0).float()
    for epoch in range(12):
        for ids in torch.randperm(22000,device=device).split(128):
            loss = torch.nn.functional.binary_cross_entropy_with_logits(model(data[ids]).flatten(),labels[ids])
            opt.zero_grad()
            loss.backward()
            opt.step()
    with torch.no_grad():
        p = model(data[22000:]).flatten().sigmoid()>.97
        y = labels[22000:]>0
        print("Synthetic holdout TP FP FN TN",*[int(z.sum()) for z in (p&y,p&~y,~p&y,~p&~y)])
    np.savez_compressed(Path(__file__).with_name("basketball.npz"),
                        **{k:v.cpu().numpy() for k,v in model.state_dict().items()})


if __name__=="__main__":
    main()
