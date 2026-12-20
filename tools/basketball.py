"""Experimental orange basketball proposals and local, synthetic patch classifier."""
import torch
from torch import nn


def network():
    return nn.Sequential(nn.Conv2d(3,12,3,padding=1),nn.ReLU(),nn.MaxPool2d(2),
                         nn.Conv2d(12,16,3,padding=1),nn.ReLU(),nn.MaxPool2d(2),
                         nn.Conv2d(16,16,3,padding=1),nn.ReLU(),nn.Flatten(),nn.Linear(400,1))


class BallFinder:
    def __init__(self):
        from pathlib import Path
        import numpy as np
        import cv2
        cv2.setNumThreads(1)
        self.net = network().eval()
        with np.load(Path(__file__).with_name("basketball.npz"),allow_pickle=False) as params:
            self.net.load_state_dict({k:torch.from_numpy(params[k]) for k in params})

    def find(self,image):
        import cv2
        import numpy as np
        rgb = np.asarray(image)
        h,w = rgb.shape[:2]
        hsv = cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv,(0,85,65),(21,255,255))
        mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
        contours = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[-2]
        gray = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
        # Some broadcast balls are dark brown, without a saturated orange core.
        dark = cv2.inRange(gray,0,140)
        contours = list(contours)+list(cv2.findContours(dark,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[-2])
        proposals = []
        for contour in contours:
            x,y,a,b = cv2.boundingRect(contour)
            size = max(a,b)
            if not max(5,h*.013)<=size<=h*.17 or min(a,b)<.65*size:
                continue
            fill = cv2.contourArea(contour)/(a*b)
            if fill<.42:
                continue
            cx,cy = x+a//2,y+b//2
            if min(cx,cy,w-cx,h-cy)<size:
                continue
            radius = round(.75*size)
            diag = round(.7*radius)
            r = size//5
            patch = rgb[cy-r:cy+r+1,cx-r:cx+r+1]
            red,green,blue = patch.mean(axis=(0,1))
            if not (red>60 and red-green>13 and red-blue>20 and green>blue-8 and green>.32*red):
                continue
            inner = gray[cy-r:cy+r+1,cx-r:cx+r+1].mean()
            ring = [int(gray[cy+dy,cx+dx]) for dx,dy in (
                (radius,0),(-radius,0),(0,radius),(0,-radius),
                (diag,diag),(-diag,diag),(diag,-diag),(-diag,-diag))]
            if sum(v>inner+35 for v in ring)<6:
                continue
            proposals.append((abs(.76-fill),cx,cy,size))
        if not proposals:
            return []
        items = sorted(proposals)[:48]
        patches = np.stack([cv2.resize(rgb[y-s:y+s,x-s:x+s],(20,20)) for _,x,y,s in items])
        scores = self.net(torch.from_numpy(patches).permute(0,3,1,2).float()/255).flatten().sigmoid().tolist()
        return [[(x-s/2)/w,(y-s/2)/h,(x+s/2)/w,(y+s/2)/h,p]
                for (_,x,y,s),p in zip(items,scores) if p>=.65]


if __name__=="__main__":
    import base64
    import io
    import json
    import sys
    from PIL import Image
    torch.set_num_threads(2)
    model = BallFinder()
    with torch.inference_mode():
        for line in sys.stdin:
            image = Image.open(io.BytesIO(base64.b64decode(line))).convert("RGB")
            print(json.dumps({"orange":model.find(image)}),flush=True)
