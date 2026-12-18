"""Build a bullet-time Level Sequence from a zed-bullet-time Unreal export.

Runs INSIDE the Unreal Editor (target UE 5.3+, written to also work on 5.1-5.6) with
the "Python Editor Script Plugin" enabled (Edit > Plugins). Produce the input with

    python -m bt export-unreal --take captures/demo

then, in the editor's Output Log ("Cmd" box):

    py "C:/path/unreal/import_bullet_time.py" "C:/path/captures/demo/unreal/manifest.json"

or set MANIFEST below and use Tools > Execute Python Script...

Steps: (1) import every frame GLB as a StaticMesh, (2) spawn one StaticMeshActor per
frame at the origin (vertices are already world-space), (3) create LS_BulletTime_<take>,
(4) visibility track per frame actor (visible exactly while the plan shows it),
(5) CineCameraActor keyed on every plan frame + camera cut track, (6) optional
skeleton joints as small spheres, (7) save and open in Sequencer.

All coordinates arrive pre-converted to Unreal space (cm, FRotator degrees) in the
manifest -- this script does no coordinate math. Re-running replaces the take's
actors and the sequence's contents (the LevelSequence asset itself is reused).

API notes ("verified:" comments) were checked against Epic's Python API reference
(dev.epicgames.com/documentation/en-us/unreal-engine/python-api, versions 5.1-5.7) and
the engine's C++ sources (SequencerScripting, MovieSceneTracks, AssetTools,
PythonScriptPlugin).
"""
import json
import os
import sys
from fractions import Fraction

import unreal

MANIFEST = r""  # optional: absolute path of <take>/unreal/manifest.json

SPHERE_MESH = "/Engine/BasicShapes/Sphere.Sphere"  # 100 cm diameter
JOINT_SCALE = 0.06
HIDDEN_SCALE = 0.0001  # "invisible" joint (keypoint missing in that frame)
# verified: MovieScene3DTransformSection.cpp channel names/order ("Rotation.X" = Roll,
# "Rotation.Y" = Pitch, "Rotation.Z" = Yaw); the scripting channel_name is that name.
TRANSFORM_CHANNELS = ["Location.X", "Location.Y", "Location.Z",
                      "Rotation.X", "Rotation.Y", "Rotation.Z",  # = roll, pitch, yaw
                      "Scale.X", "Scale.Y", "Scale.Z"]


# --------------------------------------------------------------- helpers
def _log(msg):
    unreal.log("[BulletTime] %s" % msg)


def _warn(msg):
    unreal.log_warning("[BulletTime] %s" % msg)


def _first(*fns):
    """Result of the first callable that works (the Python API differs across UE versions).

    If every variant fails, the error lists all of them -- the first one is usually the
    real problem on a current engine, the later ones are just "no such legacy name".
    """
    errors = []
    for fn in fns:
        try:
            return fn()
        except Exception as exc:  # AttributeError/TypeError on engines lacking that variant
            errors.append("%s: %s" % (type(exc).__name__, exc))
    raise RuntimeError("no Unreal API variant worked: " + " | ".join(errors))


def _vec(xyz):
    return unreal.Vector(float(xyz[0]), float(xyz[1]), float(xyz[2]))


def _rot(r=None):
    r = r or {}
    # verified: unreal.Rotator(roll=0.0, pitch=0.0, yaw=0.0) (Python API 5.1/5.6) -- the
    # positional order differs from C++ FRotator(Pitch, Yaw, Roll), so always use keywords
    return unreal.Rotator(roll=float(r.get("roll", 0.0)), pitch=float(r.get("pitch", 0.0)),
                          yaw=float(r.get("yaw", 0.0)))


def _actor_subsystem():
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


def spawn_from_object(obj, location, rotation):
    # verified: EditorActorSubsystem.spawn_actor_from_object(object_to_use, location,
    # rotation=[0,0,0], transient=False) -> Actor (Python API 5.1/5.6)
    return _first(lambda: _actor_subsystem().spawn_actor_from_object(obj, location, rotation),
                  lambda: unreal.EditorLevelLibrary.spawn_actor_from_object(obj, location, rotation))


def spawn_from_class(cls, location, rotation):
    return _first(lambda: _actor_subsystem().spawn_actor_from_class(cls, location, rotation),
                  lambda: unreal.EditorLevelLibrary.spawn_actor_from_class(cls, location, rotation))


def level_actors():
    return list(_first(lambda: _actor_subsystem().get_all_level_actors(),
                       lambda: unreal.EditorLevelLibrary.get_all_level_actors()) or [])


def destroy_actor(actor):
    return _first(lambda: _actor_subsystem().destroy_actor(actor),
                  lambda: unreal.EditorLevelLibrary.destroy_actor(actor))


def label_actor(actor, label, folder):
    actor.set_actor_label(label)
    try:
        # verified: Actor.set_folder_path(new_folder_path: Name); Name params accept str
        actor.set_folder_path(folder)
    except Exception as exc:
        _warn("set_folder_path failed: %s" % exc)


def load_asset(path):
    return _first(lambda: unreal.EditorAssetLibrary.load_asset(path), lambda: unreal.load_asset(path))


def add_root_track(seq, cls):
    # verified: add_track/get_tracks/remove_track exist from 5.2; add_master_track & co. are
    # the only names in 5.0/5.1, deprecated in 5.2-5.4 and gone in 5.5+. Both special-case
    # MovieSceneCameraCutTrack (MovieSceneSequenceExtensions.cpp).
    return _first(lambda: seq.add_track(cls), lambda: seq.add_master_track(cls))


def root_tracks(seq):
    return list(_first(lambda: seq.get_tracks(), lambda: seq.get_master_tracks()) or [])


def remove_root_track(seq, track):
    return _first(lambda: seq.remove_track(track), lambda: seq.remove_master_track(track))


def section_channels(section):
    # verified: MovieSceneSection.get_all_channels() in 5.1-5.7; get_channels() only up to
    # 5.2 (deprecated, gone in 5.3)
    return list(_first(lambda: section.get_all_channels(), lambda: section.get_channels()))


def new_section(track, start, end):
    section = track.add_section()
    # verified: MovieSceneSectionExtensions::SetRange converts display-rate frames with the
    # movie scene's current display rate, start inclusive / end exclusive -> set the
    # sequence's display rate BEFORE creating sections (build() does)
    _first(lambda: section.set_range(start, end),
           lambda: (section.set_start_frame(start), section.set_end_frame(end)))
    return section


def binding_id(seq, binding):
    # verified: 5.3+ MovieSceneSequence.get_binding_id(binding); 5.1/5.2 expose the same
    # GetBindingID as MovieSceneBindingProxy.get_binding_id(); get_portable_binding_id and
    # the deprecated make_binding_id exist in 5.0-5.2. For a binding of the root sequence
    # they all yield the same local (relative) MovieSceneObjectBindingID.
    return _first(lambda: seq.get_binding_id(binding),  # UE 5.3+
                  lambda: binding.get_binding_id(),  # UE 5.1 / 5.2
                  lambda: seq.get_portable_binding_id(seq, binding),
                  lambda: seq.make_binding_id(binding, unreal.MovieSceneObjectBindingSpace.LOCAL))


def set_cut_camera(section, bid):
    # verified: MovieSceneCameraCutSection.set_camera_binding_id(camera_binding_id) in 5.1/5.3/5.6
    return _first(lambda: section.set_camera_binding_id(bid),
                  lambda: section.set_editor_property("camera_binding_id", bid))


def add_key(channel, frame, value, interpolation=None):
    # verified: MovieSceneScripting{Double,Bool}Channel.add_key(time, new_value, sub_frame=0.0,
    # time_unit=DISPLAY_RATE[, interpolation=AUTO]) -- bool channels take no interpolation.
    # time_unit is left at its default (DISPLAY_RATE) on purpose: its enum is
    # unreal.SequenceTimeUnit up to 5.4 but unreal.MovieSceneTimeUnit from 5.4 on
    # (SequenceTimeUnit deprecated in 5.4, absent from the 5.5+ Python API).
    if interpolation is not None:
        return channel.add_key(unreal.FrameNumber(int(frame)), value, 0.0, interpolation=interpolation)
    return channel.add_key(unreal.FrameNumber(int(frame)), value, 0.0)


def transform_channels(section):
    """{'Location.X': channel, ...} of a MovieScene3DTransformSection."""
    chans = section_channels(section)
    by_name = {}
    for c in chans:
        try:
            by_name[str(c.get_editor_property("channel_name"))] = c
        except Exception:
            pass
    if all(n in by_name for n in TRANSFORM_CHANNELS):
        return by_name
    # verified fallback: the section registers its double channels in this order
    # (MovieScene3DTransformSection.cpp); get_all_channels lists bool channels first, so
    # only double channels are considered here
    doubles = [c for c in chans if "Bool" not in type(c).__name__]
    if len(doubles) < 9:
        raise RuntimeError("transform section exposes %d channels, expected 9" % len(doubles))
    return dict(zip(TRANSFORM_CHANNELS, doubles[:9]))


def key_transform(chans, frame, location, rotation=None, scale=None, interpolation=None):
    for axis, v in zip("XYZ", location):
        add_key(chans["Location." + axis], frame, float(v), interpolation)
    if rotation is not None:
        add_key(chans["Rotation.X"], frame, float(rotation["roll"]), interpolation)
        add_key(chans["Rotation.Y"], frame, float(rotation["pitch"]), interpolation)
        add_key(chans["Rotation.Z"], frame, float(rotation["yaw"]), interpolation)
    if scale is not None:
        for axis in "XYZ":
            add_key(chans["Scale." + axis], frame, float(scale), interpolation)


def frame_rate_fraction(fps):
    """(numerator, denominator) for a display rate: 30 -> 30/1, 29.97 -> 30000/1001, 12.5 -> 25/2."""
    fps = float(fps)
    if not fps > 0:
        raise ValueError("manifest fps must be > 0 (got %r)" % fps)
    if abs(fps - round(fps)) < 1e-6:
        return int(round(fps)), 1
    ntsc = round(fps * 1.001)
    if ntsc and abs(fps - ntsc * 1000.0 / 1001.0) < 0.005:  # 23.976, 29.97, 59.94, ...
        return int(ntsc * 1000), 1001
    f = Fraction(fps).limit_denominator(1000)
    return f.numerator, f.denominator


def frame_rate(fps):
    # verified: unreal.FrameRate(numerator: int = 0, denominator: int = 1)
    num, den = frame_rate_fraction(fps)
    return unreal.FrameRate(numerator=num, denominator=den)


# ----------------------------------------------------------------- steps
def import_frames(manifest, base_dir, content_path):
    """(1) Import every GLB -> {capture_frame: StaticMesh}."""
    jobs = []
    for fr in manifest["frames"]:
        path = os.path.normpath(os.path.join(base_dir, fr["file"]))
        if not os.path.isfile(path):
            _warn("missing frame file %s" % path)
            continue
        stem = os.path.splitext(os.path.basename(path))[0]
        dest = "%s/Frames/%s" % (content_path, stem)
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", path.replace("\\", "/"))
        task.set_editor_property("destination_path", dest)
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", True)
        jobs.append((int(fr["capture_frame"]), dest, task))
    _log("importing %d GLB frames into %s/Frames (mesh builds can take a while) ..." % (len(jobs), content_path))
    # verified (AssetTools.cpp, 5.3): import_asset_tasks runs each task through Interchange
    # with bIsAutomated = task.automated (no dialog) and, since task.async_ defaults to False,
    # WaitUntilDone() before filling task.imported_object_paths with every imported object
    # (mesh, materials, textures). The legacy GLTFImporter factory is synchronous too.
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([j[2] for j in jobs])

    meshes = {}
    for cf, dest, task in jobs:
        try:
            paths = list(task.get_editor_property("imported_object_paths") or [])
        except Exception:
            paths = []
        mesh = _find_static_mesh(paths)
        if mesh is None:  # Interchange may not fill imported_object_paths: scan the folder
            mesh = _find_static_mesh(unreal.EditorAssetLibrary.list_assets(dest, True, False))
        if mesh is None:
            _warn("no StaticMesh imported for capture frame %d (%s)" % (cf, dest))
        else:
            meshes[cf] = mesh
    return meshes


def _find_static_mesh(paths):
    for p in paths or []:
        obj = load_asset(str(p))
        if isinstance(obj, unreal.StaticMesh):
            return obj
    return None


def remove_old_actors(prefix):
    """(2a) Delete actors spawned by a previous run for this take."""
    n = 0
    for actor in level_actors():
        try:
            label = actor.get_actor_label()
            if label.startswith(prefix) and label[len(prefix):].startswith(("Frame_", "Camera", "Joint_")):
                destroy_actor(actor)
                n += 1
        except Exception as exc:
            _warn("could not remove %s: %s" % (actor, exc))
    return n


def spawn_frame_actors(meshes, prefix, folder, freeze_frame):
    """(2b) One StaticMeshActor per capture frame, at the origin."""
    actors = {}
    for cf in sorted(meshes):
        actor = spawn_from_object(meshes[cf], _vec((0, 0, 0)), _rot())
        label_actor(actor, "%sFrame_%06d" % (prefix, cf), folder)
        if cf != freeze_frame:
            # without the sequence only the freeze frame shows, in game and in the editor
            # viewport (Sequencer drives both flags while open and restores them on close)
            for hide in (lambda: actor.set_actor_hidden_in_game(True),
                         lambda: actor.set_is_temporarily_hidden_in_editor(True)):
                try:
                    hide()
                except Exception:
                    pass
        actors[cf] = actor
    return actors


def create_sequence(name, path):
    """(3) Create the Level Sequence asset, or empty and reuse an existing one.

    Reusing (instead of delete + create) keeps references to it valid (e.g. a
    LevelSequenceActor placed by the user) and avoids "asset already exists" prompts.
    """
    full = "%s/%s" % (path, name)
    try:
        unreal.LevelSequenceEditorBlueprintLibrary.close_level_sequence()
    except Exception:
        pass
    if unreal.EditorAssetLibrary.does_asset_exist(full):
        seq = load_asset(full)
        if not isinstance(seq, unreal.LevelSequence):
            raise RuntimeError("%s exists but is not a LevelSequence (%s); rename or delete it"
                               % (full, type(seq).__name__))
        for b in list(seq.get_bindings()):
            b.remove()
        for t in root_tracks(seq):  # includes the camera cut track
            remove_root_track(seq, t)
        _log("reusing %s (cleared %s)" % (full, "bindings and tracks"))
        return seq
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    seq = tools.create_asset(name, path, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    if seq is None:
        raise RuntimeError("could not create %s (see the Output Log for the reason)" % full)
    return seq


def add_visibility(seq, actor, capture_frame, shown, n):
    """(4) Visible exactly on output frames whose plan entry shows ``capture_frame``."""
    binding = seq.add_possessable(actor)
    track = binding.add_track(unreal.MovieSceneVisibilityTrack)
    # verified: on actors the keyable property is AActor::bHidden ("Actor Hidden In Game",
    # meta SequencerTrackClass=MovieSceneVisibilityTrack; Take Recorder uses "bHidden" for
    # actors and "bHiddenInGame" for scene components)
    track.set_property_name_and_path("bHidden", "bHidden")
    channel = section_channels(new_section(track, 0, n))[0]
    # verified: the bool channel means "visible" (True = shown). The engine inverts it:
    # MovieSceneVisibilityTemplate.cpp (5.3) / MovieSceneVisibilitySystem.cpp (5.8) call
    # Actor->SetActorHiddenInGame(!bVisible) and, in the editor, SetIsTemporarilyHiddenInEditor.
    prev = None
    for t, cf in enumerate(shown):
        vis = cf == capture_frame
        if vis != prev:
            add_key(channel, t, vis)
            prev = vis
    try:
        channel.set_default(False)
    except Exception:
        pass
    return binding


def setup_camera(seq, manifest, prefix, folder, n):
    """(5) CineCameraActor keyed on every plan frame + camera cut track."""
    plan, lens = manifest["plan"], manifest["camera"]
    first = plan[0]["camera"]
    cam = spawn_from_class(unreal.CineCameraActor, _vec(first["location"]), _rot(first["rotation"]))
    label_actor(cam, prefix + "Camera", folder)
    comp = cam.get_cine_camera_component()
    focal = float(lens["focal_length_mm"])
    # verified: CineCameraComponent editor properties filmback (CameraFilmbackSettings:
    # sensor_width/sensor_height, aspect recomputed on PostEditChange), lens_settings
    # (min/max_focal_length), current_focal_length, focus_settings.focus_method
    # (CameraFocusMethod.DISABLE) -- Python API 5.1/5.6; "filmback_settings" (an older
    # UE4 name) is only a fallback.
    try:
        fb = _first(lambda: comp.get_editor_property("filmback"),
                    lambda: comp.get_editor_property("filmback_settings"))
        fb.sensor_width = float(lens["sensor_width_mm"])
        fb.sensor_height = float(lens["sensor_height_mm"])
        _first(lambda: comp.set_editor_property("filmback", fb),
               lambda: comp.set_editor_property("filmback_settings", fb))
        ls = comp.get_editor_property("lens_settings")
        if focal < ls.min_focal_length or focal > ls.max_focal_length:
            ls.min_focal_length = min(ls.min_focal_length, focal)
            ls.max_focal_length = max(ls.max_focal_length, focal)
            comp.set_editor_property("lens_settings", ls)
        comp.set_editor_property("current_focal_length", focal)
    except Exception as exc:
        _warn("could not set camera lens (%s); set focal %.2f mm, sensor %.2f x %.2f mm by hand"
              % (exc, focal, lens["sensor_width_mm"], lens["sensor_height_mm"]))
    try:  # no depth of field: the whole depth mesh stays sharp
        fs = comp.get_editor_property("focus_settings")
        fs.focus_method = unreal.CameraFocusMethod.DISABLE
        comp.set_editor_property("focus_settings", fs)
    except Exception:
        pass

    binding = seq.add_possessable(cam)
    track = binding.add_track(unreal.MovieScene3DTransformTrack)
    chans = transform_channels(new_section(track, 0, n))
    linear = unreal.MovieSceneKeyInterpolation.LINEAR
    for t, p in enumerate(plan):
        key_transform(chans, t, p["camera"]["location"], p["camera"]["rotation"], interpolation=linear)
    cut = new_section(add_root_track(seq, unreal.MovieSceneCameraCutTrack), 0, n)
    set_cut_camera(cut, binding_id(seq, binding))
    return cam, binding


def add_skeleton(seq, manifest, prefix, folder, n):
    """(6) Optional skeleton: one small sphere per joint, keyed when the capture frame changes."""
    bodies = manifest.get("bodies")
    if not bodies or not bodies.get("frames"):
        return []
    sphere = load_asset(SPHERE_MESH)
    if sphere is None:
        _warn("could not load %s; skipping skeleton" % SPHERE_MESH)
        return []
    frames = bodies["frames"]
    count = max(len(v) for v in frames.values())
    names = bodies.get("names") or ["joint%d" % j for j in range(count)]
    constant = unreal.MovieSceneKeyInterpolation.CONSTANT
    track_pts = [(frames.get(str(p["capture_frame"])) or [None] * count) for p in manifest["plan"]]
    actors = []
    for j in range(count):
        valid = [kp[j] for kp in track_pts if j < len(kp) and kp[j] is not None]
        if not valid:
            continue
        actor = spawn_from_object(sphere, _vec(valid[0]), _rot())
        actor.set_actor_scale3d(_vec((JOINT_SCALE,) * 3))
        name = names[j] if j < len(names) else "joint%d" % j
        label_actor(actor, "%sJoint_%02d_%s" % (prefix, j, name), folder + "/Skeleton")
        binding = seq.add_possessable(actor)
        chans = transform_channels(new_section(binding.add_track(unreal.MovieScene3DTransformTrack), 0, n))
        last, prev_cf = valid[0], None
        for t, p in enumerate(manifest["plan"]):
            if p["capture_frame"] == prev_cf:
                continue
            prev_cf = p["capture_frame"]
            kp = track_pts[t][j] if j < len(track_pts[t]) else None
            key_transform(chans, t, kp if kp is not None else last, None,
                          JOINT_SCALE if kp is not None else HIDDEN_SCALE, constant)
            last = kp if kp is not None else last
        actors.append(actor)
    return actors


def save_level_if_named():
    try:
        world = _first(lambda: unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world(),
                       lambda: unreal.EditorLevelLibrary.get_editor_world())
        if world is None or world.get_path_name().startswith("/Temp/"):
            _warn("the level is untitled: save it (File > Save Current Level) to keep the spawned actors")
            return False
        return bool(_first(lambda: unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level(),
                           lambda: unreal.EditorLevelLibrary.save_current_level()))
    except Exception as exc:
        _warn("could not save the level: %s" % exc)
        return False


# ------------------------------------------------------------------ main
def build(manifest_path):
    manifest_path = os.path.abspath(manifest_path)
    if os.path.isdir(manifest_path):
        manifest_path = os.path.join(manifest_path, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise ValueError("manifest not found: %s (run `python -m bt export-unreal --take <take>` "
                         "first; it writes <take>/unreal/manifest.json)" % manifest_path)
    with open(manifest_path, "r", encoding="utf-8") as f:
        m = json.load(f)
    if not str(m.get("format", "")).startswith("zed-bullet-time-unreal/"):
        raise ValueError("%s is not a zed-bullet-time Unreal manifest" % manifest_path)
    if not m.get("plan"):
        raise ValueError("%s has an empty plan" % manifest_path)
    take = m["take"]
    content = m.get("content_path") or "/Game/BulletTime/%s" % take
    prefix = m.get("actor_prefix") or "BT_%s_" % take
    seq_name = m.get("sequence_name") or "LS_BulletTime_%s" % take
    folder = "BulletTime/%s" % take
    plan = m["plan"]
    n = len(plan)
    shown = [int(p["capture_frame"]) for p in plan]
    freeze = (m.get("plan_meta") or {}).get("freeze_frame")

    meshes = import_frames(m, os.path.dirname(manifest_path), content)
    removed = remove_old_actors(prefix)
    frame_actors = spawn_frame_actors(meshes, prefix, folder, freeze)
    missing = sorted(set(shown) - set(frame_actors))
    if missing:
        _warn("plan shows capture frames without a mesh: %s" % missing[:20])

    seq = create_sequence(seq_name, content)
    seq.set_display_rate(frame_rate(m["fps"]))
    # verified (MovieSceneSequenceExtensions.cpp): SetPlaybackStart/End take display-rate
    # frames and only move the range's bound values; a new sequence's range is
    # [inclusive, exclusive), so output frames 0..n-1 play/render.
    seq.set_playback_start(0)
    seq.set_playback_end(n)
    try:  # show the whole shot in the Sequencer timeline (seconds)
        seq.set_work_range_start(0.0)
        seq.set_work_range_end(n / float(m["fps"]))
        seq.set_view_range_start(0.0)
        seq.set_view_range_end(n / float(m["fps"]))
    except Exception:
        pass
    for cf in sorted(frame_actors):
        add_visibility(seq, frame_actors[cf], cf, shown, n)
    cam, _ = setup_camera(seq, m, prefix, folder, n)
    joints = add_skeleton(seq, m, prefix, folder, n)

    unreal.EditorAssetLibrary.save_loaded_asset(seq, False)
    save_level_if_named()
    try:
        unreal.LevelSequenceEditorBlueprintLibrary.open_level_sequence(seq)
    except Exception as exc:
        _warn("open the sequence manually (%s): %s" % (exc, seq.get_path_name()))
    summary = {"sequence": "%s/%s" % (content, seq_name), "frames": len(frame_actors), "plan_frames": n,
               "fps": m["fps"], "joints": len(joints), "removed_actors": removed, "camera": cam.get_actor_label()}
    res = m["camera"].get("resolution") or [1920, 1080]
    _log("done: %s | %d frame meshes, %d output frames @ %s fps, %d skeleton joints, camera %s "
         "(removed %d old actors). Render with Movie Render Queue at %dx%d (or same aspect)."
         % (summary["sequence"], summary["frames"], n, m["fps"], summary["joints"], summary["camera"], removed,
            res[0], res[1]))
    return summary


def _manifest_arg():
    args = [a for a in sys.argv[1:] if a.strip()]
    path = args[0] if args else MANIFEST
    if not path:
        raise SystemExit('usage: py "import_bullet_time.py" "C:/path/take/unreal/manifest.json" '
                         "(or set MANIFEST at the top of the script)")
    return path


def main():
    try:
        return build(_manifest_arg())
    except ValueError as exc:  # user errors: clear message instead of a traceback
        unreal.log_error("[BulletTime] %s" % exc)
        return None


# verified (PythonScriptPlugin.cpp RunFile/FPythonScopedArgv): `py "file.py" args` executes
# the file in a copy of __main__'s globals (__name__ == "__main__") with
# sys.argv = ["file.py", args...]; "Execute Python Script..." passes no arguments.
if __name__ == "__main__":
    main()
