"""Command line entry point:  python -m bt <command> [...]

Each pipeline stage lives in its own module exposing ``register(subparsers)``
(which adds a sub-command and sets ``func=main``) and ``main(args) -> int``.
Modules are imported lazily-tolerantly so that, e.g., a missing ZED SDK only
breaks ``capture`` and not the rest of the tool.
"""
from __future__ import annotations

import argparse
import importlib
import sys

STAGES = [
    "fusion",
    "rear_fusion",
    "render_fusion",
    "virtual_rig",
    "rig_quality",
    "object_layers",
    "control",
    "concert",
    "concert_live",
    "concert_sound",
    "concert_ue",
    "highlight",
    "rehearsal",
    "doctor",         # doctor    : check Python, GPU, ZED USB link, ComfyUI, UE5, FFmpeg
    "mock_capture",   # mock      : synthetic take, no hardware
    "capture_zed",    # capture   : ZED 2i live / SVO -> take
    "comfy_stage",    # comfy     : ComfyUI novel-view inpaint / SV3D orbit
    "export_web",     # export-web: take -> browser bullet-time viewer data
    "preview",        # view      : local HTTP preview server for viewer/index.html
    "export_video",   # export-video: take / AI views / MRQ PNGs -> MP4 or GIF
    "export_unreal",  # export-unreal: take -> glTF frames + sequence manifest
    "export_gs",      # export-gs : take -> 3DGS/4DGS PLY frames + transforms.json
]


def _info(args) -> int:
    from .bundle import Take

    try:
        take = Take.load(args.take)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.stderr.write("info: cannot load take %r (expected a folder with take.json): %s%s\n"
                         % (args.take, "missing field " if isinstance(exc, KeyError) else "", exc))
        return 2
    print("take      :", take.name, "(%s)" % take.source)
    print("root      :", take.root)
    print("frames    : %d @ %.2f fps" % (take.frame_count, take.fps))
    print("pivot     :", ["%.3f" % v for v in take.pivot])
    for c in take.cameras:
        print("  %-6s %4dx%-4d fx=%.1f fy=%.1f pos=%s serial=%s"
              % (c.id, c.width, c.height, c.fx, c.fy, ["%.2f" % v for v in c.position], c.serial))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m bt", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    p = sub.add_parser("info", help="print a take's metadata")
    p.add_argument("take")
    p.set_defaults(func=_info)
    for name in STAGES:
        try:
            mod = importlib.import_module("." + name, __package__)
        except ImportError as exc:  # keep other commands usable
            sys.stderr.write("[bt] stage %s unavailable: %s\n" % (name, exc))
            continue
        mod.register(sub)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
