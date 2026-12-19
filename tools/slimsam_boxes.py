"""Isolated optional SlimSAM worker (run using the ComfyUI Python environment)."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def run(model_dir, image, boxes, dest):
    import torch
    from transformers import SamModel, SamProcessor
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SamModel.from_pretrained(model_dir,local_files_only=True).to(device).eval()
    processor = SamProcessor.from_pretrained(model_dir,local_files_only=True)
    source = Image.open(image).convert("RGB")
    inputs = processor(images=source,input_boxes=[boxes],return_tensors="pt").to(device)
    with torch.inference_mode():
        output = model(**inputs)
    masks = processor.image_processor.post_process_masks(
        output.pred_masks.cpu(),inputs["original_sizes"].cpu(),
        inputs["reshaped_input_sizes"].cpu())[0].numpy()
    scores = output.iou_scores[0].cpu().numpy()
    for i, group in enumerate(masks):
        for j, mask in enumerate(group):
            Image.fromarray(mask.astype(np.uint8)*255).save(dest/("sam_%02d_%d.png"%(i,j)))
    (dest/"sam_scores.json").write_text(json.dumps(scores.tolist()),encoding="utf8")


if __name__ == "__main__":
    run(sys.argv[1],sys.argv[2],json.loads(sys.argv[3]),Path(sys.argv[4]))
