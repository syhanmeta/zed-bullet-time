"""Local torchvision worker. Reads one JPEG per request, never stores the camera feed."""
import base64
import io
import json
import os
import sys
from pathlib import Path

import torch
import torchvision
from PIL import Image


sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bt.court import merge, regions, restore


def infer(model,prepare,image,finder):
    crops = list(regions(*image.size)) if finder else [(0,0,*image.size)]
    device = next(model.parameters()).device
    results = model([prepare(image.crop(c)).to(device) for c in crops])
    boxes = {"players":[],"balls":[]}
    for crop,result in zip(crops,results):
        for box,score,category in zip(result["boxes"].tolist(),result["scores"].tolist(),
                                      result["labels"].tolist()):
            if (category==1 and score>=.42) or (category==37 and score>=.22):
                if finder and ((crop[0] and box[0]<2) or
                               (crop[2]<image.width and box[2]>crop[2]-crop[0]-2)):
                    continue
                boxes["players" if category==1 else "balls"].append(restore(box+[score],crop,image.size))
    if finder:
        boxes = {key:merge(value) for key,value in boxes.items()}
        from court_net import locate
        boxes["centres"] = locate(finder,image)
    return boxes


def main():
    torch.set_num_threads(3)
    weights = torchvision.models.detection.SSDLite320_MobileNet_V3_Large_Weights.DEFAULT
    checkpoint = Path(torch.hub.get_dir())/"checkpoints"/weights.url.split("/")[-1]
    if not checkpoint.is_file():
        raise FileNotFoundError("install SSDLite weights first")
    model = torchvision.models.detection.ssdlite320_mobilenet_v3_large(weights=weights).eval()
    prepare = weights.transforms()
    finder = None
    if "--court" in sys.argv:
        from court_net import load
        from court_motion import JointFlow, backboard
        import numpy as np
        seeds = os.environ.get("BT_COURT_JOINTS")
        flow = JointFlow(json.loads(seeds) if seeds else {})
        if torch.cuda.is_available():
            model.cuda()
        finder = load(device=next(model.parameters()).device)
    with torch.inference_mode():
        for line in sys.stdin:
            image = Image.open(io.BytesIO(base64.b64decode(line))).convert("RGB")
            boxes = infer(model,prepare,image,finder)
            if finder:
                gray = np.asarray(image.convert("L"))
                boxes["backboard"] = backboard(gray,boxes["centres"][1])
                boxes["joints"] = flow.update(gray)
            print(json.dumps(boxes),flush=True)


if __name__=="__main__":
    main()
