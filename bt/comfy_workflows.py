"""ComfyUI workflow builders (API format) using only core ComfyUI nodes.

API format = ``{node_id: {"class_type": str, "inputs": {...}, "_meta": {"title": str}}}``;
a link to another node's output is ``[node_id, output_index]``.

Output slots used (core ComfyUI + optional comfyui-inpaint-nodes; mirrored in tests/fake_comfy_server.py):
    CheckpointLoaderSimple     -> MODEL 0, CLIP 1, VAE 2
    ImageOnlyCheckpointLoader  -> MODEL 0, CLIP_VISION 1, VAE 2
    UNETLoader                 -> MODEL 0
    DualCLIPLoader             -> CLIP 0
    VAELoader                  -> VAE 0
    LoadImage                  -> IMAGE 0, MASK 1     (MASK = 1 - alpha: transparent = repaint)
    FluxGuidance               -> CONDITIONING 0
    ConditioningZeroOut        -> CONDITIONING 0
    DifferentialDiffusion      -> MODEL 0
    InpaintModelConditioning   -> positive 0, negative 1, latent 2
    INPAINT_LoadInpaintModel   -> INPAINT_MODEL 0     (Acly/comfyui-inpaint-nodes: LaMa/MAT)
    INPAINT_ExpandMask         -> MASK 0
    INPAINT_InpaintWithModel   -> IMAGE 0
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
INPAINT_BACKENDS = ("sd15", "lama", "flux-fill")
DEFAULT_SD15_CKPT = "sd-v1-5-inpainting.ckpt"
DEFAULT_LAMA_MODEL = "big-lama.pt"
DEFAULT_FLUX_UNET = "flux1-fill-dev.safetensors"
DEFAULT_FLUX_CLIP1 = "clip_l.safetensors"
DEFAULT_FLUX_CLIP2 = "t5xxl_fp16.safetensors"
DEFAULT_FLUX_VAE = "ae.safetensors"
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


def lama_inpaint_workflow(
    image_name: str,
    model_name: str = DEFAULT_LAMA_MODEL,
    seed: int = 1234,
    grow_mask_by: int = 4,
    filename_prefix: str = "bt_lama",
) -> Dict[str, Any]:
    """Fast, non-hallucinating neural inpainting (LaMa/MAT via Acly/comfyui-inpaint-nodes).

    verified (comfyui-inpaint-nodes v1.5.0 nodes.py): INPAINT_LoadInpaintModel(model_name),
    INPAINT_ExpandMask(mask, grow, blur, blur_type), INPAINT_InpaintWithModel(inpaint_model,
    image, mask, seed). Runs in <1 s on 8 GB GPUs without inventing new objects.
    """
    wf: Dict[str, Any] = {
        "1": _node("INPAINT_LoadInpaintModel", "Load LaMa/MAT inpaint model", model_name=model_name),
        "2": _node("LoadImage", "Novel view (alpha 0 = hole)", image=image_name),
    }
    mask_link: Any = ["2", 1]
    if int(grow_mask_by) > 0:
        wf["3"] = _node("INPAINT_ExpandMask", "Expand hole mask", mask=["2", 1],
                        grow=int(grow_mask_by), blur=0, blur_type="gaussian")
        mask_link = ["3", 0]
    wf["4"] = _node("INPAINT_InpaintWithModel", "LaMa inpaint", inpaint_model=["1", 0],
                    image=["2", 0], mask=mask_link, seed=int(seed))
    wf["5"] = _node("SaveImage", "Save", images=["4", 0], filename_prefix=filename_prefix)
    return wf


def flux_fill_workflow(
    image_name: str,
    unet_name: str = DEFAULT_FLUX_UNET,
    clip_name1: str = DEFAULT_FLUX_CLIP1,
    clip_name2: str = DEFAULT_FLUX_CLIP2,
    vae_name: str = DEFAULT_FLUX_VAE,
    prompt: str = DEFAULT_INPAINT_PROMPT,
    seed: int = 1234,
    steps: int = 20,
    cfg: float = 1.0,
    guidance: float = 30.0,
    sampler_name: str = "euler",
    scheduler: str = "normal",
    weight_dtype: str = "default",
    noise_mask: bool = False,
    filename_prefix: str = "bt_flux_fill",
) -> Dict[str, Any]:
    """FLUX.1 Fill [dev] inpainting using only core ComfyUI nodes (target: ThinkStation P8 48 GB).

    verified (ComfyUI 0.46 nodes.py / comfy_extras/nodes_flux.py / nodes_differential_diffusion.py):
    UNETLoader -> DifferentialDiffusion -> InpaintModelConditioning(positive, negative, vae, pixels,
    mask, noise_mask) -> KSampler(cfg=1.0) -> VAEDecode -> SaveImage, with FluxGuidance(30.0) and
    ConditioningZeroOut for the negative branch.
    """
    return {
        "1": _node("UNETLoader", "Load FLUX.1 Fill UNET", unet_name=unet_name, weight_dtype=weight_dtype),
        "2": _node("DualCLIPLoader", "Load FLUX dual CLIP", clip_name1=clip_name1,
                   clip_name2=clip_name2, type="flux"),
        "3": _node("VAELoader", "Load FLUX VAE", vae_name=vae_name),
        "4": _node("LoadImage", "Novel view (alpha 0 = hole)", image=image_name),
        "5": _node("CLIPTextEncode", "Positive prompt", text=prompt, clip=["2", 0]),
        "6": _node("FluxGuidance", "FLUX Fill guidance", conditioning=["5", 0], guidance=float(guidance)),
        "7": _node("ConditioningZeroOut", "Zero negative conditioning", conditioning=["5", 0]),
        "8": _node("DifferentialDiffusion", "Differential diffusion", model=["1", 0]),
        "9": _node("InpaintModelConditioning", "Encode FLUX Fill inpaint", positive=["6", 0],
                   negative=["7", 0], vae=["3", 0], pixels=["4", 0], mask=["4", 1],
                   noise_mask=bool(noise_mask)),
        "10": _node("KSampler", "Sample", model=["8", 0], seed=int(seed), steps=int(steps),
                    cfg=float(cfg), sampler_name=sampler_name, scheduler=scheduler,
                    positive=["9", 0], negative=["9", 1], latent_image=["9", 2], denoise=1.0),
        "11": _node("VAEDecode", "Decode", samples=["10", 0], vae=["3", 0]),
        "12": _node("SaveImage", "Save", images=["11", 0], filename_prefix=filename_prefix),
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
                     ("lama_inpaint_api.json", lama_inpaint_workflow("bt_input.png")),
                     ("flux_fill_api.json", flux_fill_workflow("bt_input.png")),
                     ("sv3d_api.json", sv3d_workflow("bt_input.png"))):
        p = out / name
        with open(p, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps(wf, indent=2))
        paths.append(p)
    return paths
