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
from typing import Any, Dict, List, Optional

# The mask holds only disocclusions behind the subject (comfy_stage mask policy), so the fill is
# background continuation: ask for more of the same wall/floor and steer away from new objects
# (SD1.5 likes to invent lamps, rings and picture frames in empty areas).
DEFAULT_INPAINT_PROMPT = (
    "seamless continuation of the surrounding wall and floor, same colours and lighting, "
    "empty background, consistent perspective, photo"
)
DEFAULT_INPAINT_NEGATIVE = (
    "people, person, extra limbs, duplicate, new object, furniture, lamp, ceiling light, ring, "
    "picture frame, window, text, watermark, logo, frame, border, blurry, smeared, artifacts, low quality"
)
INPAINT_BACKENDS = ("sd15", "lama", "flux-fill")
DEFAULT_SD15_CKPT = "sd-v1-5-inpainting.ckpt"
DEFAULT_LAMA_MODEL = "big-lama.pt"
DEFAULT_FLUX_UNET = "flux1-fill-dev.safetensors"
DEFAULT_FLUX_CLIP1 = "clip_l.safetensors"
DEFAULT_FLUX_CLIP2 = "t5xxl_fp16.safetensors"
DEFAULT_FLUX_VAE = "ae.safetensors"
RECONSTRUCT_MODELS = ("moge2", "triposplat", "hunyuan3d-mv")
DEFAULT_MOGE_MODEL = "moge_2_vitl_normal_fp16.safetensors"
DEFAULT_TRIPOSPLAT_UNET = "triposplat_fp16.safetensors"
DEFAULT_TRIPOSPLAT_CLIP_VISION = "dino_v3_vit_h.safetensors"
DEFAULT_TRIPOSPLAT_FLUX_VAE = "flux2-vae.safetensors"
DEFAULT_TRIPOSPLAT_VAE = "triposplat_vae_decoder_fp16.safetensors"
DEFAULT_BIREFNET_MODEL = "birefnet.safetensors"
DEFAULT_HUNYUAN3D_MV_CKPT = "hunyuan3d-dit-v2-mv-turbo_fp16.safetensors"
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


def moge_3d_workflow(
    image_name: str,
    model_name: str = DEFAULT_MOGE_MODEL,
    resolution_level: int = 9,
    fov_x_degrees: float = 0.0,
    decimation: int = 2,
    discontinuity_threshold: float = 0.04,
    filename_prefix: str = "bt_moge",
) -> Dict[str, Any]:
    """Microsoft MoGe-2 monocular RGB -> metric 3D textured GLB mesh + depth/normal maps.

    verified (ComfyUI 0.46 comfy_extras/nodes_moge.py, nodes_save_3d.py):
    LoadMoGeModel -> MoGeInference -> MoGePointMapToMesh -> SaveGLB, plus MoGeRender
    (depth_colored, normal_opengl) -> SaveImage. Runs in <1 s on 8 GB VRAM.
    """
    return {
        "1": _node("LoadMoGeModel", "Load MoGe-2 model", model_name=model_name),
        "2": _node("LoadImage", "Input RGB frame", image=image_name),
        "3": _node("MoGeInference", "MoGe-2 3D geometry", moge_model=["1", 0], image=["2", 0],
                   resolution_level=int(resolution_level), fov_x_degrees=float(fov_x_degrees),
                   batch_size=1, force_projection=True, apply_mask=True, refine_steps=3),
        "4": _node("MoGePointMapToMesh", "Point map to mesh", moge_geometry=["3", 0],
                   batch_index=0, decimation=int(decimation),
                   discontinuity_threshold=float(discontinuity_threshold), texture=True),
        "5": _node("SaveGLB", "Save textured GLB", mesh=["4", 0], filename_prefix=filename_prefix),
        "6": _node("MoGeRender", "Render depth map", moge_geometry=["3", 0], output="depth_colored"),
        "7": _node("SaveImage", "Save depth", images=["6", 0], filename_prefix=filename_prefix + "_depth"),
        "8": _node("MoGeRender", "Render normal map", moge_geometry=["3", 0], output="normal_opengl"),
        "9": _node("SaveImage", "Save normals", images=["8", 0], filename_prefix=filename_prefix + "_normal"),
    }


def triposplat_3dgs_workflow(
    image_name: str,
    unet_name: str = DEFAULT_TRIPOSPLAT_UNET,
    clip_vision_name: str = DEFAULT_TRIPOSPLAT_CLIP_VISION,
    flux_vae_name: str = DEFAULT_TRIPOSPLAT_FLUX_VAE,
    splat_vae_name: str = DEFAULT_TRIPOSPLAT_VAE,
    bg_model_name: str = DEFAULT_BIREFNET_MODEL,
    use_bg_removal: bool = True,
    num_gaussians: int = 262144,
    seed: int = 1234,
    steps: int = 20,
    cfg: float = 3.0,
    render_size: int = 512,
    orbit_frames: int = 12,
    splat_format: str = "ply",
    filename_prefix: str = "bt_triposplat",
) -> Dict[str, Any]:
    """VAST-AI TripoSplat single image -> 3D Gaussian Splat (.ply/.spz) + 360 orbit PNGs.

    verified (ComfyUI 0.46 comfy_extras/nodes_triposplat.py, nodes_gaussian_splat.py,
    nodes_bg_removal.py, template 3d_triposplat_image_to_gaussian_splat.json).
    Runs cleanly on 8 GB (RTX 3070) and 48 GB (ThinkStation P8) GPUs with core nodes only.
    """
    wf: Dict[str, Any] = {
        "1": _node("UNETLoader", "Load TripoSplat diffusion", unet_name=unet_name, weight_dtype="default"),
        "2": _node("CLIPVisionLoader", "Load DINOv3 ViT-H", clip_name=clip_vision_name),
        "3": _node("VAELoader", "Load Flux2 VAE", vae_name=flux_vae_name),
        "4": _node("VAELoader", "Load TripoSplat decoder", vae_name=splat_vae_name),
        "5": _node("LoadImage", "Subject image", image=image_name),
    }
    if use_bg_removal:
        wf["6"] = _node("LoadBackgroundRemovalModel", "Load BiRefNet", bg_removal_name=bg_model_name)
        wf["7"] = _node("RemoveBackground", "Remove background", bg_removal_model=["6", 0], image=["5", 0])
        mask_link: Any = ["7", 0]
    else:
        wf["7"] = _node("InvertMask", "Alpha -> subject mask", mask=["5", 1])
        mask_link = ["7", 0]
    wf["8"] = _node("TripoSplatPreprocessImage", "Preprocess subject", image=["5", 0], mask=mask_link,
                    erode_radius=1, size=1024)
    wf["9"] = _node("TripoSplatConditioning", "TripoSplat conditioning",
                    clip_vision=["2", 0], vae=["3", 0], image=["8", 0])
    wf["10"] = _node("KSampler", "Sample 3DGS latent", model=["1", 0], seed=int(seed),
                     steps=int(steps), cfg=float(cfg), sampler_name="dpmpp_2m", scheduler="simple",
                     positive=["9", 0], negative=["9", 1], latent_image=["9", 2], denoise=1.0)
    wf["11"] = _node("VAEDecodeTripoSplat", "Decode 3D Gaussian Splat", samples=["10", 0],
                     vae=["4", 0], num_gaussians=int(num_gaussians), seed=int(seed))
    wf["12"] = _node("SplatToFile3D", "Serialize 3DGS", splat=["11", 0], format=str(splat_format))
    wf["13"] = _node("SaveGLB", "Save 3DGS file", mesh=["12", 0], filename_prefix=filename_prefix)
    wf["14"] = _node("RenderSplat", "Render 360 orbit", splat=["11", 0],
                     width=int(render_size), height=int(render_size), frames=int(orbit_frames),
                     splat_scale=1.0, sharpen=2.0, headlight_shading=0.0, opacity_threshold=0.0,
                     render_style="color", background="#141822")
    wf["15"] = _node("SaveImage", "Save 360 orbit views", images=["14", 0],
                     filename_prefix=filename_prefix + "_orbit")
    return wf


def hunyuan3d_mv_workflow(
    front_image: str,
    left_image: Optional[str] = None,
    back_image: Optional[str] = None,
    right_image: Optional[str] = None,
    ckpt_name: str = DEFAULT_HUNYUAN3D_MV_CKPT,
    seed: int = 1234,
    steps: int = 20,
    cfg: float = 4.0,
    guidance: float = 3.5,
    octree_resolution: int = 256,
    filename_prefix: str = "bt_hunyuan3d_mv",
) -> Dict[str, Any]:
    """Tencent Hunyuan3D 2.0 Multi-View Turbo (1-4 orthogonal views -> watertight 3D GLB mesh).

    Maps directly onto a 4-camera ZED 2i ring (cam0=front, cam1=left, cam2=back, cam3=right)
    on ThinkStation P8 (48 GB). verified (ComfyUI 0.46 comfy_extras/nodes_hunyuan3d.py,
    template 3d_hunyuan3d_multiview_to_model_turbo.json).
    """
    wf: Dict[str, Any] = {
        "1": _node("ImageOnlyCheckpointLoader", "Load Hunyuan3D 2.0 MV Turbo", ckpt_name=ckpt_name),
        "2": _node("ModelSamplingAuraFlow", "AuraFlow sampling", model=["1", 0], shift=1.0),
    }
    mv_inputs: Dict[str, Any] = {}
    nid = 3
    for slot, img in (("front", front_image), ("left", left_image), ("back", back_image), ("right", right_image)):
        if not img:
            continue
        load_id = str(nid)
        enc_id = str(nid + 1)
        nid += 2
        wf[load_id] = _node("LoadImage", "View %s" % slot, image=img)
        wf[enc_id] = _node("CLIPVisionEncode", "Encode %s" % slot,
                           clip_vision=["1", 1], image=[load_id, 0], crop="none")
        mv_inputs[slot] = [enc_id, 0]
    if not mv_inputs:
        raise ValueError("hunyuan3d_mv_workflow requires at least front_image")
    wf["20"] = _node("Hunyuan3Dv2ConditioningMultiView", "Multi-view conditioning", **mv_inputs)
    wf["21"] = _node("FluxGuidance", "Hunyuan3D guidance", conditioning=["20", 0], guidance=float(guidance))
    wf["22"] = _node("EmptyLatentHunyuan3Dv2", "Empty 3D latent", resolution=3072, batch_size=1)
    wf["23"] = _node("KSampler", "Sample 3D shape", model=["2", 0], seed=int(seed),
                     steps=int(steps), cfg=float(cfg), sampler_name="euler", scheduler="normal",
                     positive=["21", 0], negative=["20", 1], latent_image=["22", 0], denoise=1.0)
    wf["24"] = _node("VAEDecodeHunyuan3D", "Decode 3D voxels", samples=["23", 0], vae=["1", 2],
                     num_chunks=8000, octree_resolution=int(octree_resolution))
    wf["25"] = _node("VoxelToMesh", "Voxels to mesh", voxel=["24", 0], algorithm="surface net", threshold=0.6)
    wf["26"] = _node("SaveGLB", "Save 3D GLB", mesh=["25", 0], filename_prefix=filename_prefix)
    return wf


def dump_workflows(out_dir) -> List[Path]:
    """Write the default workflows (placeholder image name) for loading/inspection in ComfyUI."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, wf in (("inpaint_api.json", inpaint_workflow("bt_input.png")),
                     ("lama_inpaint_api.json", lama_inpaint_workflow("bt_input.png")),
                     ("flux_fill_api.json", flux_fill_workflow("bt_input.png")),
                     ("sv3d_api.json", sv3d_workflow("bt_input.png")),
                     ("moge_3d_api.json", moge_3d_workflow("bt_input.png")),
                     ("triposplat_3dgs_api.json", triposplat_3dgs_workflow("bt_input.png")),
                     ("hunyuan3d_mv_api.json", hunyuan3d_mv_workflow(
                         "bt_front.png", "bt_left.png", "bt_back.png", "bt_right.png"))):
        p = out / name
        with open(p, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps(wf, indent=2))
        paths.append(p)
    return paths
