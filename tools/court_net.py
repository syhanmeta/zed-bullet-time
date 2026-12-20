"""Local ball and basket centre heatmaps. Training provenance in docs/COURT-MODEL.md."""
import os
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

WIDTH, HEIGHT = 640, 352
WEIGHTS = Path(os.environ.get("BT_COURT_WEIGHTS", Path(__file__).with_name("court_net.npz")))


def block(src,dst,stride=1):
    return nn.Sequential(nn.Conv2d(src,dst,3,stride,1,bias=False),
                         nn.BatchNorm2d(dst),nn.SiLU())


class CourtNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.detail = nn.Sequential(block(3,16,2),block(16,24,2),block(24,32),block(32,32))
        self.context = nn.Sequential(block(32,48,2),block(48,48),block(48,64),
                                     block(64,64),block(64,48))
        self.out = nn.Sequential(block(80,32),block(32,24),nn.Conv2d(24,2,1))
        nn.init.constant_(self.out[-1].bias,-3.)

    def forward(self,x):
        d = self.detail(x)
        c = F.interpolate(self.context(d),size=d.shape[-2:],mode="nearest")
        return self.out(torch.cat((d,c),1))


def load(path=WEIGHTS,device="cpu"):
    net = CourtNet()
    with np.load(path,allow_pickle=False) as weights:
        net.load_state_dict({k:torch.from_numpy(weights[k]) for k in weights.files})
    return net.eval().to(device)


def peaks(logits):
    scores,indices = logits.flatten(2).max(2)
    h,w = logits.shape[-2:]
    return torch.stack(((indices%w+.5)/w,(indices//w+.5)/h,scores.sigmoid()),dim=2)


@torch.inference_mode()
def locate(net,image):
    frame = np.array(image.resize((WIDTH,HEIGHT)),copy=True)
    x = torch.from_numpy(frame).to(next(net.parameters()).device).permute(2,0,1)[None]
    x = x.float()/127.5-1
    logits = net(x)
    if os.environ.get("BT_COURT_FLIP") == "1":
        mirrored = net(x.flip(3)).flip(3)
        logits[:,0] = (logits[:,0]+mirrored[:,0])*.5
    return peaks(logits)[0].tolist()
