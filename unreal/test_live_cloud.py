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
stage_view = os.getenv("ORBIT_STAGE_VIEW")
if stage_view:
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    sys.argv.append(stage_view)
    if os.getenv("ORBIT_SPATIAL"):
        sys.argv.extend(["1.4","spatial"])
runpy.run_path(str(Path(__file__).with_name("concert_cloud.py")))
started = time.monotonic()
results = []


def measure(delta):
    live = builtins.orbit_cloud
    elapsed = time.monotonic()-started
    if not live.stop.is_set() and live.frames>len(results):
        results.append(dict(seq=live.meta["seq"],points=live.cloud.get_num_points(),
                            visible=live.cloud.get_num_visible_points(),elapsed=elapsed))
        if stage_view:
            location,_ = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_level_viewport_camera_info()
            if live.listener:
                results[-1]["blocks"] = live.listener.blocks
                results[-1]["gain"] = live.listener.level
                results[-1]["age"] = time.monotonic()-live.listener.origin-live.meta["t"] if live.listener.origin else 0
            results[-1]["eye"] = [location.x,location.y,location.z]
        if live.listener and stage_view=="front" and len(results) in (12,18):
            viewport = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
            eye,rot = viewport.get_level_viewport_camera_info()
            rot.yaw = -65 if len(results)==12 else -115
            viewport.set_level_viewport_camera_info(eye,rot)
        if stage_view and len(results) in (8,24,40,56):
            view = {8:"front",24:"wing",40:"back",56:"balcony"}[len(results)]
            if stage_view!="orbit":
                live.aim(view)
            else:
                view = "orbit_%02d"%len(results)
            unreal.AutomationLibrary.take_high_res_screenshot(960,540,str(destination.with_name(view+".png")))
    enough = len(results)>=(72 if stage_view else 30)
    if stage_view=="orbit":
        enough = bool(results and live.angle>=6.284)
    if enough or elapsed>22 or live.stop.is_set():
        unreal.unregister_slate_post_tick_callback(handle)
        original = live.original
        live.close()
        if original and results:
            restored = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_level_viewport_camera_info()
            results[-1]["restored"] = all(abs(getattr(a,k)-getattr(b,k))<.01 for a,b,keys in zip(original,restored,
                [("x","y","z"),("pitch","yaw","roll")]) for k in keys)
            results[-1]["remaining"] = [a.get_actor_label() for a in unreal.get_editor_subsystem(
                unreal.EditorActorSubsystem).get_all_level_actors() if a.get_actor_label().startswith("Orbit ")]
        destination.write_text(json.dumps(results))
        unreal.SystemLibrary.quit_editor()


handle = unreal.register_slate_post_tick_callback(measure)
