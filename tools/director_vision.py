"""Local torchvision worker. Reads one JPEG per request, never stores the camera feed."""
import base64
import io
import json
import sys
from pathlib import Path

import torch
import torchvision
from PIL import Image


def main():
    torch.set_num_threads(3)
    weights = torchvision.models.detection.SSDLite320_MobileNet_V3_Large_Weights.DEFAULT
    checkpoint = Path(torch.hub.get_dir())/"checkpoints"/weights.url.split("/")[-1]
    if not checkpoint.is_file():
        raise FileNotFoundError("install SSDLite weights first")
    model = torchvision.models.detection.ssdlite320_mobilenet_v3_large(weights=weights).eval()
    prepare = weights.transforms()
    with torch.inference_mode():
        for line in sys.stdin:
            image = Image.open(io.BytesIO(base64.b64decode(line))).convert("RGB")
            result = model([prepare(image)])[0]
            boxes = {"players":[],"balls":[]}
            for box,score,category in zip(result["boxes"].tolist(), result["scores"].tolist(),
                                          result["labels"].tolist()):
                if (category==1 and score>=.42) or (category==37 and score>=.22):
                    x,y,r,b = box
                    boxes["players" if category==1 else "balls"].append(
                        [x/image.width,y/image.height,r/image.width,b/image.height,score])
            print(json.dumps(boxes),flush=True)


if __name__=="__main__":
    main()
