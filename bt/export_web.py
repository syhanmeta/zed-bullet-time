"""Export a take for the browser bullet-time viewer (viewer/index.html, raw WebGL2).

    python -m bt export-web --take captures/demo [--max-width 480] [--frames a:b]
                            [--mode sweep|orbit] [--orbit-deg D] [--freeze F]
                            [--orbit-seconds 3] [--pitch 0]

Output ``<take>/web/``::

    manifest.json            cameras (scaled intrinsics + world_from_cam), plan, bodies, ai views
    cam0/000000.png          RGB, downsampled with Pillow BOX filtering
    cam0/000000.depth        raw uint16 little-endian millimetres, same size as the PNG, 0 = invalid

Depth is never averaged across edges: each output pixel takes the lower median of the
valid source samples inside its footprint (always a real sample value), then
``geometry.filter_depth_edges`` removes the remaining flying pixels.

The bullet-time plan is laid out in capture-frame time over the exported range, so with
``--frames a:b:step`` (or skipped incomplete frames) each shot shows the latest exported frame
at or before its capture frame and playback stays real-time at the take's fps.

View it with:  python -m http.server 8000 --bind 127.0.0.1   (from the repo root), then open
http://127.0.0.1:8000/viewer/index.html?take=../captures/demo/web/manifest.json
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

import numpy as np
from PIL import Image

from .bundle import Take
from .geometry import filter_depth_edges
from .timeline import bullet_time_plan, default_mode, default_orbit_deg

WEB_FORMAT = "zed-bullet-time-web/1"
RGB_TEMPLATE = "{cam}/{{frame:06d}}.png"
DEPTH_TEMPLATE = "{cam}/{{frame:06d}}.depth"
_RESAMPLING = getattr(Image, "Resampling", Image)  # Pillow >= 9.1 has Image.Resampling
VIEWER_DIR = Path(__file__).resolve().parent.parent / "viewer"


# ------------------------------------------------------------------ helpers
def parse_frames(spec: Optional[str], frame_count: int) -> List[int]:
    """'a:b' / 'a:b:step' / 'a:' / ':b' / 'n' (python slice semantics) -> capture indices."""
    all_frames = range(int(frame_count))
    if spec is None or str(spec).strip() in ("", ":"):
        return list(all_frames)
    s = str(spec).strip()
    if ":" not in s:
        i = int(s)
        if not 0 <= i < frame_count:
            raise ValueError("frame %d outside 0..%d" % (i, frame_count - 1))
        return [i]
    parts = [p.strip() for p in s.split(":")]
    if len(parts) > 3:
        raise ValueError("bad --frames %r (use a:b or a:b:step)" % spec)
    vals = [int(p) if p else None for p in parts] + [None] * (3 - len(parts))
    out = list(all_frames[slice(vals[0], vals[1], vals[2])])
    if not out:
        raise ValueError("--frames %r selects no frames (take has %d)" % (spec, frame_count))
    return out


def web_size(width: int, height: int, max_width: int) -> Tuple[int, int]:
    """Downsampled size keeping the aspect ratio; never upsamples."""
    w = int(min(width, max(8, int(max_width))))
    h = max(1, int(round(height * w / float(width))))
    return w, h


def downsample_depth(depth_m: np.ndarray, width: int, height: int) -> np.ndarray:
    """Edge-safe depth resize: lower median of the valid samples in each footprint.

    Every output value is an actual input sample (no averaging across depth edges);
    invalid inputs (0 / NaN) are ignored and a footprint with no valid sample stays 0.
    """
    d = np.asarray(depth_m, dtype=np.float32)
    H, W = d.shape
    if (W, H) == (width, height):
        out = d.copy()
        out[~(np.isfinite(out) & (out > 0))] = 0.0
        return out
    sx, sy = width / float(W), height / float(H)
    nx, ny = max(1, int(math.ceil(W / float(width)))), max(1, int(math.ceil(H / float(height))))
    # nx*ny sub-sample positions spread evenly over each output pixel's footprint
    xs = [np.clip(np.floor((np.arange(width) + (i + 0.5) / nx) / sx), 0, W - 1).astype(np.int64) for i in range(nx)]
    ys = [np.clip(np.floor((np.arange(height) + (j + 0.5) / ny) / sy), 0, H - 1).astype(np.int64) for j in range(ny)]
    samples = np.stack([d[y[:, None], x[None, :]] for y in ys for x in xs])  # (K, h, w)
    valid = np.isfinite(samples) & (samples > 0)
    samples = np.where(valid, samples, np.inf)
    samples.sort(axis=0)
    cnt = valid.sum(axis=0)
    idx = np.maximum(cnt - 1, 0) // 2  # lower median -> nearer surface on ties
    out = np.take_along_axis(samples, idx[None], axis=0)[0]
    out[cnt == 0] = 0.0
    return out.astype(np.float32)


def depth_to_u16_mm(depth_m: np.ndarray) -> np.ndarray:
    d = np.asarray(depth_m, dtype=np.float64)
    q = np.where(np.isfinite(d) & (d > 0), np.round(d * 1000.0), 0.0)
    return np.clip(q, 0, 65535).astype(np.uint16)


def write_depth_raw(path: Path, depth_mm_u16: np.ndarray) -> None:
    Path(path).write_bytes(np.ascontiguousarray(depth_mm_u16, dtype="<u2").tobytes())


def read_depth_raw(path: Path, width: int, height: int) -> np.ndarray:
    """Inverse of write_depth_raw (used by tests / tools): uint16 millimetres (h, w)."""
    return np.frombuffer(Path(path).read_bytes(), dtype="<u2").reshape(int(height), int(width))


def _rel(target: Path, start: Path) -> str:
    """Relative POSIX path; raises ValueError for different drives on Windows."""
    return Path(os.path.relpath(str(target), str(start))).as_posix()


def _first(d: Dict[str, Any], keys: Sequence[str], default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def discover_ai(take_root: Path, out_dir: Path) -> List[Dict[str, Any]]:
    """Collect generated novel-view sets from ``<take>/bullet/*/index.json``.

    Accepted index.json shapes (tolerant: the comfy stage owns the format):
      {"label"?, "kind"?, "frame"|"freeze_frame"|"capture_frame"?, "views": [view, ...]}
      or a bare list of views; view = {"file"|"image"|"path", "yaw_deg"|"yaw", "pitch_deg"|"pitch"}.
    Views whose image file does not exist are dropped; sets without views are skipped.
    """
    bullet = Path(take_root) / "bullet"
    out: List[Dict[str, Any]] = []
    if not bullet.is_dir():
        return out
    for idx_file in sorted(bullet.glob("*/index.json")):
        sub = idx_file.parent
        try:
            data = json.loads(idx_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print("  [export-web] skipping %s: %s" % (idx_file, exc))
            continue
        meta = data if isinstance(data, dict) else {}
        raw_views = data if isinstance(data, list) else (meta.get("views") or [])
        if not isinstance(raw_views, list):
            print("  [export-web] skipping %s: 'views' is not a list" % idx_file)
            continue
        n = len(raw_views)
        views = []
        for i, v in enumerate(raw_views):
            if isinstance(v, str):
                v = {"file": v}
            if not isinstance(v, dict):
                continue
            f = _first(v, ("file", "image", "path", "filename"))
            # the viewer requests base + file over HTTP: only files inside the set's folder work
            if not f or Path(str(f)).is_absolute() or not (sub / str(f)).is_file():
                continue
            # SV3D-style sets may omit angles: assume an even 360 deg orbit
            yaw = _first(v, ("yaw_deg", "yaw", "azimuth_deg"), 360.0 * i / max(1, n))
            pitch = _first(v, ("pitch_deg", "pitch", "elevation_deg"), 0.0)
            try:
                yaw, pitch = float(yaw), float(pitch)
            except (TypeError, ValueError):
                print("  [export-web] %s: view %r has a non-numeric yaw/pitch, skipped" % (idx_file, f))
                continue
            entry = {"file": Path(str(f)).as_posix(), "yaw_deg": yaw, "pitch_deg": pitch}
            for extra_key in ("render", "mask"):
                ef = v.get(extra_key)
                if ef and not Path(str(ef)).is_absolute() and (sub / str(ef)).is_file():
                    entry[extra_key] = Path(str(ef)).as_posix()
            views.append(entry)
        if not views:
            continue
        try:
            base = _rel(sub, out_dir) + "/"
        except ValueError:  # Windows: --out on another drive than the take
            print("  [export-web] skipping %s: not reachable from %s (different drive)" % (sub, out_dir))
            continue
        frame = _first(meta, ("frame", "freeze_frame", "capture_frame"))
        try:
            frame = int(frame) if frame is not None else None
        except (TypeError, ValueError):
            frame = None
        out.append({
            "label": str(meta.get("label") or sub.name),
            "kind": str(meta.get("kind") or sub.name),
            "frame": frame,
            "base": base,
            "views": views,
        })
    return out


# ------------------------------------------------------------------- export
def export_web(
    take,
    out=None,
    max_width: int = 480,
    frames=None,
    mode: Optional[str] = None,
    orbit_deg: Optional[float] = None,
    freeze: Optional[int] = None,
    orbit_seconds: float = 3.0,
    pitch_deg: float = 0.0,
    edge_jump: float = 0.04,
    progress: bool = False,
) -> Dict[str, Any]:
    """Write ``<take>/web`` (or ``out``) and return the manifest dict."""
    if not isinstance(take, Take):
        take = Take.load(take)
    if take.frame_count <= 0:
        raise ValueError("take %s has no frames" % take.root)
    if not take.cameras:
        raise ValueError("take %s has no cameras" % take.root)
    out_dir = Path(out) if out is not None else Path(take.root) / "web"
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = frames if isinstance(frames, (list, tuple)) else parse_frames(frames, take.frame_count)
    # ascending + unique: playback, the plan and the viewer's frame scrubber assume time order
    wanted = sorted(set(int(f) for f in wanted))
    exported: List[int] = []
    for f in wanted:  # a frame is exported only if every camera has RGB + depth for it
        if all(take.frame_path(c.id, f, "rgb").is_file() and take.frame_path(c.id, f, "depth").is_file()
               for c in take.cameras):
            exported.append(int(f))
        elif progress:
            print("  [export-web] frame %d incomplete, skipped" % f)
    if not exported:
        raise ValueError("no complete frames to export in %s" % take.root)

    cams_json = []
    sizes = {}
    for c in take.cameras:
        w, h = web_size(c.width, c.height, max_width)
        sc = c.scaled(w, h)
        sizes[c.id] = (w, h, max(c.width / float(w), c.height / float(h)))
        (out_dir / c.id).mkdir(parents=True, exist_ok=True)
        cams_json.append({
            "id": c.id, "width": w, "height": h,
            "fx": sc.fx, "fy": sc.fy, "cx": sc.cx, "cy": sc.cy,
            "world_from_cam": [[float(v) for v in row] for row in c.pose],
            "rgb": RGB_TEMPLATE.format(cam=c.id),
            "depth": DEPTH_TEMPLATE.format(cam=c.id),
        })

    for k, f in enumerate(exported):
        for c in take.cameras:
            w, h, factor = sizes[c.id]
            rgb = take.read_rgb(c.id, f)
            im = Image.fromarray(rgb, "RGB")
            if (w, h) != (c.width, c.height):
                im = im.resize((w, h), _RESAMPLING.BOX)
            im.save(out_dir / c.id / ("%06d.png" % f), compress_level=6)
            d = downsample_depth(take.read_depth_m(c.id, f), w, h)
            # a coarser grid makes neighbouring surface samples further apart: relax the threshold
            d = filter_depth_edges(d, max_rel_jump=edge_jump * max(1.0, factor))
            write_depth_raw(out_dir / c.id / ("%06d.depth" % f), depth_to_u16_mm(d))
        if progress and (k % 10 == 0 or k == len(exported) - 1):
            print("  frame %d (%d/%d)" % (f, k + 1, len(exported)), flush=True)

    # ---- bullet-time plan in capture-frame time over [first, last] exported frame. Shots are
    # output frames at take.fps (timeline.py); each shows the latest exported frame at or before
    # its capture frame, so gaps (--frames a:b:step, incomplete frames) keep real-time pacing.
    if mode is None:
        mode = default_mode(len(take.cameras))
    if orbit_deg is None:
        orbit_deg = default_orbit_deg(mode)
    n = len(exported)
    if freeze is None:
        freeze_cap = exported[n // 2]
    else:
        freeze_cap = min(exported, key=lambda f: abs(f - int(freeze)))  # ties -> earlier frame
    first, last = exported[0], exported[-1]
    orbit_frames = max(2, int(round(orbit_seconds * take.fps)))
    plan = bullet_time_plan(last - first + 1, freeze_cap - first, mode=mode, orbit_deg=orbit_deg,
                            orbit_frames=orbit_frames, fps=take.fps, orbit_seconds=orbit_seconds,
                            pitch_deg=pitch_deg)
    plan_json = []
    for s in plan:
        d = s.to_json()
        d["capture_frame"] = exported[bisect.bisect_right(exported, first + s.capture_frame) - 1]
        plan_json.append(d)

    # ---- skeleton layer
    bodies = None
    info = take.body_info
    if info:
        bf = {}
        for f in exported:
            try:
                items = take.read_bodies(f)
            except (OSError, ValueError) as exc:  # one broken bodies/*.json must not sink the export
                print("  [export-web] bodies frame %d unreadable, skipped: %s" % (f, exc))
                continue
            if isinstance(items, list) and items:
                bf[str(f)] = [{"id": int(b.get("id", i)), "keypoints": b.get("keypoints", [])}
                              for i, b in enumerate(items)]
        bodies = {"format": info.get("format"), "bones": info.get("bones") or [],
                  "names": info.get("names"), "frames": bf}

    manifest = {
        "format": WEB_FORMAT,
        "name": take.name,
        "fps": float(take.fps),
        "frame_count": n,  # number of exported frames (capture indices are in "frames")
        "capture_frame_count": int(take.frame_count),
        "frames": exported,
        "pivot": [float(v) for v in take.pivot],
        "world_up": [float(v) for v in take.world_up],
        "depth_scale_m": 0.001,
        "cameras": cams_json,
        "plan": plan_json,
        "plan_meta": {
            "mode": mode,
            "orbit_deg": float(orbit_deg),
            "freeze_frame": int(freeze_cap),
            "orbit_frames": orbit_frames,
            "pitch_deg": float(pitch_deg),
            "reference_camera": take.cameras[0].id,
        },
        "bodies": bodies,
        "ai": discover_ai(Path(take.root), out_dir),
    }
    tmp = out_dir / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out_dir / "manifest.json")
    return manifest


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())


def viewer_hint(manifest_path, viewer_dir=VIEWER_DIR, port: int = 8000) -> List[str]:
    """Lines telling the user how to serve and open an export in viewer/index.html.

    The HTTP server must serve one folder that contains both the viewer and the export, and
    ``?take=`` is the manifest URL path relative to viewer/index.html (never a file path).
    """
    # abspath, not resolve(): before Python 3.10, Path.resolve() on Windows could return a relative
    # path for a location that does not exist yet
    man = Path(os.path.abspath(str(manifest_path)))
    vdir = Path(os.path.abspath(str(viewer_dir)))
    try:
        root = Path(os.path.commonpath([str(man.parent), str(vdir)]))
        take_rel = _rel(man, vdir)
    except ValueError:  # Windows: different drives
        return ["view: the viewer (%s) and this export (%s) are on different drives, so one web server"
                " cannot serve both. Re-export with --out <folder inside %s>." % (vdir, man.parent, vdir.parent)]
    if root.parent == root:  # only the drive / filesystem root is shared
        return ["view: the export (%s) shares no folder with the viewer (%s) below the drive root."
                " Re-export with --out <folder inside %s> (e.g. %s)."
                % (man.parent, vdir, vdir.parent, vdir.parent / "captures" / man.parent.parent.name / "web")]
    url = "http://127.0.0.1:%d/%s?take=%s" % (port, quote(_rel(vdir / "index.html", root)), quote(take_rel, safe="/"))
    if root == vdir.parent:
        serve = "python -m http.server %d --bind 127.0.0.1   (from %s)" % (port, root)
    else:
        serve = 'python -m http.server %d --bind 127.0.0.1 --directory "%s"' % (port, root)
    return ["view: " + serve, "      then open " + url]


# --------------------------------------------------------------------- CLI
def register(subparsers) -> None:
    p = subparsers.add_parser("export-web", help="take -> browser bullet-time viewer data (<take>/web)")
    p.add_argument("--take", required=True, help="take directory (contains take.json)")
    p.add_argument("--out", default=None, help="output directory (default <take>/web)")
    p.add_argument("--max-width", type=int, default=480, help="downsample width per camera (px)")
    p.add_argument("--frames", default=None, help="capture frame range a:b[:step] (default all)")
    p.add_argument("--mode", choices=("sweep", "orbit"), default=None,
                   help="bullet-time camera move (default: sweep for 1 camera, orbit for more)")
    p.add_argument("--orbit-deg", type=float, default=None, help="sweep amplitude / orbit angle (deg)")
    p.add_argument("--freeze", type=int, default=None, help="capture frame to freeze on (default middle)")
    p.add_argument("--orbit-seconds", type=float, default=3.0)
    p.add_argument("--pitch", type=float, default=0.0, help="extra elevation during the freeze (deg)")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    take_path = Path(args.take)
    if not (take_path / "take.json").is_file() and not take_path.is_file():
        print("export-web: no take.json in %s (create one with: python -m bt mock --out %s)"
              % (take_path, take_path))
        return 2
    try:
        take = Take.load(take_path)
        print("export-web: %s (%d frames x %d camera(s))" % (take.root, take.frame_count, len(take.cameras)))
        m = export_web(take, out=args.out, max_width=args.max_width, frames=args.frames, mode=args.mode,
                       orbit_deg=args.orbit_deg, freeze=args.freeze, orbit_seconds=args.orbit_seconds,
                       pitch_deg=args.pitch, progress=True)
    except (ValueError, OSError, KeyError) as exc:  # KeyError: take.json lacks a required field
        print("export-web: error: %s%s" % ("missing field " if isinstance(exc, KeyError) else "", exc))
        return 1
    out_dir = Path(args.out) if args.out else Path(take.root) / "web"
    c0 = m["cameras"][0]
    print("wrote %s: %d frames, %d camera(s) at %dx%d, plan %d shots (%s %.0f deg), %.1f MB"
          % (out_dir, m["frame_count"], len(m["cameras"]), c0["width"], c0["height"], len(m["plan"]),
             m["plan_meta"]["mode"], m["plan_meta"]["orbit_deg"], _dir_size(out_dir) / 1e6))
    for line in viewer_hint(out_dir / "manifest.json"):
        print(line)
    return 0
