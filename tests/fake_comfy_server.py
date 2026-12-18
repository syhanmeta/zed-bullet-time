"""A tiny threaded fake of the ComfyUI HTTP API, for tests (stdlib only).

Implements /system_stats, /object_info[/<cls>], /upload/image (multipart),
/prompt (graph validation like ComfyUI's, HTTP 400 + node_errors), /history/<id>
(empty on the first poll(s), then a SaveImage-style output) and /view.
Generated images: inpaint -> one solid-colour PNG of the uploaded image's size;
SV3D -> ``video_frames`` PNGs of width x height.
"""
from __future__ import annotations

import io
import json
import threading
import uuid
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image

SAMPLERS = ["euler", "euler_ancestral", "dpmpp_2m"]
SCHEDULERS = ["normal", "karras", "exponential", "simple"]
INPAINT_COLOR = (20, 200, 60)


def _i(**kw):
    return ["INT", kw]


def _f(**kw):
    return ["FLOAT", kw]


# Subset of core ComfyUI's /object_info (RETURN_TYPES = "output").
# verified against ComfyUI master (Dec 2026): nodes.py (CheckpointLoaderSimple, LoadImage,
# CLIPTextEncode, VAEEncodeForInpaint grow_mask_by default 6 / 0..64, KSampler, VAEDecode, SaveImage),
# comfy_extras/nodes_video_model.py (ImageOnlyCheckpointLoader, Video{Linear,Triangle}CFGGuidance
# min_cfg default 1.0 / 0..100) and comfy_extras/nodes_stable3d.py (SV3D_Conditioning: width/height
# default 576 min 16, video_frames default 21 min 1, elevation default 0 / -90..90).
NODE_SPECS = {
    "CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [[]]}},
                               "output": ["MODEL", "CLIP", "VAE"]},
    "ImageOnlyCheckpointLoader": {"input": {"required": {"ckpt_name": [[]]}},
                                  "output": ["MODEL", "CLIP_VISION", "VAE"]},
    "LoadImage": {"input": {"required": {"image": [[], {"image_upload": True}]}},
                  "output": ["IMAGE", "MASK"]},
    "CLIPTextEncode": {"input": {"required": {"text": ["STRING", {"multiline": True}], "clip": ["CLIP"]}},
                       "output": ["CONDITIONING"]},
    "VAEEncodeForInpaint": {"input": {"required": {"pixels": ["IMAGE"], "vae": ["VAE"], "mask": ["MASK"],
                                                   "grow_mask_by": _i(default=6, min=0, max=64)}},
                            "output": ["LATENT"]},
    "KSampler": {"input": {"required": {
        "model": ["MODEL"], "seed": _i(default=0, min=0, max=0xFFFFFFFFFFFFFFFF),
        "steps": _i(default=20, min=1, max=10000), "cfg": _f(default=8.0, min=0.0, max=100.0),
        "sampler_name": [SAMPLERS], "scheduler": [SCHEDULERS], "positive": ["CONDITIONING"],
        "negative": ["CONDITIONING"], "latent_image": ["LATENT"], "denoise": _f(default=1.0, min=0.0, max=1.0)}},
        "output": ["LATENT"]},
    "VAEDecode": {"input": {"required": {"samples": ["LATENT"], "vae": ["VAE"]}}, "output": ["IMAGE"]},
    "SaveImage": {"input": {"required": {"images": ["IMAGE"], "filename_prefix": ["STRING", {"default": "ComfyUI"}]}},
                  "output": ["IMAGE"], "output_node": True},
    "SV3D_Conditioning": {"input": {"required": {
        "clip_vision": ["CLIP_VISION"], "init_image": ["IMAGE"], "vae": ["VAE"],
        "width": _i(default=576, min=16, max=16384), "height": _i(default=576, min=16, max=16384),
        "video_frames": _i(default=21, min=1, max=4096), "elevation": _f(default=0.0, min=-90.0, max=90.0)}},
        "output": ["CONDITIONING", "CONDITIONING", "LATENT"], "output_name": ["positive", "negative", "latent"]},
    "VideoLinearCFGGuidance": {"input": {"required": {"model": ["MODEL"], "min_cfg": _f(default=1.0, min=0.0, max=100.0)}},
                               "output": ["MODEL"]},
    "VideoTriangleCFGGuidance": {"input": {"required": {"model": ["MODEL"], "min_cfg": _f(default=1.0, min=0.0, max=100.0)}},
                                 "output": ["MODEL"]},
    "INPAINT_LoadInpaintModel": {"input": {"required": {"model_name": [[]]}},
                                 "output": ["INPAINT_MODEL"]},
    "INPAINT_ExpandMask": {"input": {"required": {
        "mask": ["MASK"], "grow": _i(default=16, min=0, max=8096), "blur": _i(default=7, min=0, max=8096),
        "blur_type": [["gaussian", "box"]]}},
        "output": ["MASK"]},
    "INPAINT_InpaintWithModel": {"input": {"required": {
        "inpaint_model": ["INPAINT_MODEL"], "image": ["IMAGE"], "mask": ["MASK"],
        "seed": _i(default=0, min=0, max=0xFFFFFFFFFFFFFFFF)}},
        "output": ["IMAGE"]},
    "UNETLoader": {"input": {"required": {
        "unet_name": [[]], "weight_dtype": [["default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"]]}},
        "output": ["MODEL"]},
    "DualCLIPLoader": {"input": {"required": {
        "clip_name1": [[]], "clip_name2": [[]], "type": [["sdxl", "sd3", "flux"]]}},
        "output": ["CLIP"]},
    "VAELoader": {"input": {"required": {"vae_name": [[]]}},
                  "output": ["VAE"]},
    "FluxGuidance": {"input": {"required": {"conditioning": ["CONDITIONING"], "guidance": _f(default=3.5, min=0.0, max=100.0)}},
                     "output": ["CONDITIONING"]},
    "ConditioningZeroOut": {"input": {"required": {"conditioning": ["CONDITIONING"]}},
                            "output": ["CONDITIONING"]},
    "DifferentialDiffusion": {"input": {"required": {"model": ["MODEL"]}},
                              "output": ["MODEL"]},
    "InpaintModelConditioning": {"input": {"required": {
        "positive": ["CONDITIONING"], "negative": ["CONDITIONING"], "vae": ["VAE"],
        "pixels": ["IMAGE"], "mask": ["MASK"], "noise_mask": ["BOOLEAN", {"default": True}]}},
        "output": ["CONDITIONING", "CONDITIONING", "LATENT"], "output_name": ["positive", "negative", "latent"]},
    # Native ComfyUI 0.46 3D nodes (MoGe-2, TripoSplat 3DGS, Hunyuan3D 2.0 MV)
    "LoadMoGeModel": {"input": {"required": {"model_name": [[]]}}, "output": ["MOGE_MODEL"]},
    "MoGeInference": {"input": {"required": {
        "moge_model": ["MOGE_MODEL"], "image": ["IMAGE"],
        "resolution_level": _i(default=9, min=0, max=9),
        "fov_x_degrees": _f(default=0.0, min=0.0, max=170.0),
        "batch_size": _i(default=4, min=1, max=64),
        "force_projection": ["BOOLEAN", {"default": True}],
        "apply_mask": ["BOOLEAN", {"default": True}],
        "refine_steps": _i(default=3, min=0, max=8)}},
        "output": ["MOGE_GEOMETRY"]},
    "MoGePointMapToMesh": {"input": {"required": {
        "moge_geometry": ["MOGE_GEOMETRY"], "batch_index": _i(default=0, min=0, max=4096),
        "decimation": _i(default=1, min=1, max=8),
        "discontinuity_threshold": _f(default=0.04, min=0.0, max=1.0),
        "texture": ["BOOLEAN", {"default": True}]}},
        "output": ["MESH"]},
    "MoGeRender": {"input": {"required": {
        "moge_geometry": ["MOGE_GEOMETRY"],
        "output": [["depth", "depth_colored", "normal_opengl", "normal_directx", "mask"]]}},
        "output": ["IMAGE"]},
    "SaveGLB": {"input": {"required": {"mesh": ["MESH"], "filename_prefix": ["STRING", {"default": "3d/ComfyUI"}]}},
                "output": [], "output_node": True},
    "CLIPVisionLoader": {"input": {"required": {"clip_name": [[]]}}, "output": ["CLIP_VISION"]},
    "LoadBackgroundRemovalModel": {"input": {"required": {"bg_removal_name": [[]]}},
                                   "output": ["BACKGROUND_REMOVAL"]},
    "RemoveBackground": {"input": {"required": {"bg_removal_model": ["BACKGROUND_REMOVAL"], "image": ["IMAGE"]}},
                         "output": ["MASK"]},
    "InvertMask": {"input": {"required": {"mask": ["MASK"]}}, "output": ["MASK"]},
    "TripoSplatPreprocessImage": {"input": {"required": {
        "image": ["IMAGE"], "mask": ["MASK"],
        "erode_radius": _i(default=1, min=0, max=16), "size": _i(default=1024, min=256, max=4096)}},
        "output": ["IMAGE"]},
    "TripoSplatConditioning": {"input": {"required": {
        "clip_vision": ["CLIP_VISION"], "vae": ["VAE"], "image": ["IMAGE"]}},
        "output": ["CONDITIONING", "CONDITIONING", "LATENT"]},
    "VAEDecodeTripoSplat": {"input": {"required": {
        "samples": ["LATENT"], "vae": ["VAE"],
        "num_gaussians": _i(default=262144, min=32768, max=1048576),
        "seed": _i(default=0, min=0, max=0xFFFFFFFFFFFFFFFF)}},
        "output": ["SPLAT"]},
    "SplatToFile3D": {"input": {"required": {
        "splat": ["SPLAT"], "format": [["ply", "spz", "ksplat"]]}},
        "output": ["MESH"]},
    "RenderSplat": {"input": {"required": {
        "splat": ["SPLAT"], "width": _i(default=1024, min=64, max=2048),
        "height": _i(default=1024, min=64, max=2048), "frames": _i(default=1, min=-240, max=240),
        "splat_scale": _f(default=1.0, min=0.1, max=5.0), "sharpen": _f(default=2.0, min=1.0, max=8.0),
        "headlight_shading": _f(default=0.0, min=0.0, max=3.0),
        "opacity_threshold": _f(default=0.0, min=0.0, max=1.0),
        "render_style": [["color", "clay", "depth", "normal"]],
        "background": ["STRING", {"default": "#000000"}]}},
        "output": ["IMAGE"]},
    "ModelSamplingAuraFlow": {"input": {"required": {"model": ["MODEL"], "shift": _f(default=1.73, min=0.0, max=100.0)}},
                              "output": ["MODEL"]},
    "CLIPVisionEncode": {"input": {"required": {
        "clip_vision": ["CLIP_VISION"], "image": ["IMAGE"], "crop": [["center", "none"]]}},
        "output": ["CLIP_VISION_OUTPUT"]},
    "Hunyuan3Dv2ConditioningMultiView": {"input": {"required": {}, "optional": {
        "front": ["CLIP_VISION_OUTPUT"], "left": ["CLIP_VISION_OUTPUT"],
        "back": ["CLIP_VISION_OUTPUT"], "right": ["CLIP_VISION_OUTPUT"]}},
        "output": ["CONDITIONING", "CONDITIONING"]},
    "EmptyLatentHunyuan3Dv2": {"input": {"required": {
        "resolution": _i(default=3072, min=1, max=8192), "batch_size": _i(default=1, min=1, max=4096)}},
        "output": ["LATENT"]},
    "VAEDecodeHunyuan3D": {"input": {"required": {
        "samples": ["LATENT"], "vae": ["VAE"],
        "num_chunks": _i(default=8000, min=1000, max=500000),
        "octree_resolution": _i(default=256, min=16, max=512)}},
        "output": ["VOXEL"]},
    "VoxelToMesh": {"input": {"required": {
        "voxel": ["VOXEL"], "algorithm": [["surface net", "basic"]],
        "threshold": _f(default=0.6, min=-1.0, max=1.0)}},
        "output": ["MESH"]},
}
LINK_TYPES = {
    "MODEL", "CLIP", "VAE", "CLIP_VISION", "CLIP_VISION_OUTPUT", "IMAGE", "MASK", "LATENT",
    "CONDITIONING", "INPAINT_MODEL", "MOGE_MODEL", "MOGE_GEOMETRY", "MESH", "SPLAT", "VOXEL",
    "BACKGROUND_REMOVAL",
}
DEFAULT_CKPTS = [
    "sd-v1-5-inpainting.ckpt", "sv3d_u.safetensors", "v1-5-pruned-emaonly.safetensors",
    "hunyuan3d-dit-v2-mv-turbo_fp16.safetensors",
]
DEFAULT_INPAINT_MODELS = ["big-lama.pt"]
DEFAULT_UNETS = ["flux1-fill-dev.safetensors", "triposplat_fp16.safetensors"]
DEFAULT_CLIPS = ["clip_l.safetensors", "t5xxl_fp16.safetensors", "t5xxl_fp8_e4m3fn_scaled.safetensors"]
DEFAULT_VAES = ["ae.safetensors", "flux2-vae.safetensors", "triposplat_vae_decoder_fp16.safetensors"]
DEFAULT_CLIP_VISIONS = ["dino_v3_vit_h.safetensors"]
DEFAULT_MOGE_MODELS = ["moge_2_vitl_normal_fp16.safetensors"]
DEFAULT_BG_MODELS = ["birefnet.safetensors"]


def is_link(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], int)


def validate_graph(prompt, specs, ckpts=None, uploads=None):
    """ComfyUI-like validation. Returns (error_dict_or_None, node_errors)."""
    if not isinstance(prompt, dict) or not prompt:
        return {"type": "invalid_prompt", "message": "Prompt is empty", "details": "", "extra_info": {}}, {}
    for nid, node in prompt.items():
        if not isinstance(node, dict) or "class_type" not in node or "inputs" not in node:
            return {"type": "invalid_prompt", "message": "Node %s has no class_type/inputs" % nid,
                    "details": "", "extra_info": {}}, {}
        if node["class_type"] not in specs:  # wording of current execution.py validate_prompt
            return {"type": "missing_node_type",
                    "message": "Node '%s' not found. The custom node may not be installed." % node["class_type"],
                    "details": "Node ID '#%s'" % nid,
                    "extra_info": {"node_id": nid, "class_type": node["class_type"], "node_title": node["class_type"]}}, {}
    node_errors = {}
    for nid, node in prompt.items():
        spec = specs[node["class_type"]]
        errs = []
        for name, ispec in spec["input"]["required"].items():
            if name not in node["inputs"]:
                errs.append({"type": "required_input_missing", "message": "Required input is missing",
                             "details": name, "extra_info": {}})
                continue
            v = node["inputs"][name]
            want = ispec[0]
            if is_link(v):
                src = prompt.get(v[0])
                if src is None:
                    errs.append({"type": "bad_link", "message": "Link to missing node", "details": "%s -> %s" % (name, v[0])})
                    continue
                outs = specs[src["class_type"]]["output"]
                if not 0 <= v[1] < len(outs):
                    errs.append({"type": "bad_link", "message": "Output index out of range", "details": name})
                elif outs[v[1]] != want:
                    errs.append({"type": "return_type_mismatch", "message": "Return type mismatch between linked nodes",
                                 "details": "%s, received_type(%s) mismatch input_type(%s)" % (name, outs[v[1]], want)})
                continue
            if isinstance(want, str) and want in LINK_TYPES:
                errs.append({"type": "bad_input", "message": "Input must be a link", "details": name})
            elif want == "INT" and (not isinstance(v, int) or isinstance(v, bool)):
                errs.append({"type": "invalid_input_type", "message": "Failed to convert an input value to a INT value",
                             "details": "%s, %r" % (name, v)})
            elif want == "FLOAT" and not isinstance(v, (int, float)):
                errs.append({"type": "invalid_input_type", "message": "Failed to convert an input value to a FLOAT value",
                             "details": "%s, %r" % (name, v)})
            elif want == "STRING" and not isinstance(v, str):
                errs.append({"type": "invalid_input_type", "message": "Input must be a string", "details": name})
            elif want == "BOOLEAN" and not isinstance(v, bool):
                errs.append({"type": "invalid_input_type", "message": "Input must be a boolean", "details": name})
            elif isinstance(want, list):
                options = want
                if name == "ckpt_name":
                    options = ckpts
                elif name in ("model_name", "unet_name", "clip_name1", "clip_name2", "vae_name",
                              "clip_name", "bg_removal_name"):
                    options = want if want else None
                elif name == "image":
                    if uploads is not None and v not in uploads:
                        errs.append({"type": "custom_validation_failed", "message": "Invalid image file",
                                     "details": "image: %s" % v})
                    continue
                if options is not None and v not in options:
                    errs.append({"type": "value_not_in_list", "message": "Value not in list",
                                 "details": "%s: '%s' not in %s" % (name, v, options)})
        if errs:
            node_errors[nid] = {"errors": errs, "dependent_outputs": [], "class_type": node["class_type"]}
    if node_errors:
        return {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation",
                "details": "", "extra_info": {}}, node_errors
    return None, {}


def _png(size, color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class FakeComfy:
    def __init__(self, ckpts=None, missing_nodes=(), exec_error=False, polls_before_done=1,
                 partial_node_errors=False, view_garbage=False, inpaint_models=None, unets=None,
                 clips=None, vaes=None):
        self.ckpts = list(DEFAULT_CKPTS if ckpts is None else ckpts)
        self.inpaint_models = list(DEFAULT_INPAINT_MODELS if inpaint_models is None else inpaint_models)
        self.unets = list(DEFAULT_UNETS if unets is None else unets)
        self.clips = list(DEFAULT_CLIPS if clips is None else clips)
        self.vaes = list(DEFAULT_VAES if vaes is None else vaes)
        self.clip_visions = list(DEFAULT_CLIP_VISIONS)
        self.moge_models = list(DEFAULT_MOGE_MODELS)
        self.bg_models = list(DEFAULT_BG_MODELS)
        self.missing_nodes = set(missing_nodes)
        self.exec_error = exec_error
        self.polls_before_done = polls_before_done
        # 200 + prompt_id but non-empty node_errors (ComfyUI queues prompts if >= 1 output is valid)
        self.partial_node_errors = partial_node_errors
        self.view_garbage = view_garbage  # /view answers with an HTML page instead of the PNG
        self.uploads = {}        # stored name -> bytes
        self.upload_fields = []  # form fields of every upload
        self.prompts = {}        # prompt_id -> {"prompt", "client_id", "polls", "outputs"}
        self.images = {}         # output filename -> bytes
        self.requests = []
        self.lock = threading.Lock()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.fake = self
        self.thread = None

    @property
    def url(self) -> str:
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def start(self) -> "FakeComfy":
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # ---------------------------------------------------------------- state
    def object_info(self):
        out = {}
        for name, spec in NODE_SPECS.items():
            if name in self.missing_nodes:
                continue
            s = json.loads(json.dumps(spec))
            req = s["input"]["required"]
            if "ckpt_name" in req:
                req["ckpt_name"] = [list(self.ckpts)]
            if "model_name" in req:
                req["model_name"] = [list(self.moge_models if name == "LoadMoGeModel" else self.inpaint_models)]
            if "unet_name" in req:
                req["unet_name"] = [list(self.unets)]
            if "clip_name1" in req:
                req["clip_name1"] = [list(self.clips)]
            if "clip_name2" in req:
                req["clip_name2"] = [list(self.clips)]
            if "vae_name" in req:
                req["vae_name"] = [list(self.vaes)]
            if "clip_name" in req:
                req["clip_name"] = [list(self.clip_visions)]
            if "bg_removal_name" in req:
                req["bg_removal_name"] = [list(self.bg_models)]
            if name == "LoadImage":
                req["image"] = [sorted(self.uploads), {"image_upload": True}]
            s.update({"name": name, "display_name": name, "category": "fake", "output_is_list": [False] * len(s["output"])})
            s.setdefault("output_name", list(s["output"]))
            out[name] = s
        return out

    def _make_outputs(self, pid, prompt):
        outputs = {}
        save_imgs = [k for k, n in prompt.items() if n["class_type"] == "SaveImage"]
        save_glbs = [k for k, n in prompt.items() if n["class_type"] == "SaveGLB"]
        sv3d = [n for n in prompt.values() if n["class_type"] == "SV3D_Conditioning"]
        splat_render = [n for n in prompt.values() if n["class_type"] == "RenderSplat"]

        for save_id in save_imgs:
            prefix = prompt[save_id]["inputs"].get("filename_prefix", "ComfyUI")
            frames = []
            if sv3d:
                inp = sv3d[0]["inputs"]
                n, size = int(inp["video_frames"]), (int(inp["width"]), int(inp["height"]))
                for i in range(n):
                    frames.append(_png(size, ((i * 12) % 256, 255 - (i * 12) % 256, 128)))
            elif splat_render:
                inp = splat_render[0]["inputs"]
                n, size = max(1, abs(int(inp["frames"]))), (int(inp["width"]), int(inp["height"]))
                for i in range(n):
                    frames.append(_png(size, ((i * 20) % 256, 180, 220)))
            else:
                name = next(n["inputs"]["image"] for n in prompt.values() if n["class_type"] == "LoadImage")
                with Image.open(io.BytesIO(self.uploads[name])) as im:
                    size = im.size
                frames.append(_png(size, INPAINT_COLOR))
            imgs = []
            for i, data in enumerate(frames):
                fn = "%s_%s_%05d_.png" % (prefix.replace("/", "_"), pid[:8], i + 1)
                self.images[fn] = data
                imgs.append({"filename": fn, "subfolder": "", "type": "output"})
            outputs[save_id] = {"images": imgs}

        for glb_id in save_glbs:
            prefix = prompt[glb_id]["inputs"].get("filename_prefix", "3d_ComfyUI")
            s2f = [n for n in prompt.values() if n["class_type"] == "SplatToFile3D"]
            ext = str(s2f[0]["inputs"]["format"]) if s2f else "glb"
            fn = "%s_%s_00001_.%s" % (prefix.replace("/", "_"), pid[:8], ext)
            self.images[fn] = b"ply\nformat binary_little_endian 1.0\nend_header\n" if ext == "ply" else b"glTF\x02\x00\x00\x00"
            outputs[glb_id] = {"3d": [{"filename": fn, "subfolder": "", "type": "output"}]}
        return outputs


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):  # silence
        pass

    @property
    def fake(self) -> FakeComfy:
        return self.server.fake

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        f = self.fake
        u = urlsplit(self.path)
        path = u.path
        f.requests.append(("GET", path))
        if path == "/system_stats":
            return self._send(200, {"system": {"os": "fake", "comfyui_version": "fake-0.0", "python_version": "3"},
                                    "devices": []})
        if path == "/object_info":
            return self._send(200, f.object_info())
        if path.startswith("/object_info/"):
            cls = unquote(path[len("/object_info/"):])
            info = f.object_info()
            return self._send(200, {cls: info[cls]} if cls in info else {})
        if path.startswith("/history/"):
            pid = unquote(path[len("/history/"):])
            with f.lock:
                rec = f.prompts.get(pid)
                if rec is None:
                    return self._send(200, {})
                rec["polls"] += 1
                if rec["polls"] <= f.polls_before_done:
                    return self._send(200, {})
                if f.exec_error:
                    status = {"status_str": "error", "completed": False, "messages": [
                        ["execution_start", {"prompt_id": pid}],
                        ["execution_error", {"prompt_id": pid, "node_id": "6", "node_type": "KSampler",
                                             "exception_type": "torch.OutOfMemoryError",
                                             "exception_message": "CUDA out of memory"}]]}
                    return self._send(200, {pid: {"prompt": [0, pid, rec["prompt"], {}, []],
                                                  "outputs": {}, "status": status}})
                if rec["outputs"] is None:
                    rec["outputs"] = f._make_outputs(pid, rec["prompt"])
                status = {"status_str": "success", "completed": True,
                          "messages": [["execution_start", {}], ["execution_success", {}]]}
                return self._send(200, {pid: {"prompt": [0, pid, rec["prompt"], {}, []],
                                              "outputs": rec["outputs"], "status": status}})
        if path == "/view":
            q = parse_qs(u.query)
            fn = q.get("filename", [""])[0]
            if fn in f.images and q.get("type", ["output"])[0] == "output":
                if f.view_garbage:
                    return self._send(200, b"<html>proxy login</html>", "text/html")
                return self._send(200, f.images[fn], "image/png")
            return self._send(404, {"error": "not found"})
        return self._send(404, {"error": "unknown route %s" % path})

    def do_POST(self):
        f = self.fake
        path = urlsplit(self.path).path
        f.requests.append(("POST", path))
        body = self._body()
        if path == "/upload/image":
            ctype = self.headers.get("Content-Type", "")
            msg = BytesParser(policy=policy.default).parsebytes(
                b"Content-Type: " + ctype.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
            fields, image, fname = {}, None, None
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename() is not None:
                    image, fname = part.get_payload(decode=True), part.get_filename()
                    fields["_image_content_type"] = part.get_content_type()
                else:
                    fields[name] = part.get_payload(decode=True).decode("utf-8")
            if image is None:
                return self._send(400, b"no image", "text/plain")
            fields["_filename"] = fname
            f.upload_fields.append(fields)
            sub = fields.get("subfolder", "")
            stored = fname
            key = "%s/%s" % (sub, stored) if sub else stored
            if fields.get("overwrite") != "true" and key in f.uploads:
                stored = stored.replace(".png", " (1).png")
                key = "%s/%s" % (sub, stored) if sub else stored
            f.uploads[key] = image
            return self._send(200, {"name": stored, "subfolder": sub, "type": fields.get("type", "input")})
        if path == "/prompt":
            try:
                data = json.loads(body.decode("utf-8"))
            except ValueError:
                return self._send(400, {"error": {"type": "invalid_prompt", "message": "bad json"}, "node_errors": {}})
            prompt = data.get("prompt")
            specs = {k: v for k, v in NODE_SPECS.items() if k not in f.missing_nodes}
            err, node_errors = validate_graph(prompt, specs, f.ckpts, f.uploads)
            if err:
                return self._send(400, {"error": err, "node_errors": node_errors})
            pid = str(uuid.uuid4())
            with f.lock:
                f.prompts[pid] = {"prompt": prompt, "client_id": data.get("client_id"), "polls": 0, "outputs": None}
            node_errors = {}
            if f.partial_node_errors:
                node_errors = {"99": {"errors": [{"type": "x", "message": "ignored output", "details": ""}],
                                      "dependent_outputs": ["99"], "class_type": "PreviewImage"}}
            return self._send(200, {"prompt_id": pid, "number": len(f.prompts), "node_errors": node_errors})
        return self._send(404, {"error": "unknown route %s" % path})
