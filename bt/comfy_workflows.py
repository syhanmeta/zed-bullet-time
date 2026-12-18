"""ComfyUI workflow builders (API format) using only core ComfyUI nodes.

API format = ``{node_id: {"class_type": str, "inputs": {...}, "_meta": {"title": str}}}``;
a link to another node's output is ``[node_id, output_index]``.

Output slots used (core ComfyUI; also mirrored in tests/fake_comfy_server.py):
    CheckpointLoaderSimple     -> MODEL 0, CLIP 1, VAE 2
    ImageOnlyCheckpointLoader  -> MODEL 0, CLIP_VISION 1, VAE 2
    LoadImage                  -> IMAGE 0, MASK 1     (MASK = 1 - alpha: transparent = repaint)
    SV3D_Conditioning          -> positive 0, negative 1, latent 2
    VideoTriangleCFGGuidance   -> MODEL 0             (VideoLinearCFGGuidance: same signature)

verified (ComfyUI master, Dec 2026):
  nodes.py: CheckpointLoaderSimple(ckpt_name) -> (MODEL, CLIP, VAE); LoadImage(image) -> (IMAGE, MASK)
    with ``mask = 1. - alpha``; CLIPTextEncode(text, clip); VAEEncodeForInpaint(pixels, vae, mask,
    grow_mask_by); KSampler(model, seed, steps, cfg, sampler_name, scheduler, positive, negative,
    latent_image, denoise); VAEDecode(samples, vae); SaveImage(images, filename_prefix).
  comfy/samplers.py: "euler" in KSAMPLER_NAMES; "normal", "karras" in SCHEDULER_HANDLERS.
  comfy_extras/nodes_video_model.py: ImageOnlyCheckpointLoader(ckpt_name) -> (MODEL, CLIP_VISION, VAE);
    Video{Linear,Triangle}CFGGuidance(model, min_cfg) -> (MODEL,).
  comfy_extras/nodes_stable3d.py: SV3D_Conditioning(clip_vision, init_image, vae, width, height,
    video_frames, elevation) -> (positive, negative, latent).

SV3D guidance: Stability's reference sampler for sv3d_u (generative-models
scripts/sampling/configs/sv3d_u.yaml) uses ``TrianglePredictionGuider(max_scale=2.5, min_scale=1.0)``:
CFG is lowest on the first and last frames (next to / at the input view) and highest on the far
side. ComfyUI's VideoTriangleCFGGuidance computes exactly that wave (cfg at mid-orbit, min_cfg at
both ends); VideoLinearCFGGuidance instead ramps min_cfg -> cfg so the input-view frame got the
*highest* guidance. Hence the triangle node is the default.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_INPAINT_PROMPT = (
    "seamless continuation of the surrounding scene, same lighting and colours, "
    "photorealistic, sharp, consistent perspective"
)
DEFAULT_INPAINT_NEGATIVE = (
    "people, person, extra limbs, duplicate, text, watermark, logo, frame, border, "
    "blurry, smeared, artifacts, low quality"
)
GUIDANCE_NODES = {
    "triangle": ("VideoTriangleCFGGuidance", "Triangle CFG over frames (min at the input view)"),
    "linear": ("VideoLinearCFGGuidance", "Linear CFG over frames"),
}


def _node(class_type: str, title: str, **inputs: Any) -> Dict[str, Any]:
    return {"class_type": class_type, "inputs": inputs, "_meta": {"title": title}}


def inpaint_workflow(
    image_name: str,
    ckpt_name: str = "sd-v1-5-inpainting.ckpt",
    prompt: str = DEFAULT_INPAINT_PROMPT,
    negative: str = DEFAULT_INPAINT_NEGATIVE,
    seed: int = 1234,
    steps: int = 25,
    cfg: float = 7.0,
    sampler_name: str = "euler",
    scheduler: str = "normal",
    grow_mask_by: int = 8,
    filename_prefix: str = "bt_inpaint",
) -> Dict[str, Any]:
    """Classic SD inpainting: the uploaded RGBA's transparent pixels get repainted."""
    return {
        "1": _node("CheckpointLoaderSimple", "Load inpainting checkpoint", ckpt_name=ckpt_name),
        "2": _node("LoadImage", "Novel view (alpha 0 = hole)", image=image_name),
        "3": _node("CLIPTextEncode", "Positive prompt", text=prompt, clip=["1", 1]),
        "4": _node("CLIPTextEncode", "Negative prompt", text=negative, clip=["1", 1]),
        "5": _node("VAEEncodeForInpaint", "Encode for inpaint", pixels=["2", 0], vae=["1", 2],
                   mask=["2", 1], grow_mask_by=int(grow_mask_by)),
        "6": _node("KSampler", "Sample", model=["1", 0], seed=int(seed), steps=int(steps), cfg=float(cfg),
                   sampler_name=sampler_name, scheduler=scheduler, positive=["3", 0], negative=["4", 0],
                   latent_image=["5", 0], denoise=1.0),
        "7": _node("VAEDecode", "Decode", samples=["6", 0], vae=["1", 2]),
        "8": _node("SaveImage", "Save", images=["7", 0], filename_prefix=filename_prefix),
    }


def sv3d_workflow(
    image_name: str,
    ckpt_name: str = "sv3d_u.safetensors",
    video_frames: int = 21,
    elevation: float = 0.0,
    width: int = 576,
    height: int = 576,
    seed: int = 1234,
    steps: int = 20,
    cfg: float = 2.5,
    min_cfg: float = 1.0,
    sampler_name: str = "euler",
    scheduler: str = "karras",
    filename_prefix: str = "bt_sv3d",
    guidance: str = "triangle",
) -> Dict[str, Any]:
    """Stable Video 3D: one object image (white background) -> ``video_frames`` orbit views.

    ``elevation`` only conditions sv3d_p checkpoints (ComfyUI's SV3D_u model ignores it).
    ``guidance``: "triangle" (default, matches Stability's reference guider) or "linear".
    """
    if guidance not in GUIDANCE_NODES:
        raise ValueError("guidance must be one of %s" % sorted(GUIDANCE_NODES))
    g_class, g_title = GUIDANCE_NODES[guidance]
    return {
        "1": _node("ImageOnlyCheckpointLoader", "Load SV3D", ckpt_name=ckpt_name),
        "2": _node("LoadImage", "Object on white", image=image_name),
        "3": _node("SV3D_Conditioning", "SV3D conditioning", clip_vision=["1", 1], init_image=["2", 0],
                   vae=["1", 2], width=int(width), height=int(height), video_frames=int(video_frames),
                   elevation=float(elevation)),
        "4": _node(g_class, g_title, model=["1", 0], min_cfg=float(min_cfg)),
        "5": _node("KSampler", "Sample", model=["4", 0], seed=int(seed), steps=int(steps), cfg=float(cfg),
                   sampler_name=sampler_name, scheduler=scheduler, positive=["3", 0], negative=["3", 1],
                   latent_image=["3", 2], denoise=1.0),
        "6": _node("VAEDecode", "Decode", samples=["5", 0], vae=["1", 2]),
        "7": _node("SaveImage", "Save orbit frames", images=["6", 0], filename_prefix=filename_prefix),
    }


def dump_workflows(out_dir) -> List[Path]:
    """Write the default workflows (placeholder image name) for loading/inspection in ComfyUI."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, wf in (("inpaint_api.json", inpaint_workflow("bt_input.png")),
                     ("sv3d_api.json", sv3d_workflow("bt_input.png"))):
        p = out / name
        p.write_text(json.dumps(wf, indent=2), encoding="utf-8")
        paths.append(p)
    return paths
