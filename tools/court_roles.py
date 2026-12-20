"""Optional local player/referee classifier. A high score means referee."""
import os
from pathlib import Path

import numpy as np
import torch
from torch import nn


def network():
    layers = []
    prev = 3
    for channels in (16,32,48,64):
        layers.extend([nn.Conv2d(prev,channels,3,padding=1,bias=False),
                       nn.BatchNorm2d(channels),nn.ReLU(),nn.MaxPool2d(2)])
        prev = channels
    return nn.Sequential(*layers,nn.Flatten(),nn.Linear(64*4*2,1))


def crop(rgb,box):
    import cv2
    h,w = rgb.shape[:2]
    x,y,r,b = box[:4]
    left,top = max(0,int(w*x)),max(0,int(h*y))
    right,bottom = min(w,round(w*r)),min(h,round(h*b))
    if right-left<5 or bottom-top<16:
        return None
    return cv2.resize(rgb[top:bottom,left:right],(32,64),interpolation=cv2.INTER_LINEAR)


def normalized(x):
    return x.permute(0,3,1,2).float()/127.5-1


class Roles:
    def __init__(self,device):
        self.device = device
        self.net = network()
        with np.load(Path(os.environ["BT_ROLE_WEIGHTS"]),allow_pickle=False) as data:
            self.net.load_state_dict({k:torch.from_numpy(data[k]) for k in data.files})
        self.net.to(device).eval()

    @torch.inference_mode()
    def score(self,image,boxes):
        rgb = np.asarray(image)
        patches = [crop(rgb,b) for b in boxes]
        valid = [i for i,p in enumerate(patches) if p is not None]
        output = [None]*len(boxes)
        if valid:
            x = torch.from_numpy(np.stack([patches[i] for i in valid])).to(self.device)
            values = self.net(normalized(x)).flatten().sigmoid().tolist()
            for i,p in zip(valid,values):
                output[i] = p
        return output
