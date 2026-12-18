"""Render a zed-bullet-time Level Sequence via Unreal Engine Movie Render Queue (MRQ).

Runs INSIDE Unreal Engine (target UE 5.3+, verified on UE 5.8.4) with the
"Python Editor Script Plugin" and "Movie Render Queue" (MovieRenderPipeline) plugins
enabled.

Usage modes
-----------
1. Interactive Unreal Editor (Output Log > Cmd) -- PIE GPU render:
       py "C:/path/unreal/render_bullet_time.py" "C:/path/captures/demo/unreal/manifest.json" "C:/out/dir"

2. Unattended CLI GPU render (verified on UE 5.8.4):
   Note: ``UnrealEditor-Cmd.exe -NullRHI`` cannot render Deferred GPU passes.
   Two verified unattended GPU workflows:

   (a) Lightweight ``-game`` MRQ render (2-step, fastest & farm-ready):
       Step 1 (save MRQ queue asset, runs headless with ``-NullRHI``):
           $env:BT_MANIFEST="C:/path/captures/demo/unreal/manifest.json"
           $env:BT_RENDER_OUT="D:/UnrealProjects58/ZedBulletTime/Saved/MovieRenders/demo"
           $env:BT_RENDER_RES="1280x720"; $env:BT_RENDER_FORMAT="png"; $env:BT_RENDER_FRAMES="0:5"
           $env:BT_RENDER_LEVEL="/Game/Smoke/BT_MannequinLevel"; $env:BT_RENDER_MODE="save_queue"
           & "UnrealEditor-Cmd.exe" "D:/Project/Proj.uproject" -ExecutePythonScript="C:/path/unreal/render_bullet_time.py" -unattended -nop4 -nosplash -NullRHI
       Step 2 (GPU render, exits cleanly with code 0 when done):
           & "UnrealEditor-Cmd.exe" "D:/Project/Proj.uproject" "/Game/Smoke/BT_MannequinLevel" -game "-MoviePipelineConfig=/Game/BulletTime/demo/MRQ_BulletTime_demo.MRQ_BulletTime_demo" -NoLoadingScreen -NoScreenMessages -unattended -windowed -resx=1280 -resy=720

   (b) Single-command Editor PIE render (``-ExecCmds`` keeps editor ticking until ``BT_RENDER_QUIT=1``):
           $env:BT_MANIFEST="..."; $env:BT_RENDER_OUT="..."; $env:BT_RENDER_QUIT="1"
           & "UnrealEditor.exe" "D:/Project/Proj.uproject" "/Game/Smoke/BT_MannequinLevel" -ExecCmds="py C:/path/unreal/render_bullet_time.py" -nop4 -nosplash -unattended

Environment variables (all optional if positional args / manifest defaults are used):
  BT_MANIFEST                manifest.json path (or folder containing manifest.json)
  BT_RENDER_OUT              output directory (default: <manifest_dir>/renders)
  BT_RENDER_RES              WxH resolution, e.g. 1280x720 (default: manifest camera res)
  BT_RENDER_FORMAT           png | exr (default: png)
  BT_RENDER_FRAMES           start:end display-rate frame range, e.g. 0:5 (default: full sequence)
  BT_RENDER_LEVEL            /Game/... map path (default: current editor world)
  BT_RENDER_SPATIAL_SAMPLES  AA spatial sample count (default: 1)
  BT_RENDER_TEMPORAL_SAMPLES AA temporal sample count (default: 1)
  BT_RENDER_WARMUP           engine/render warm-up frames (default: 0)
  BT_RENDER_FILE_FORMAT      output filename template (default: {sequence_name}.{frame_number})
  BT_RENDER_MODE             pie | queue_only | save_queue (default: pie)
  BT_RENDER_QUIT             1 to quit editor when render completes (for CLI automation)
  BT_RENDER_REPORT           optional JSON path to record render status & output files
"""
import glob
import json
import os
import sys
from fractions import Fraction

import unreal

MANIFEST = r""  # optional fallback when run via Tools > Execute Python Script...

# Module-level references keep UObjects alive until async PIE callbacks finish
# (see UE Engine MoviePipelineEditorExample.py).
_ACTIVE_EXECUTOR = None
_ACTIVE_STATE = None


def _log(msg):
    unreal.log("[BulletTime MRQ] %s" % msg)


def _warn(msg):
    unreal.log_warning("[BulletTime MRQ] %s" % msg)


def _err(msg):
    unreal.log_error("[BulletTime MRQ] %s" % msg)


def _first(*fns):
    errors = []
    for fn in fns:
        try:
            return fn()
        except Exception as exc:
            errors.append("%s: %s" % (type(exc).__name__, exc))
    raise RuntimeError("no Unreal API variant worked: " + " | ".join(errors))


def _object_path(asset_path):
    """Normalize '/Game/Foo/Bar' -> '/Game/Foo/Bar.Bar' for SoftObjectPath."""
    p = str(asset_path or "").strip().split(":", 1)[0]
    if not p:
        return ""
    head, sep, tail = p.rpartition("/")
    if not sep:
        return p
    if "." in tail:
        return p
    return "%s/%s.%s" % (head, tail, tail)


def _package_path(asset_path):
    """Normalize '/Game/Foo/Bar.Bar' -> '/Game/Foo/Bar'."""
    p = str(asset_path or "").strip().split(":", 1)[0]
    head, sep, tail = p.rpartition("/")
    if not sep:
        return p
    return "%s/%s" % (head, tail.split(".", 1)[0])


def parse_resolution(text, default=(1280, 720)):
    """Parse 'WxH' (e.g. '1280x720') -> (width, height)."""
    if text is None or not str(text).strip():
        return int(default[0]), int(default[1])
    raw = str(text).strip().lower().replace("*", "x")
    parts = raw.split("x")
    if len(parts) != 2:
        raise ValueError("invalid resolution %r (expected WxH, e.g. 1280x720)" % text)
    w, h = int(parts[0].strip()), int(parts[1].strip())
    if w <= 0 or h <= 0:
        raise ValueError("resolution must be positive (got %dx%d)" % (w, h))
    return w, h


def parse_frame_range(text):
    """Parse 'start:end' -> (start, end) or None if empty."""
    if text is None or not str(text).strip():
        return None
    raw = str(text).strip()
    sep = ":" if ":" in raw else ("-" if "-" in raw else None)
    if sep is None:
        raise ValueError("invalid frame range %r (expected start:end, e.g. 0:5)" % text)
    a, b = raw.split(sep, 1)
    start, end = int(a.strip()), int(b.strip())
    if end <= start:
        raise ValueError("frame range end must be > start (got %d:%d)" % (start, end))
    return start, end


def _frame_rate(fps):
    fps = float(fps)
    if abs(fps - round(fps)) < 1e-6:
        return unreal.FrameRate(numerator=int(round(fps)), denominator=1)
    ntsc = round(fps * 1.001)
    if ntsc and abs(fps - ntsc * 1000.0 / 1001.0) < 0.005:
        return unreal.FrameRate(numerator=int(ntsc * 1000), denominator=1001)
    f = Fraction(fps).limit_denominator(1000)
    return unreal.FrameRate(numerator=f.numerator, denominator=f.denominator)


def _current_editor_level_path():
    try:
        world = _first(lambda: unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world(),
                       lambda: unreal.EditorLevelLibrary.get_editor_world())
        if world is not None:
            p = str(world.get_path_name())
            if p and not p.startswith("/Temp/"):
                return _object_path(p)
    except Exception:
        pass
    return None


def load_manifest(manifest_path):
    path = os.path.abspath(str(manifest_path))
    if os.path.isdir(path):
        path = os.path.join(path, "manifest.json")
    if not os.path.isfile(path):
        raise ValueError("manifest not found: %s" % path)
    with open(path, "r", encoding="utf-8") as f:
        m = json.load(f)
    if not str(m.get("format", "")).startswith("zed-bullet-time-unreal/"):
        raise ValueError("%s is not a zed-bullet-time Unreal manifest" % path)
    return path, m


def resolve_options(argv=None, env=None):
    """Merge CLI args (sys.argv[1:]) and BT_* environment variables into an options dict."""
    args = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in args if str(a).strip()]
    environ = os.environ if env is None else env

    manifest = args[0] if len(args) >= 1 else (environ.get("BT_MANIFEST") or MANIFEST)
    if not manifest:
        raise ValueError('usage: py "render_bullet_time.py" "<manifest.json>" [out_dir] '
                         "(or set BT_MANIFEST env var)")
    out_dir = args[1] if len(args) >= 2 else environ.get("BT_RENDER_OUT")
    fmt = (environ.get("BT_RENDER_FORMAT") or "png").strip().lower()
    if fmt not in ("png", "exr"):
        raise ValueError("BT_RENDER_FORMAT must be 'png' or 'exr' (got %r)" % fmt)
    mode = (environ.get("BT_RENDER_MODE") or "pie").strip().lower()
    if mode not in ("pie", "queue_only", "save_queue"):
        raise ValueError("BT_RENDER_MODE must be 'pie', 'queue_only', or 'save_queue' (got %r)" % mode)

    quit_raw = str(environ.get("BT_RENDER_QUIT") or "").strip().lower()
    return {
        "manifest_path": manifest,
        "out_dir": out_dir,
        "res_text": environ.get("BT_RENDER_RES"),
        "fmt": fmt,
        "frames_text": environ.get("BT_RENDER_FRAMES"),
        "level_path": environ.get("BT_RENDER_LEVEL"),
        "spatial_samples": max(1, int(environ.get("BT_RENDER_SPATIAL_SAMPLES") or 1)),
        "temporal_samples": max(1, int(environ.get("BT_RENDER_TEMPORAL_SAMPLES") or 1)),
        "warmup_frames": max(0, int(environ.get("BT_RENDER_WARMUP") or 0)),
        "file_name_format": environ.get("BT_RENDER_FILE_FORMAT") or "{sequence_name}.{frame_number}",
        "mode": mode,
        "quit_on_finish": quit_raw in ("1", "true", "yes", "on"),
        "report_path": environ.get("BT_RENDER_REPORT"),
    }


def configure_job(queue, sequence_path, level_path, out_dir, resolution, fmt="png",
                  frame_range=None, fps=None, job_name="BulletTime",
                  spatial_samples=1, temporal_samples=1, warmup_frames=0,
                  file_name_format="{sequence_name}.{frame_number}"):
    """Allocate and configure a MoviePipelineExecutorJob on ``queue``.

    verified (UE 5.8.4): MoviePipelineQueue.allocate_new_job, MoviePipelineExecutorJob
    (.job_name, .sequence, .map, .get_configuration()), MoviePipelinePrimaryConfig
    (.find_or_add_setting_by_class, .initialize_transient_settings),
    MoviePipelineDeferredPassBase, MoviePipelineImageSequenceOutput_PNG/_EXR,
    MoviePipelineOutputSetting, MoviePipelineAntiAliasingSetting.
    """
    out_dir_abs = os.path.abspath(str(out_dir)).replace("\\", "/")
    os.makedirs(out_dir_abs, exist_ok=True)

    job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
    job.job_name = str(job_name)
    job.sequence = unreal.SoftObjectPath(_object_path(sequence_path))
    if level_path:
        job.map = unreal.SoftObjectPath(_object_path(level_path))

    cfg = job.get_configuration()

    # Deferred render pass
    cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)

    # Image sequence output format (PNG or EXR)
    fmt_low = str(fmt or "png").strip().lower()
    if fmt_low == "exr":
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_EXR)
    elif fmt_low == "png":
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
    else:
        raise ValueError("unsupported render format %r (expected 'png' or 'exr')" % fmt)

    # Output path, resolution, frame range, framerate
    out_set = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
    try:
        out_set.set_editor_property("output_directory", unreal.DirectoryPath(out_dir_abs))
    except Exception:
        out_set.output_directory.set_editor_property("path", out_dir_abs)
    out_set.set_editor_property("file_name_format", str(file_name_format))
    out_set.set_editor_property("output_resolution", unreal.IntPoint(int(resolution[0]), int(resolution[1])))
    out_set.set_editor_property("override_existing_output", True)
    out_set.set_editor_property("auto_version", False)
    out_set.set_editor_property("zero_pad_frame_numbers", 4)
    if fps is not None and float(fps) > 0:
        try:
            out_set.set_editor_property("use_custom_frame_rate", True)
            out_set.set_editor_property("output_frame_rate", _frame_rate(fps))
        except Exception:
            pass
    if frame_range is not None:
        start_f, end_f = int(frame_range[0]), int(frame_range[1])
        out_set.set_editor_property("use_custom_playback_range", True)
        out_set.set_editor_property("custom_start_frame", start_f)
        out_set.set_editor_property("custom_end_frame", end_f)

    # Anti-aliasing & warm-up
    aa_cls = getattr(unreal, "MoviePipelineAntiAliasingSetting", None)
    if aa_cls is not None:
        aa = cfg.find_or_add_setting_by_class(aa_cls)
        aa.set_editor_property("spatial_sample_count", max(1, int(spatial_samples)))
        aa.set_editor_property("temporal_sample_count", max(1, int(temporal_samples)))
        aa.set_editor_property("override_anti_aliasing", int(spatial_samples) * int(temporal_samples) > 1)
        aa.set_editor_property("render_warm_up_count", max(0, int(warmup_frames)))
        aa.set_editor_property("engine_warm_up_count", max(0, int(warmup_frames)))

    try:
        cfg.initialize_transient_settings()
    except Exception:
        pass
    return job


def save_queue_asset(queue, asset_name, package_path):
    """Create or reuse a MoviePipelineQueue uasset for CLI ``-MoviePipelineConfig=...`` renders."""
    full = "%s/%s" % (package_path.rstrip("/"), asset_name)
    saved = None
    if unreal.EditorAssetLibrary.does_asset_exist(full):
        existing = unreal.EditorAssetLibrary.load_asset(full)
        if isinstance(existing, unreal.MoviePipelineQueue):
            saved = existing
        else:
            unreal.EditorAssetLibrary.delete_asset(full)
    if saved is None:
        try:
            saved = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                asset_name, package_path, unreal.MoviePipelineQueue, None
            )
        except Exception:
            saved = None
    if saved is not None:
        saved.delete_all_jobs()
        saved.copy_from(queue)
        unreal.EditorAssetLibrary.save_loaded_asset(saved, False)
        return _object_path(full)
    return None


def _write_report(state):
    path = state.get("report_path")
    if not path:
        return
    out_dir = state.get("out_dir")
    ext = state.get("format", "png")
    files = sorted(glob.glob(os.path.join(out_dir, "*." + ext))) if out_dir and os.path.isdir(out_dir) else []
    payload = {
        "success": state.get("success"),
        "error": state.get("error"),
        "sequence": state.get("sequence"),
        "level": state.get("level"),
        "out_dir": out_dir,
        "resolution": list(state.get("resolution", ())),
        "format": ext,
        "frame_range": list(state["frame_range"]) if state.get("frame_range") else None,
        "mode": state.get("mode"),
        "queue_asset": state.get("queue_asset"),
        "file_count": len(files),
        "files": [{"path": f, "bytes": os.path.getsize(f)} for f in files],
    }
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def _on_executor_errored(executor, job, is_fatal, error_msg):
    global _ACTIVE_STATE
    msg = "MRQ error (fatal=%s): %s" % (is_fatal, error_msg)
    _err(msg)
    if _ACTIVE_STATE is not None:
        _ACTIVE_STATE["error"] = msg
        if is_fatal:
            _ACTIVE_STATE["success"] = False
            _write_report(_ACTIVE_STATE)


def _on_executor_finished(executor, success):
    global _ACTIVE_EXECUTOR, _ACTIVE_STATE
    _log("render finished (success=%s)" % success)
    quit_after = False
    if _ACTIVE_STATE is not None:
        _ACTIVE_STATE["success"] = bool(success)
        _write_report(_ACTIVE_STATE)
        quit_after = bool(_ACTIVE_STATE.get("quit_on_finish"))
    _ACTIVE_EXECUTOR = None
    _ACTIVE_STATE = None
    if quit_after:
        try:
            unreal.SystemLibrary.quit_editor()
        except Exception as exc:
            _warn("quit_editor failed: %s" % exc)


def render(manifest_path, out_dir=None, resolution=None, fmt="png", frame_range=None,
           level_path=None, spatial_samples=1, temporal_samples=1, warmup_frames=0,
           file_name_format="{sequence_name}.{frame_number}", mode="pie",
           quit_on_finish=False, report_path=None):
    """Configure MRQ for a zed-bullet-time manifest and launch (or save) the render job."""
    global _ACTIVE_EXECUTOR, _ACTIVE_STATE

    mpath, m = load_manifest(manifest_path)
    take = m["take"]
    content = m.get("content_path") or "/Game/BulletTime/%s" % take
    seq_name = m.get("sequence_name") or "LS_BulletTime_%s" % take
    seq_pkg = "%s/%s" % (content, seq_name)
    seq_obj = _object_path(seq_pkg)

    if not unreal.EditorAssetLibrary.does_asset_exist(seq_pkg):
        raise ValueError("Level Sequence %s not found in Unreal project (run import_bullet_time.py first)" % seq_pkg)

    default_res = m.get("camera", {}).get("resolution") or [1280, 720]
    res = parse_resolution(resolution, default=default_res) if isinstance(resolution, str) or resolution is None else (
        int(resolution[0]), int(resolution[1])
    )
    frange = parse_frame_range(frame_range) if isinstance(frame_range, str) else frame_range
    resolved_out = os.path.abspath(out_dir if out_dir else os.path.join(os.path.dirname(mpath), "renders"))

    resolved_level = _object_path(level_path) if level_path else _current_editor_level_path()
    if not resolved_level:
        raise ValueError("no saved level specified: pass BT_RENDER_LEVEL=/Game/... or open a saved level")

    sub_cls = getattr(unreal, "MoviePipelineQueueSubsystem", None)
    if sub_cls is None:
        raise RuntimeError("MovieRenderPipeline plugin is not enabled (MoviePipelineQueueSubsystem missing)")
    subsystem = unreal.get_editor_subsystem(sub_cls)
    if subsystem.is_rendering() or _ACTIVE_EXECUTOR is not None:
        raise RuntimeError("Movie Render Queue is already rendering")

    editor_queue = subsystem.get_queue()
    private_queue = mode == "save_queue" or (mode == "pie" and bool(editor_queue.get_jobs()))
    queue = unreal.MoviePipelineQueue() if private_queue else editor_queue
    job = configure_job(
        queue=queue,
        sequence_path=seq_obj,
        level_path=resolved_level,
        out_dir=resolved_out,
        resolution=res,
        fmt=fmt,
        frame_range=frange,
        fps=m.get("fps"),
        job_name="BT_%s" % take,
        spatial_samples=spatial_samples,
        temporal_samples=temporal_samples,
        warmup_frames=warmup_frames,
        file_name_format=file_name_format,
    )

    state = {
        "sequence": seq_obj,
        "level": resolved_level,
        "out_dir": resolved_out,
        "resolution": res,
        "format": str(fmt).lower(),
        "frame_range": frange,
        "mode": mode,
        "queue_asset": None,
        "quit_on_finish": bool(quit_on_finish),
        "report_path": report_path,
        "success": None,
        "error": None,
    }

    if mode == "save_queue":
        q_name = "MRQ_BulletTime_%s" % take
        state["queue_asset"] = save_queue_asset(queue, q_name, content)
        state["success"] = bool(state["queue_asset"])
        _write_report(state)
        _log("saved MRQ queue asset %s -> render CLI: UnrealEditor-Cmd.exe <uproject> %s -game "
             '-MoviePipelineConfig="%s" -NoLoadingScreen -NoScreenMessages -unattended -windowed -resx=%d -resy=%d'
             % (state["queue_asset"], _package_path(resolved_level), state["queue_asset"], res[0], res[1]))
        return state

    if mode == "queue_only":
        state["success"] = True
        _write_report(state)
        _log("queued %s -> %s (%dx%d %s, frames=%s)"
             % (seq_obj, resolved_out, res[0], res[1], fmt, frange or "full"))
        return state

    # Interactive / PIE GPU render
    executor = unreal.MoviePipelinePIEExecutor()
    try:
        executor.set_allow_using_unsaved_levels(True)
    except Exception:
        pass
    executor.on_executor_finished_delegate.add_callable_unique(_on_executor_finished)
    executor.on_executor_errored_delegate.add_callable_unique(_on_executor_errored)

    _ACTIVE_EXECUTOR = executor
    _ACTIVE_STATE = state
    _log("starting MRQ render: %s on %s -> %s (%dx%d %s, frames=%s)"
         % (seq_obj, resolved_level, resolved_out, res[0], res[1], fmt, frange or "full"))
    try:
        if private_queue:
            executor.execute(queue)
        else:
            subsystem.render_queue_with_executor_instance(executor)
    except BaseException:
        _ACTIVE_EXECUTOR = None
        _ACTIVE_STATE = None
        raise
    return state


def main(argv=None, env=None):
    try:
        opts = resolve_options(argv=argv, env=env)
        return render(
            manifest_path=opts["manifest_path"],
            out_dir=opts["out_dir"],
            resolution=opts["res_text"],
            fmt=opts["fmt"],
            frame_range=opts["frames_text"],
            level_path=opts["level_path"],
            spatial_samples=opts["spatial_samples"],
            temporal_samples=opts["temporal_samples"],
            warmup_frames=opts["warmup_frames"],
            file_name_format=opts["file_name_format"],
            mode=opts["mode"],
            quit_on_finish=opts["quit_on_finish"],
            report_path=opts["report_path"],
        )
    except (ValueError, RuntimeError) as exc:
        _err(str(exc))
        return None


if __name__ == "__main__":
    main()
