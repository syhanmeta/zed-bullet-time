"""Bullet-time video / GIF exporter (stdlib + numpy + Pillow, optional FFmpeg for MP4/WebM).

    python -m bt export-video --take captures/zed_live_test --out captures/zed_live_test/replay.mp4
    python -m bt export-video --take captures/zed_live_test --source inpaint --boomerang --compare --out compare.mp4
    python -m bt export-video --take captures/zed_live_test --use-ai --out ai_replay.mp4
    python -m bt export-video --frames-dir D:/UnrealProjects58/.../MovieRenders/demo --fps 30 --out ue_mrq.mp4

Sources
  * ``pointcloud`` (default with ``--take``): renders the full bullet-time timeline (pre ->
    freeze orbit/sweep -> post). Pre/post shots at cam0 use the native camera RGB directly;
    freeze shots render the edge-filtered RGB-D point cloud with local hole filling, or blend
    generated ``bullet/inpaint`` views when ``--use-ai`` is passed.
  * ``inpaint`` / ``sv3d``: assembles generated ``<take>/bullet/<source>/view_*.png`` frames,
    with optional ``--boomerang`` ping-pong sweep and ``--compare`` side-by-side raw vs AI view.
  * ``--frames-dir``: turns any PNG/JPG image sequence (e.g. Unreal MRQ renders) into MP4 or GIF.

Output formats
  * ``.mp4`` / ``.mov`` / ``.webm``: streamed directly into ``ffmpeg`` stdin (no temp PNGs).
  * ``.gif`` / ``.webp``: encoded natively via Pillow (works without ``ffmpeg``).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .bundle import Take
from .comfy_stage import InpaintScene, pushpull_fill
from .geometry import orbit_from_reference
from .timeline import MODES, bullet_time_plan, default_mode, default_orbit_deg, freeze_shots

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
FFMPEG_EXTS = (".mp4", ".mov", ".webm")
PILLOW_EXTS = (".gif", ".webp")
SUPPORTED_EXTS = FFMPEG_EXTS + PILLOW_EXTS


class VideoExportError(Exception):
    """User-facing video export error (missing take/ffmpeg/frames, bad option)."""


def _natural_key(path: Path) -> List[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", path.name)]


def _resize_rgb(rgb: np.ndarray, width: int, height: int) -> np.ndarray:
    arr = np.asarray(rgb, dtype=np.uint8)
    if arr.shape[1] == width and arr.shape[0] == height:
        return np.ascontiguousarray(arr)
    return np.asarray(Image.fromarray(arr, "RGB").resize((int(width), int(height)), LANCZOS), dtype=np.uint8)


def _load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.uint8).copy()


def _side_by_side(left: np.ndarray, right: np.ndarray, divider_px: int = 2) -> np.ndarray:
    h, w = right.shape[:2]
    l_img = _resize_rgb(left, w, h)
    r_img = _resize_rgb(right, w, h)
    div = np.full((h, max(0, int(divider_px)), 3), 230, dtype=np.uint8)
    return np.ascontiguousarray(np.concatenate([l_img, div, r_img], axis=1))


def apply_boomerang(frames: Sequence[np.ndarray]) -> List[np.ndarray]:
    """Turn a one-way sweep [0, 1, ..., N-1] into a smooth ping-pong loop [0..N-1, N-2..1]."""
    seq = list(frames)
    if len(seq) <= 2:
        return seq
    return seq + list(reversed(seq[1:-1]))


def _load_ai_views(take_root: Path, source: str) -> Tuple[List[Dict[str, Any]], Path, Dict[str, Any]]:
    sub = Path(take_root) / "bullet" / source
    idx_path = sub / "index.json"
    if not idx_path.is_file():
        raise VideoExportError(
            "no %s views found at %s (run: python -m bt comfy %s --take %s)"
            % (source, idx_path, source, take_root)
        )
    try:
        meta = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VideoExportError("could not read %s: %s" % (idx_path, exc))
    views = meta.get("views") if isinstance(meta, dict) else None
    if not isinstance(views, list) or not views:
        raise VideoExportError("%s contains no generated views (was it a dry run?)" % idx_path)
    valid = [v for v in views if isinstance(v, dict) and v.get("file") and (sub / str(v["file"])).is_file()]
    if not valid:
        raise VideoExportError("no image files referenced by %s exist on disk" % idx_path)
    return valid, sub, meta


def _blend_ai_view(yaw_deg: float, ai_samples: Sequence[Tuple[float, np.ndarray]],
                   wrap_360: bool = False) -> np.ndarray:
    """Linearly interpolate the two bracketing AI views around ``yaw_deg`` (sorted by yaw).

    When ``wrap_360`` is True (full 360-degree multi-camera orbit), angles wrap modulo 360 so
    shots between the last view (e.g. 315 deg) and 360 deg smoothly blend back into 0 deg
    instead of freezing on the last view.
    """
    if len(ai_samples) == 1:
        return ai_samples[0][1]

    def _lerp(y0: float, img0: np.ndarray, y1: float, img1: np.ndarray, q: float) -> np.ndarray:
        span = y1 - y0
        if span <= 1e-6:
            return img0
        t = (q - y0) / span
        if t <= 1e-4:
            return img0
        if t >= 1.0 - 1e-4:
            return img1
        blend = (1.0 - t) * img0.astype(np.float32) + t * img1.astype(np.float32)
        return np.clip(np.round(blend), 0, 255).astype(np.uint8)

    if wrap_360:
        ring = sorted(((float(y) % 360.0, img) for y, img in ai_samples), key=lambda item: item[0])
        q = float(yaw_deg) % 360.0
        if q < ring[0][0]:
            return _lerp(ring[-1][0] - 360.0, ring[-1][1], ring[0][0], ring[0][1], q)
        if q >= ring[-1][0]:
            return _lerp(ring[-1][0], ring[-1][1], ring[0][0] + 360.0, ring[0][1], q)
        for i in range(len(ring) - 1):
            y0, img0 = ring[i]
            y1, img1 = ring[i + 1]
            if y0 <= q <= y1:
                return _lerp(y0, img0, y1, img1, q)
        return ring[-1][1]

    if yaw_deg <= ai_samples[0][0]:
        return ai_samples[0][1]
    if yaw_deg >= ai_samples[-1][0]:
        return ai_samples[-1][1]
    for i in range(len(ai_samples) - 1):
        y0, img0 = ai_samples[i]
        y1, img1 = ai_samples[i + 1]
        if y0 <= yaw_deg <= y1:
            return _lerp(y0, img0, y1, img1, yaw_deg)
    return ai_samples[-1][1]


def write_video(
    frames: Iterable[np.ndarray],
    out_path,
    fps: float = 30.0,
    crf: int = 18,
    max_colors: int = 256,
    ffmpeg_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """Encode an iterable of ``HxWx3`` uint8 RGB arrays to ``.mp4/.mov/.webm`` or ``.gif/.webp``."""
    out = Path(out_path)
    ext = out.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise VideoExportError(
            "unsupported output extension %r (supported: %s)" % (ext, ", ".join(SUPPORTED_EXTS))
        )
    fps = float(fps)
    if fps <= 0:
        raise VideoExportError("--fps must be > 0 (got %r)" % fps)

    it = iter(frames)
    try:
        first = np.ascontiguousarray(np.asarray(next(it), dtype=np.uint8))
    except StopIteration:
        raise VideoExportError("no frames to write")
    if first.ndim != 3 or first.shape[2] != 3:
        raise VideoExportError("expected HxWx3 RGB frames, got shape %r" % (first.shape,))

    h, w = int(first.shape[0]), int(first.shape[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)

    if ext in PILLOW_EXTS:
        pil_frames = [Image.fromarray(first, "RGB")]
        for fr in it:
            arr = _resize_rgb(fr, w, h)
            pil_frames.append(Image.fromarray(arr, "RGB"))
        dur_ms = max(20, int(round(1000.0 / fps)))
        try:
            if ext == ".gif":
                q_frames = [im.quantize(colors=max(2, min(256, int(max_colors)))) for im in pil_frames]
                q_frames[0].save(
                    tmp, format="GIF", save_all=True, append_images=q_frames[1:],
                    duration=dur_ms, loop=0, optimize=False,
                )
            else:
                pil_frames[0].save(
                    tmp, format="WEBP", save_all=True, append_images=pil_frames[1:],
                    duration=dur_ms, loop=0, quality=85,
                )
            tmp.replace(out)
        finally:
            if tmp.exists():
                tmp.unlink()
        return {
            "path": str(out), "format": ext.lstrip("."), "width": w, "height": h,
            "fps": fps, "frame_count": len(pil_frames), "bytes": int(out.stat().st_size),
        }

    # FFmpeg path (.mp4 / .mov / .webm)
    exe = ffmpeg_bin if ffmpeg_bin is not None else shutil.which("ffmpeg")
    if not exe:
        raise VideoExportError(
            "ffmpeg is not on PATH, so %s cannot be encoded. Install ffmpeg or write a .gif / .webp file instead."
            % ext
        )
    # H.264 / VP9 yuv420p requires even width and height
    out_w = w + (w % 2)
    out_h = h + (h % 2)
    vf = ("pad=%d:%d:0:0" % (out_w, out_h)) if (out_w != w or out_h != h) else None
    cmd = [
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h), "-r", "%.6g" % fps,
        "-i", "pipe:0",
    ]
    if vf:
        cmd += ["-vf", vf]
    if ext == ".webm":
        cmd += ["-c:v", "libvpx-vp9", "-crf", str(int(crf)), "-b:v", "0", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(int(crf)),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    cmd.append(str(tmp))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    count = 0
    broken_pipe = False
    try:
        assert proc.stdin is not None
        try:
            proc.stdin.write(first.tobytes())
            count += 1
            for fr in it:
                arr = _resize_rgb(fr, w, h)
                proc.stdin.write(arr.tobytes())
                count += 1
        except BrokenPipeError:
            broken_pipe = True
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        _, stderr_b = proc.communicate()
        if proc.returncode != 0 or broken_pipe:
            err_txt = (stderr_b or b"").decode("utf-8", "replace").strip()
            raise VideoExportError("ffmpeg failed (exit %s): %s" % (proc.returncode, err_txt or "unknown error"))
        tmp.replace(out)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    return {
        "path": str(out), "format": ext.lstrip("."), "width": out_w, "height": out_h,
        "fps": fps, "frame_count": count, "bytes": int(out.stat().st_size),
    }


def export_frames_dir_video(
    frames_dir,
    out_path,
    fps: float = 30.0,
    pattern: str = "*.png",
    width: Optional[int] = None,
    boomerang: bool = False,
    crf: int = 18,
    max_colors: int = 256,
    ffmpeg_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble an existing directory of PNG/JPG frames (e.g. Unreal MRQ renders) into video."""
    root = Path(frames_dir)
    if not root.is_dir():
        raise VideoExportError("frames directory not found: %s" % root)
    files = sorted((p for p in root.glob(pattern) if p.is_file()), key=_natural_key)
    if not files:
        raise VideoExportError("no files matching %r in %s" % (pattern, root))

    first = _load_rgb(files[0])
    target_w = int(width) if width else int(first.shape[1])
    target_h = max(2, int(round(first.shape[0] * target_w / float(first.shape[1]))))
    loaded = [_resize_rgb(first, target_w, target_h)]
    for p in files[1:]:
        loaded.append(_resize_rgb(_load_rgb(p), target_w, target_h))
    if boomerang:
        loaded = apply_boomerang(loaded)
    return write_video(loaded, out_path, fps=fps, crf=crf, max_colors=max_colors, ffmpeg_bin=ffmpeg_bin)


def export_take_video(
    take,
    out_path=None,
    source: str = "pointcloud",
    width: Optional[int] = None,
    fps: Optional[float] = None,
    mode: Optional[str] = None,
    orbit_deg: Optional[float] = None,
    freeze: Optional[int] = None,
    orbit_seconds: float = 3.0,
    pitch: float = 0.0,
    edge_jump: float = 0.10,
    island_erosions: int = 2,
    use_ai: bool = False,
    boomerang: bool = False,
    compare: bool = False,
    crf: int = 18,
    max_colors: int = 256,
    progress: bool = False,
    ffmpeg_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """Render a take (pointcloud bullet-time timeline or ComfyUI AI views) to MP4 or GIF."""
    if not isinstance(take, Take):
        take = Take.load(take)
    if take.frame_count <= 0 or not take.cameras:
        raise VideoExportError("take %s has no frames/cameras" % take.root)

    if out_path is None:
        default_ext = ".mp4" if (ffmpeg_bin or shutil.which("ffmpeg")) else ".gif"
        tag = source if source != "pointcloud" else ("bullet_ai" if use_ai else "bullet_time")
        out_path = Path(take.root) / ("%s%s" % (tag, default_ext))

    if source in ("inpaint", "sv3d"):
        views, sub, _meta = _load_ai_views(Path(take.root), source)
        seq: List[np.ndarray] = []
        for v in views:
            ai_img = _load_rgb(sub / str(v["file"]))
            if compare and v.get("render") and (sub / str(v["render"])).is_file():
                raw_img = _load_rgb(sub / str(v["render"]))
                frame_img = _side_by_side(raw_img, ai_img)
            else:
                frame_img = ai_img
            if width:
                th = max(2, int(round(frame_img.shape[0] * int(width) / float(frame_img.shape[1]))))
                frame_img = _resize_rgb(frame_img, int(width), th)
            seq.append(frame_img)
        if boomerang:
            seq = apply_boomerang(seq)
        out_fps = float(fps) if fps is not None else (8.0 if source == "inpaint" else 12.0)
        return write_video(seq, out_path, fps=out_fps, crf=crf, max_colors=max_colors, ffmpeg_bin=ffmpeg_bin)

    if source != "pointcloud":
        raise VideoExportError("unknown --source %r (expected pointcloud, inpaint, or sv3d)" % source)

    cam0 = take.cameras[0]
    w = int(width or cam0.width)
    if w < 8:
        raise VideoExportError("--width must be >= 8")
    h = max(8, int(round(w * cam0.height / float(cam0.width))))
    cam = cam0 if (w, h) == (cam0.width, cam0.height) else cam0.scaled(w, h)

    use_mode = mode or default_mode(len(take.cameras))
    use_orbit = orbit_deg if orbit_deg is not None else default_orbit_deg(use_mode)
    out_fps = float(fps) if fps is not None else float(take.fps or 30.0)
    plan = bullet_time_plan(
        take.frame_count, freeze, mode=use_mode, orbit_deg=use_orbit,
        fps=out_fps, orbit_seconds=orbit_seconds, pitch_deg=pitch,
    )
    freeze_frame = freeze_shots(plan)[0].capture_frame

    wrap_360 = use_mode == "orbit" and abs(float(use_orbit)) >= 360.0 - 1e-6
    ai_samples: Optional[List[Tuple[float, np.ndarray]]] = None
    if use_ai:
        views, sub, meta = _load_ai_views(Path(take.root), "inpaint")
        if meta.get("frame") != freeze_frame:
            raise VideoExportError("AI views must match freeze frame %d (index frame: %s); regenerate inpaint views" % (freeze_frame, meta.get("frame")))
        pairs = []
        for v in views:
            y = float(v.get("yaw_deg", 0.0))
            pairs.append((y, _resize_rgb(_load_rgb(sub / str(v["file"])), w, h)))
        pairs.sort(key=lambda item: item[0])
        ai_samples = pairs

    scene: Optional[InpaintScene] = None
    if ai_samples is None:
        scene = InpaintScene(
            take, freeze_frame, draw_shell=True,
            edge_jump=float(edge_jump), island_erosions=int(island_erosions),
        )
        if len(scene.pts) == 0:
            raise VideoExportError("freeze frame %d of %s has no valid depth" % (freeze_frame, take.root))

    def _gen_frames():
        total = len(plan)
        for i, shot in enumerate(plan):
            if shot.phase != "freeze" and abs(shot.yaw_deg) < 1e-6 and abs(shot.pitch_deg) < 1e-6:
                img = _resize_rgb(take.read_rgb(cam0.id, shot.capture_frame), w, h)
            elif ai_samples is not None and shot.phase == "freeze":
                img = _blend_ai_view(shot.yaw_deg, ai_samples, wrap_360=wrap_360)
            else:
                current_scene = scene if shot.phase == "freeze" else InpaintScene(
                    take, shot.capture_frame, draw_shell=True, edge_jump=edge_jump, island_erosions=island_erosions)
                assert current_scene is not None
                pose = orbit_from_reference(cam0.pose, take.pivot, shot.yaw_deg, shot.pitch_deg)
                base, _mask, ai_holes, out_holes, _shell = current_scene.view(pose, cam, w, h, outside="keep")
                holes = ai_holes | out_holes
                img = np.where(holes[..., None], pushpull_fill(base, ~holes), base) if holes.any() else base
            if progress and (i % 15 == 0 or i == total - 1):
                print("  shot %d/%d (%s, yaw %+6.1f)" % (i + 1, total, shot.phase, shot.yaw_deg), flush=True)
            yield img

    return write_video(_gen_frames(), out_path, fps=out_fps, crf=crf, max_colors=max_colors, ffmpeg_bin=ffmpeg_bin)


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "export-video",
        help="render a take, AI views, or image sequence (e.g. UE5 MRQ PNGs) to MP4 or GIF",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--take", help="take directory (contains take.json)")
    src.add_argument("--frames-dir", help="folder of sequential PNG/JPG frames (e.g. Unreal MRQ output)")
    p.add_argument("--out", default=None, help="output .mp4 / .mov / .webm / .gif / .webp path")
    p.add_argument("--source", choices=("pointcloud", "inpaint", "sv3d"), default="pointcloud",
                   help="with --take: full bullet-time pointcloud (default), or bullet/inpaint|sv3d stills")
    p.add_argument("--glob", default="*.png", help="filename pattern with --frames-dir (default *.png)")
    p.add_argument("--width", type=int, default=None, help="output width in px (aspect preserved)")
    p.add_argument("--fps", type=float, default=None, help="output frame rate")
    p.add_argument("--mode", choices=MODES, default=None, help="default: sweep (1 camera) / orbit (multi)")
    p.add_argument("--orbit-deg", type=float, default=None, help="sweep amplitude / orbit angle (deg)")
    p.add_argument("--freeze", type=int, default=None, help="capture frame to freeze on (default middle)")
    p.add_argument("--orbit-seconds", type=float, default=3.0)
    p.add_argument("--pitch", type=float, default=0.0, help="extra elevation during freeze (deg)")
    p.add_argument("--edge-jump", type=float, default=0.10, help="depth edge filter ratio (0 disables)")
    p.add_argument("--island-erosions", type=int, default=2, help="stereo depth-speckle opening radius")
    p.add_argument("--use-ai", action="store_true",
                   help="with --source pointcloud: blend bullet/inpaint views during the freeze orbit")
    p.add_argument("--boomerang", action="store_true",
                   help="append reversed frames for a seamless ping-pong loop (inpaint / frames-dir)")
    p.add_argument("--compare", action="store_true",
                   help="with --source inpaint: side-by-side raw render | AI inpaint comparison")
    p.add_argument("--crf", type=int, default=18, help="FFmpeg CRF quality (lower = sharper, default 18)")
    p.add_argument("--max-colors", type=int, default=256, help="GIF palette size (2..256)")
    p.add_argument("--progress", action="store_true", help="print progress while rendering")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    try:
        if args.frames_dir:
            if not args.out:
                raise VideoExportError("--out is required when using --frames-dir")
            res = export_frames_dir_video(
                args.frames_dir, args.out,
                fps=args.fps if args.fps is not None else 30.0,
                pattern=args.glob, width=args.width, boomerang=args.boomerang,
                crf=args.crf, max_colors=args.max_colors,
            )
        else:
            res = export_take_video(
                args.take, out_path=args.out, source=args.source,
                width=args.width, fps=args.fps, mode=args.mode, orbit_deg=args.orbit_deg,
                freeze=args.freeze, orbit_seconds=args.orbit_seconds, pitch=args.pitch,
                edge_jump=args.edge_jump, island_erosions=args.island_erosions,
                use_ai=args.use_ai, boomerang=args.boomerang, compare=args.compare,
                crf=args.crf, max_colors=args.max_colors, progress=args.progress,
            )
    except (VideoExportError, ValueError, OSError, KeyError) as exc:
        sys.stderr.write("[export-video] error: %s\n" % exc)
        return 2
    print("[export-video] wrote %s: %dx%d, %d frames @ %.1f fps (%.2f MB)"
          % (res["path"], res["width"], res["height"], res["frame_count"], res["fps"], res["bytes"] / 1e6))
    return 0
