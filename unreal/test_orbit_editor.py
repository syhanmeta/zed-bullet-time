"""Dedicated unattended editor smoke test. Quits this editor after measuring both textures."""
import builtins
import json
import os
from pathlib import Path
import runpy
import time
import unreal

report = Path(os.environ["ORBIT_TEST_REPORT"])
runpy.run_path(str(Path(__file__).with_name("orbit_live.py")))
start = time.monotonic()
results = []


def measure(dt):
    obj = builtins.orbit_live
    try:
        if obj.meta.get("matched") and (not results or results[-1]["sequence"]!=obj.meta["sequence"]):
            pixels = [unreal.RenderingLibrary.read_render_target_pixel(obj.world,x,320,180) for x in obj.targets]
            results.append(dict(obj.meta,pixels=[[p.r,p.g,p.b] for p in pixels],elapsed=time.monotonic()-start))
        if len(results)<30 and not obj.stop.is_set() and time.monotonic()-start<18:
            return
        report.write_text(json.dumps(results),encoding="utf8")
    except Exception as exc:
        report.write_text(repr(exc))
    unreal.unregister_slate_post_tick_callback(handle)
    obj.close()
    unreal.SystemLibrary.quit_editor()


handle = unreal.register_slate_post_tick_callback(measure)
