"""Run only in a fresh UE editor via bt render-fusion."""
import json
import os
import sys
import traceback

import unreal

root = os.environ["BT_FUSION_DIR"]
sys.path.insert(0, root)


def run(root=root, quit_after=True):
    import import_bullet_time as importer
    import render_bullet_time as mrq
    path = os.path.join(root, "manifest.json")
    with open(path, encoding="utf8") as f:
        m = json.load(f)
    dest = m["content_path"]
    level = dest + "/Map_" + m["take"]
    editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not editor.new_level(level):
        raise RuntimeError("Cannot create " + level)
    result = importer.build(path)
    if result["frames"] != 1:
        raise RuntimeError("Expected a single imported mesh")
    material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_Fused", dest, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mel = unreal.MaterialEditingLibrary
    color = mel.create_material_expression(material, unreal.MaterialExpressionVertexColor, -300, 0)
    if not mel.connect_material_property(color, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError("Vertex color material connection failed")
    mel.recompile_material(material)
    unreal.EditorAssetLibrary.save_loaded_asset(material, False)
    actors = {a.get_actor_label(): a for a in importer.level_actors()}
    label = "BT_%s_Frame_%06d" % (m["take"], m["fusion"]["frame"])
    component = actors[label].static_mesh_component
    # Keep measured high-frequency vertex colour on nearly planar surfaces.
    subsystem = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    components = [component]
    if m.get("object_layers"):
        layers = importer.import_frames({"frames": m["object_layers"]}, root, dest)
        result["layer_actors"] = []
        for i, entry in enumerate(m["object_layers"]):
            if i == 0:
                actor = actors[label]
                component.set_static_mesh(layers[i])
                if component.static_mesh != layers[i]:
                    raise RuntimeError("Unable to assign background")
            else:
                actor = importer.spawn_from_object(layers[i], importer._vec((0,0,0)), importer._rot())
                components.append(actor.static_mesh_component)
            name = "BT_%s_%s" % (m["take"], entry["name"])
            importer.label_actor(actor, name, m["take"])
            result["layer_actors"].append(name)
    result["nanite_import"] = result["nanite_render"] = False
    for comp in components:
        mesh = comp.static_mesh
        nanite = subsystem.get_nanite_settings(mesh)
        if nanite.get_editor_property("enabled"):
            result["nanite_import"] = True
            nanite.set_editor_property("enabled", False)
            subsystem.set_nanite_settings(mesh, nanite, True)
            unreal.EditorAssetLibrary.save_loaded_asset(mesh, False)
        result["nanite_render"] |= subsystem.get_nanite_settings(mesh).get_editor_property("enabled")
        comp.set_material(0, material)
    camera = actors[result["camera"]].get_cine_camera_component()
    pp = camera.get_editor_property("post_process_settings")
    for key, value in [("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL),
                       ("auto_exposure_apply_physical_camera_exposure", False),
                       ("auto_exposure_bias", 0.0), ("motion_blur_amount", 0.0),
                       ("bloom_intensity", 0.0), ("vignette_intensity", 0.0)]:
        pp.set_editor_property("override_" + key, True)
        pp.set_editor_property(key, value)
    camera.set_editor_property("post_process_settings", pp)
    if m.get("virtual_rig"):
        labels = ["BT_%s_Rig_%02d_Camera" % (m["take"], i) for i in range(len(m["plan"]))]
        for name in labels:
            actors[name].get_cine_camera_component().set_editor_property("post_process_settings", pp)
        result["rig_cameras"] = labels
    if not editor.save_current_level():
        raise RuntimeError("level not saved")
    result.update(level=level, mesh=component.static_mesh.get_path_name(),
                  material=material.get_path_name())
    with open(os.path.join(root, "import.json"), "w") as f:
        json.dump(result, f, indent=2)
    mrq.render(path, out_dir=os.path.join(root, "png"), resolution="1280x720",
               level_path=level, warmup_frames=12, file_name_format="Fusion.{frame_number}",
               quit_on_finish=quit_after, report_path=os.path.join(root, "render.json"))



def serve(folder):
    import time
    from pathlib import Path
    import render_bullet_time as mrq
    pool = Path(folder)
    ready = pool/"ready"
    active = None
    last = time.monotonic()

    def tick(delta):
        nonlocal active, last
        now = time.monotonic()
        if active == "starting":
            return
        if active is not None:
            if mrq._ACTIVE_EXECUTOR is not None:
                return
            job, error = active
            temp = job.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(error=error,pid=os.getpid())),encoding="utf8")
            ready.touch()
            temp.replace(job.with_suffix(".done"))
            job.unlink()
            last = now
            active = None
        if now-last>120 or (pool/"stop").exists():
            ready.unlink(missing_ok=True)
            (pool/"stopped").touch()
            unreal.unregister_slate_post_tick_callback(handle)
            unreal.SystemLibrary.quit_editor()
            return
        if now-last < 1:
            return
        if not ready.exists() or time.time()-ready.stat().st_mtime>1:
            ready.touch()
        for job in pool.glob("*.job"):
            ready.unlink(missing_ok=True)
            active = "starting"
            try:
                run(job.read_text(encoding="utf8"),False)
                active = job,None
            except Exception:
                active = job,traceback.format_exc()
                unreal.log_error(active[1])
            break
    handle = unreal.register_slate_post_tick_callback(tick)
    return tick


try:
    if os.environ.get("BT_POOL_DIR"):
        _tick = serve(os.environ["BT_POOL_DIR"])
    else:
        run()
except Exception:
    unreal.log_error(traceback.format_exc())
    unreal.SystemLibrary.quit_editor()
