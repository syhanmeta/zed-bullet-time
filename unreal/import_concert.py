"""Run in a dedicated UE 5.8 editor. Creates a new concert map and sequence."""
import importlib.util
import json
import os
from pathlib import Path
import traceback

import unreal


def build(base):
    manifest = base/"manifest.json"
    m = json.loads(manifest.read_text(encoding="utf8"))
    content = m["content_path"]
    level = content+"/Stage"
    if unreal.EditorAssetLibrary.does_asset_exist(level):
        raise RuntimeError("Stage already exists. Open "+level+" or export a new package.")
    editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not editor.new_level(level):
        raise RuntimeError("Could not create concert level")
    spec = importlib.util.spec_from_file_location("concert_importer",str(base/"import_bullet_time.py"))
    impl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(impl)
    summary = impl.build(str(manifest))
    if summary["frames"]!=len(m["frames"]):
        raise RuntimeError("Incomplete concert mesh import")
    seq = unreal.load_asset(summary["sequence"])
    summary["level"] = level
    summary["view"] = m["plan_meta"]["view"]
    if m.get("music"):
        task = unreal.AssetImportTask()
        task.filename = str(base/"music.wav")
        task.destination_path = content+"/Audio"
        task.automated = True
        task.save = True
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        wave = next(o for o in task.get_objects() if isinstance(o,unreal.SoundWave))
        track = impl.add_root_track(seq,unreal.MovieSceneAudioTrack)
        section = track.add_section()
        section.set_sound(wave)
        section.set_range(0,len(m["plan"]))
        summary["audio"] = section.get_sound().get_path_name()
        summary["audio_frames"] = section.get_end_frame()-section.get_start_frame()
        summary["audio_seconds"] = float(wave.get_editor_property("duration"))
        if summary["audio_frames"]!=len(m["plan"]):
            raise RuntimeError("Unexpected sound range")
    if not unreal.EditorAssetLibrary.save_loaded_asset(seq,False):
        raise RuntimeError("Sequence save failed")
    unreal.LevelSequenceEditorBlueprintLibrary.open_level_sequence(seq)
    return summary


if __name__=="__main__":
    base = Path(__file__).resolve().parent
    try:
        result = build(base)
        unreal.log("Orbit concert ready "+str(result))
    except Exception:
        result = {"error":traceback.format_exc()}
        unreal.log_error(result["error"])
    (base/"ue_result.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    if os.getenv("ORBIT_CONCERT_QA")=="1":
        unreal.SystemLibrary.quit_editor()
