"""LIVE-only SSDLite postprocessing. Preserve the full class normalization."""
import torch
from torchvision.ops import batched_nms, clip_boxes_to_image


def enable(model):
    original = model.postprocess_detections

    def select(head_outputs,image_anchors,image_shapes):
        scores = head_outputs["cls_logits"].softmax(dim=-1)
        # Other categories cannot displace accepted detections unless the
        # global cap (or a per-class top-k) can bind. Defer crowded batches.
        if scores.shape[-1]<=37 or model.score_thresh>=.22 or (
                (scores[:,:,1:]>=.21).sum((1,2)).max().item()>=
                min(model.detections_per_img,model.topk_candidates)):
            return original(head_outputs,image_anchors,image_shapes)
        results = []
        for logits,reg,anchors,shape in zip(scores,head_outputs["bbox_regression"],
                                            image_anchors,image_shapes):
            boxes = clip_boxes_to_image(model.box_coder.decode_single(reg,anchors),shape)
            # Gather only person and sports ball anchors. Keep original COCO
            # ids so class-specific NMS uses the same coordinate offsets.
            # Use a slightly lower shared cutoff. infer() performs the final
            # original thresholds after transfer, including float rounding.
            slot,indices = torch.where(logits[:,[1,37]].T>=.21)
            labels = 1+36*slot
            values = logits[indices,labels]
            selected = boxes[indices]
            keep = batched_nms(selected,values,labels,model.nms_thresh)
            results.append(dict(boxes=selected[keep],scores=values[keep],labels=labels[keep]))
        return results

    model.postprocess_detections = select
