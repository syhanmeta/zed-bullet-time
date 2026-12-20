"""Run only in a fresh UE editor via bt render-fusion."""
import json
import os
import sys
import traceback

import unreal

root = os.environ["BT_FUSION_DIR"]
sys.path.insert(0, root)


_lease = None


def runtime_slot(m, editor, importer):
    """Dedicated map. Only the pooled UE 5.8 worker owns this namespace."""
    global _lease
    import msvcrt
    from pathlib import Path
    if not unreal.SystemLibrary.get_engine_version().startswith("5.8."):
        raise RuntimeError("Orbit runtime requires UE 5.8")
    content = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir()))
    folder = content/"OrbitRuntime58"
    marker = folder/".orbit-owner"
    if _lease is None:
        if not folder.exists():
            folder.mkdir()
            marker.write_bytes(b"orbit-stage-v1")
        if not marker.is_file() or marker.read_bytes()!=b"orbit-stage-v1":
            raise RuntimeError("Orbit runtime directory is not owned by this worker")
        lease = marker.open("r+b")
        msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
        _lease = lease
    base = "/Game/OrbitRuntime58"
    level = base+"/Orbit_Persistent"
    seq = unreal.LevelSequenceEditorBlueprintLibrary
    seq.close_level_sequence()
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    if not world or world.get_path_name().split(".")[0]!=level:
        if unreal.EditorAssetLibrary.does_asset_exist(level):
            if not editor.load_level(level):
                raise RuntimeError("Cannot load runtime map")
        elif not editor.new_level(level):
            raise RuntimeError("Cannot create runtime map")
    for actor in importer.level_actors():
        if actor.get_actor_label().startswith(("BT_OrbitSlotA_", "BT_OrbitSlotB_")):
            importer.destroy_actor(actor)
    if any(a.get_actor_label().startswith(("BT_OrbitSlotA_", "BT_OrbitSlotB_")) for a in importer.level_actors()):
        raise RuntimeError("Previous slot actors still active")
    state = folder/".last-slot"
    slot = "B" if state.exists() and state.read_text()=="A" else "A"
    state.write_text(slot)
    tag = "OrbitSlot"+slot
    m.update(take=tag,content_path=base+"/"+tag,sequence_name="LS_"+tag,
             runtime_slot=slot,actor_prefix="BT_"+tag+"_")
    return level


def run(root=root, quit_after=True):
    import import_bullet_time as importer
    import render_bullet_time as mrq
    path = os.path.join(root, "manifest.json")
    with open(path, encoding="utf8") as f:
        m = json.load(f)
    editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    pooled = not quit_after and not m.get("object_layers")
    if pooled:
        level = runtime_slot(m,editor,importer)
        path = os.path.join(root,"runtime.json")
        with open(path,"w",encoding="utf8") as stream:
            json.dump(m,stream)
    else:
        level = m["content_path"] + "/Map_" + m["take"]
        if not editor.new_level(level):
            raise RuntimeError("Cannot create " + level)
    dest = m["content_path"]
    result = importer.build(path)
    if result["frames"] != 1:
        raise RuntimeError("Expected a single imported mesh")
    saved = dest+"/M_Fused"
    material = unreal.load_asset(saved) if pooled and unreal.EditorAssetLibrary.does_asset_exist(saved) else None
    if not material:
        material = create_material(dest)
    result.update(runtime_slot=m.get("runtime_slot"),worker_pid=os.getpid())
    actors = {a.get_actor_label(): a for a in importer.level_actors()}
    finish(root,path,editor,level,importer,mrq,m,result,material,actors,quit_after)


def create_material(dest):
    material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_Fused", dest, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mel = unreal.MaterialEditingLibrary
    color = mel.create_material_expression(material, unreal.MaterialExpressionVertexColor, -300, 0)
    if not mel.connect_material_property(color, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError("Vertex color material connection failed")
    mel.recompile_material(material)
    unreal.EditorAssetLibrary.save_loaded_asset(material, False)
    return material


def finish(root,path,editor,level,importer,mrq,m,result,material,actors,quit_after):
    dest = m["content_path"]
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
    library = os.environ.get("BT_ORBIT_LIBRARY")
    watcher = None
    if library:
        try:
            import runpy
            watcher = runpy.run_path(os.path.join(root,"highlight_library.py"))["Watch"](library)
        except Exception as exc:
            unreal.log_warning("Orbit archive not connected: "+repr(exc))
    heartbeat = pool.parent/"live"

    def live():
        try:
            return 0<=time.time()-heartbeat.stat().st_mtime<35
        except OSError:
            return False

    # Saving a media asset can pump Slate recursively while a job is pending.
    busy = False
    def tick(delta):
        nonlocal busy
        if busy:
            return
        busy = True
        try:
            poll(delta)
        finally:
            busy = False

    def poll(delta):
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
        if (now-last>120 and not live()) or (pool/"stop").exists():
            if watcher:
                watcher.close()
            ready.unlink(missing_ok=True)
            (pool/"stopped").touch()
            unreal.unregister_slate_post_tick_callback(handle)
            unreal.SystemLibrary.quit_editor()
            return
        if now-last < 1:
            return
        if not ready.exists() or time.time()-ready.stat().st_mtime>1:
            ready.touch()
        if watcher:
            watcher.tick(delta)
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
