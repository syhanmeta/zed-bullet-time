"""Run only in a disposable editor process. Read the resulting point counts and quit."""
import builtins
import json
import os
from pathlib import Path
import runpy
import sys
import time

import unreal

destination = Path(os.environ["ORBIT_CLOUD_REPORT"])
sys.argv = ["concert_cloud.py",os.environ["ORBIT_CLOUD_URL"]]
runpy.run_path(str(Path(__file__).with_name("concert_cloud.py")))
started = time.monotonic()
results = []


def measure(delta):
    live = builtins.orbit_cloud
    elapsed = time.monotonic()-started
    if not live.stop.is_set() and live.frames>len(results):
        results.append(dict(seq=live.meta["seq"],points=live.cloud.get_num_points(),
                            visible=live.cloud.get_num_visible_points(),elapsed=elapsed))
    if len(results)>=30 or elapsed>18 or live.stop.is_set():
        unreal.unregister_slate_post_tick_callback(handle)
        live.close()
        destination.write_text(json.dumps(results))
        unreal.SystemLibrary.quit_editor()


handle = unreal.register_slate_post_tick_callback(measure)
