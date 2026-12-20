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
dropout = os.environ.get("ORBIT_TEST_DROPOUT")=="1"


def measure(dt):
    obj = builtins.orbit_live
    try:
        cleared = dropout and results and not obj.meta
        if (obj.meta.get("matched") or obj.meta.get("source")=="review" or (dropout and obj.meta) or cleared) and (
                not results or results[-1].get("sequence")!=obj.meta.get("sequence")):
            resumed = any(r["stage"]=="cleared" for r in results)
            stage = ("cleared" if cleared else "rear_lost" if not obj.meta.get("matched") else
                     "pose_lost" if not obj.meta.get("freed") else "recovered" if resumed else "paired")
            pixels = [unreal.RenderingLibrary.read_render_target_pixel(obj.world,x,320,180) for x in obj.targets]
            left = unreal.RenderingLibrary.read_render_target_pixel(obj.world,obj.targets[0],20,180)
            actual = None
            if obj.meta.get("camera_updated"):
                actor = obj.camera.actor
                pos = actor.get_actor_location()
                rot = actor.get_actor_rotation()
                fov = actor.get_component_by_class(unreal.CameraComponent).get_editor_property("field_of_view")
                actual = [pos.x,pos.y,pos.z,rot.yaw,rot.pitch,rot.roll,fov]
            results.append(dict(obj.meta,actual=actual,stage=stage,left_red=left.r,pixels=[[p.r,p.g,p.b] for p in pixels],elapsed=time.monotonic()-start))
        done = sum(r["stage"]=="recovered" for r in results)>=5 if dropout else len(results)>=30
        if not done and not obj.stop.is_set() and time.monotonic()-start<18:
            return
        report.write_text(json.dumps(results),encoding="utf8")
    except Exception as exc:
        report.write_text(repr(exc))
    unreal.unregister_slate_post_tick_callback(handle)
    obj.close()
    unreal.SystemLibrary.quit_editor()


handle = unreal.register_slate_post_tick_callback(measure)
