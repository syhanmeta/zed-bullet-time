"""Tiny stand-in for Unreal's ``unreal`` Python module (tests only).

Models just the API surface used by unreal/import_bullet_time.py and records the
result (assets, actors, bindings, tracks, sections, channel keys) so tests can
evaluate the Level Sequence the script builds. Unknown attributes raise
AttributeError, so typos in the script fail loudly. Load a fresh copy per test
(module-level state).

By default the module mirrors the UE 5.5+ Python API (checked against Epic's Python API
reference): MovieSceneTimeUnit (no SequenceTimeUnit), add_track/get_tracks/remove_track
(no *_master_track), MovieSceneSequence.get_binding_id(binding), get_all_channels only.
``make_legacy(module)`` switches to the UE 5.1-era names (add_master_track,
MovieSceneBindingProxy.get_binding_id(), make_binding_id, get_channels, SequenceTimeUnit)
and drops EditorActorSubsystem to exercise the EditorLevelLibrary fallbacks.
"""
import os


class _State:
    def __init__(self):
        self.assets = {}  # package path "/Game/X/Name" -> object
        self.actors = []
        self.logs = []
        self.opened = None
        self.saved = []
        self.quit_called = False


STATE = _State()
_GUID = [0]


def _next_guid():
    _GUID[0] += 1
    return "guid%d" % _GUID[0]


def _pkg(path):
    """'/Game/A/B.B' -> '/Game/A/B'."""
    head, _, tail = str(path).rpartition("/")
    return head + "/" + tail.split(".")[0]


def log(msg):
    STATE.logs.append(("log", str(msg)))


def log_warning(msg):
    STATE.logs.append(("warning", str(msg)))


def log_error(msg):
    STATE.logs.append(("error", str(msg)))


class _Obj(object):
    _defaults = {}

    def __init__(self, **kw):
        self._props = dict(self._defaults)
        self._props.update(kw)

    def set_editor_property(self, name, value):
        if name not in self._props:
            raise AttributeError("%s has no editor property %r" % (type(self).__name__, name))
        self._props[name] = value

    def get_editor_property(self, name):
        if name not in self._props:
            raise AttributeError("%s has no editor property %r" % (type(self).__name__, name))
        return self._props[name]

    def get_path_name(self):
        return self._props.get("_path", "/Temp/" + type(self).__name__)


class _Struct(object):
    def __init__(self, **kw):
        self.__dict__.update(kw)


# ----------------------------------------------------------- value types
class Vector(object):
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = float(x), float(y), float(z)


class Rotator(object):
    def __init__(self, roll=0.0, pitch=0.0, yaw=0.0):  # UE Python order: roll, pitch, yaw
        self.roll, self.pitch, self.yaw = float(roll), float(pitch), float(yaw)


class Quat(object):
    def __init__(self, x=0.0, y=0.0, z=0.0, w=1.0):
        self.x, self.y, self.z, self.w = float(x), float(y), float(z), float(w)


class Transform(object):
    def __init__(self, translation=None, rotation=None, scale=None):
        self.translation = translation if translation is not None else Vector(0.0, 0.0, 0.0)
        self.rotation = rotation if rotation is not None else Quat(0.0, 0.0, 0.0, 1.0)
        self.scale3d = scale if scale is not None else Vector(1.0, 1.0, 1.0)


class IntPoint(object):
    def __init__(self, x=0, y=0):
        self.x, self.y = int(x), int(y)


class SoftObjectPath(object):
    def __init__(self, path=""):
        self.path = str(path)

    def __str__(self):
        return self.path


class DirectoryPath(_Obj):
    _defaults = {"path": ""}

    def __init__(self, path=""):
        _Obj.__init__(self, path=str(path))

    @property
    def path(self):
        return self._props["path"]

    @path.setter
    def path(self, value):
        self._props["path"] = str(value)


class FrameNumber(object):
    def __init__(self, value=0):
        if not isinstance(value, int):
            raise TypeError("FrameNumber needs an int")
        self.value = value


class FrameRate(object):
    def __init__(self, numerator=30, denominator=1):
        if not (isinstance(numerator, int) and isinstance(denominator, int)):
            raise TypeError("FrameRate needs ints")
        self.numerator, self.denominator = numerator, denominator


class MovieSceneTimeUnit(object):  # UE 5.4+ (SequenceTimeUnit before; see make_legacy)
    DISPLAY_RATE = "DISPLAY_RATE"
    TICK_RESOLUTION = "TICK_RESOLUTION"


class MovieSceneKeyInterpolation(object):
    AUTO, USER, BREAK, LINEAR, CONSTANT = "AUTO", "USER", "BREAK", "LINEAR", "CONSTANT"


class CameraFocusMethod(object):
    DO_NOT_OVERRIDE, MANUAL, TRACKING, DISABLE = range(4)


class MovieSceneObjectBindingSpace(object):
    LOCAL, ROOT = "LOCAL", "ROOT"


class MovieSceneObjectBindingID(_Obj):
    _defaults = {"guid": None}


# ---------------------------------------------------------------- assets
class StaticMesh(_Obj):
    pass


class Material(_Obj):
    pass


class Texture2D(_Obj):
    pass


class Skeleton(_Obj):
    pass


class SkeletalMesh(_Obj):
    _defaults = {"skeleton": None}

    def __init__(self, rest_pose=None, **kw):
        _Obj.__init__(self, **kw)
        self._rest_pose = rest_pose


class SkeletonModifier(object):
    def __init__(self):
        self._mesh = None
        self._rest = None

    def set_skeletal_mesh(self, skeletal_mesh):
        if not isinstance(skeletal_mesh, SkeletalMesh) or not skeletal_mesh._rest_pose:
            return False
        self._mesh = skeletal_mesh
        self._rest = skeletal_mesh._rest_pose
        return True

    def get_all_bone_names(self):
        return list(self._rest["order"])

    def get_parent_name(self, bone_name):
        p = (self._rest.get("parents") or {}).get(str(bone_name))
        return "None" if p is None else p

    def get_bone_transform(self, bone_name, global_=False):
        b = str(bone_name)
        table = self._rest["global"] if global_ else self._rest["local"]
        entry = table[b]
        return Transform(
            Vector(*entry["t"]),
            Quat(*entry["q"]),
            Vector(1.0, 1.0, 1.0),
        )


class AnimDataController(object):
    def __init__(self, anim):
        self._anim = anim
        self._bracket_depth = 0

    def open_bracket(self, title, should_transact=True):
        self._bracket_depth += 1
        self._anim._bracket_history.append(("open", str(title)))

    def close_bracket(self, should_transact=True):
        assert self._bracket_depth > 0, "close_bracket without open_bracket"
        self._bracket_depth -= 1
        self._anim._bracket_history.append(("close",))

    def remove_all_bone_tracks(self, should_transact=True):
        self._anim._tracks.clear()

    def set_frame_rate(self, frame_rate, should_transact=True):
        assert isinstance(frame_rate, FrameRate)
        self._anim._frame_rate = frame_rate

    def set_number_of_frames(self, new_length_in_frames, should_transact=True):
        assert isinstance(new_length_in_frames, FrameNumber) and new_length_in_frames.value > 0
        self._anim._num_frames = new_length_in_frames.value

    def add_bone_curve(self, bone_name, should_transact=True):
        self._anim._tracks[str(bone_name)] = {"pos": [], "rot": [], "scl": []}
        return True

    def set_bone_track_keys(self, bone_name, positional_keys, rotational_keys, scaling_keys, should_transact=True):
        b = str(bone_name)
        assert b in self._anim._tracks, "bone track %r not added" % b
        assert len(positional_keys) == len(rotational_keys) == len(scaling_keys) > 0
        assert all(isinstance(v, Vector) for v in positional_keys)
        assert all(isinstance(q, Quat) for q in rotational_keys)
        assert all(isinstance(s, Vector) for s in scaling_keys)
        self._anim._tracks[b] = {
            "pos": list(positional_keys),
            "rot": list(rotational_keys),
            "scl": list(scaling_keys),
        }
        return True


class AnimSequence(_Obj):
    _defaults = {"skeleton": None}

    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self.controller = AnimDataController(self)
        self._tracks = {}
        self._frame_rate = None
        self._num_frames = 0
        self._bracket_history = []

    def get_skeleton(self):
        return self._props.get("skeleton")


class AnimSequenceFactory(_Obj):
    _defaults = {"target_skeleton": None, "preview_skeletal_mesh": None}


class LevelSequenceFactoryNew(_Obj):
    pass


class AssetImportTask(_Obj):
    _defaults = {"filename": "", "destination_path": "", "destination_name": "", "automated": False,
                 "replace_existing": False, "save": False, "options": None, "imported_object_paths": []}


class _AssetTools(object):
    def import_asset_tasks(self, tasks):
        for t in tasks:
            fn = t.get_editor_property("filename")
            if not os.path.isfile(fn):
                raise IOError("missing " + fn)
            stem = os.path.splitext(os.path.basename(fn))[0]
            dest = t.get_editor_property("destination_path")
            paths = []
            for cls, name in ((Material, "M_" + stem), (StaticMesh, stem), (Texture2D, "T_" + stem)):
                obj = cls(_path="%s/%s.%s" % (dest, name, name), _source=fn)
                STATE.assets["%s/%s" % (dest, name)] = obj
                paths.append("%s/%s.%s" % (dest, name, name))
            t.set_editor_property("imported_object_paths", paths)

    def create_asset(self, asset_name, package_path, asset_class, factory):
        path = "%s/%s" % (package_path, asset_name)
        if path in STATE.assets:
            raise RuntimeError("asset already exists: " + path)
        kw = {"_path": "%s.%s" % (path, asset_name)}
        if asset_class is AnimSequence and factory is not None:
            kw["skeleton"] = factory.get_editor_property("target_skeleton")
        obj = asset_class(**kw)
        STATE.assets[path] = obj
        return obj


class AssetToolsHelpers(object):
    @staticmethod
    def get_asset_tools():
        return _AssetTools()


class EditorAssetLibrary(object):
    @staticmethod
    def does_asset_exist(asset_path):
        return _pkg(asset_path) in STATE.assets

    @staticmethod
    def delete_asset(asset_path_to_delete):
        return STATE.assets.pop(_pkg(asset_path_to_delete), None) is not None

    @staticmethod
    def load_asset(asset_path):
        if str(asset_path).startswith("/Engine/BasicShapes/"):
            return STATE.assets.setdefault(_pkg(asset_path), StaticMesh(_path=asset_path))
        return STATE.assets.get(_pkg(asset_path))

    @staticmethod
    def list_assets(directory_path, recursive=True, include_folder=False):
        d = directory_path.rstrip("/") + "/"
        return [o.get_path_name() for p, o in STATE.assets.items()
                if p.startswith(d) and (recursive or "/" not in p[len(d):])]

    @staticmethod
    def save_loaded_asset(asset_to_save, only_if_is_dirty=True):
        STATE.saved.append(asset_to_save)
        return True


def load_asset(name):
    return EditorAssetLibrary.load_asset(name)


# ---------------------------------------------------------------- actors
class Actor(_Obj):
    def __init__(self, location=None, rotation=None, **kw):
        _Obj.__init__(self, **kw)
        self.label, self.folder = type(self).__name__, ""
        self.location, self.rotation = location, rotation
        self.scale = Vector(1, 1, 1)
        self.hidden_in_game = False
        self.hidden_in_editor = False

    def set_is_temporarily_hidden_in_editor(self, is_hidden):
        self.hidden_in_editor = bool(is_hidden)

    def set_actor_label(self, new_actor_label, mark_dirty=True):
        self.label = str(new_actor_label)

    def get_actor_label(self):
        return self.label

    def set_folder_path(self, new_folder_path):
        self.folder = str(new_folder_path)

    def set_actor_scale3d(self, new_scale3d):
        self.scale = new_scale3d

    def set_actor_hidden_in_game(self, new_hidden):
        self.hidden_in_game = bool(new_hidden)


class StaticMeshActor(Actor):
    pass


class SkeletalMeshComponent(_Obj):
    _defaults = {"skeletal_mesh_asset": None}

    def __init__(self):
        _Obj.__init__(self)
        self.bounds_scale = 1.0

    def set_skeletal_mesh_asset(self, new_mesh):
        self._props["skeletal_mesh_asset"] = new_mesh

    def get_skeletal_mesh_asset(self):
        return self._props["skeletal_mesh_asset"]

    def set_bounds_scale(self, new_bounds_scale):
        self.bounds_scale = float(new_bounds_scale)


class SkeletalMeshActor(Actor):
    def __init__(self, **kw):
        Actor.__init__(self, **kw)
        self.skeletal_mesh_component = SkeletalMeshComponent()
        self._props["skeletal_mesh_component"] = self.skeletal_mesh_component


class CineCameraComponent(_Obj):
    _defaults = {"current_focal_length": 35.0}

    def __init__(self):
        _Obj.__init__(self)
        self._props["filmback"] = _Struct(sensor_width=24.89, sensor_height=18.67,
                                          sensor_horizontal_offset=0.0, sensor_vertical_offset=0.0)
        self._props["lens_settings"] = _Struct(min_focal_length=4.0, max_focal_length=1000.0)
        self._props["focus_settings"] = _Struct(focus_method=CameraFocusMethod.MANUAL)


class CineCameraActor(Actor):
    def __init__(self, **kw):
        Actor.__init__(self, **kw)
        self._camera = CineCameraComponent()

    def get_cine_camera_component(self):
        return self._camera


class EditorActorSubsystem(object):
    def spawn_actor_from_object(self, object_to_use, location, rotation=None):
        assert isinstance(location, Vector) and (rotation is None or isinstance(rotation, Rotator))
        a = StaticMeshActor(location=location, rotation=rotation)
        a.static_mesh = object_to_use
        STATE.actors.append(a)
        return a

    def spawn_actor_from_class(self, actor_class, location, rotation=None):
        assert isinstance(location, Vector) and (rotation is None or isinstance(rotation, Rotator))
        a = actor_class(location=location, rotation=rotation)
        STATE.actors.append(a)
        return a

    def get_all_level_actors(self):
        return list(STATE.actors)

    def destroy_actor(self, actor_to_destroy):
        STATE.actors.remove(actor_to_destroy)
        return True


class _World(_Obj):
    pass


class UnrealEditorSubsystem(object):
    def get_editor_world(self):
        return _World(_path="/Temp/Untitled_1.Untitled_1")


class LevelEditorSubsystem(object):
    def save_current_level(self):
        raise AssertionError("must not save an untitled level")


class EditorLevelLibrary(object):
    """Legacy (pre-5.0 style) actor API, delegating to the same state."""
    _sub = EditorActorSubsystem()

    @staticmethod
    def spawn_actor_from_object(object_to_use, location, rotation=None):
        return EditorLevelLibrary._sub.spawn_actor_from_object(object_to_use, location, rotation)

    @staticmethod
    def spawn_actor_from_class(actor_class, location, rotation=None):
        return EditorLevelLibrary._sub.spawn_actor_from_class(actor_class, location, rotation)

    @staticmethod
    def get_all_level_actors():
        return list(STATE.actors)

    @staticmethod
    def destroy_actor(actor_to_destroy):
        return EditorLevelLibrary._sub.destroy_actor(actor_to_destroy)

    @staticmethod
    def get_editor_world():
        return UnrealEditorSubsystem().get_editor_world()


_SUBSYSTEMS = {}


def get_editor_subsystem(cls):
    return _SUBSYSTEMS.setdefault(cls, cls())


# -------------------------------------------------------------- sequencer
class _Channel(object):
    def __init__(self, name, kind):
        self.channel_name, self.kind = name, kind
        self.keys = []  # (frame, value, interpolation)
        self.default = None

    def get_editor_property(self, name):
        if name == "channel_name":
            return self.channel_name
        raise AttributeError(name)

    def add_key(self, time, new_value, sub_frame=0.0, time_unit="DISPLAY_RATE", interpolation=None):
        assert isinstance(time, FrameNumber) and time_unit == "DISPLAY_RATE"
        if self.kind == "bool":
            assert interpolation is None and isinstance(new_value, bool)
        else:
            assert isinstance(new_value, float)
        self.keys.append((time.value, new_value, interpolation))

    def set_default(self, default_value):
        self.default = default_value

    def evaluate(self, frame):
        """Step evaluation (good enough for bool / constant keys and key frames)."""
        val = self.default
        for f, v, _ in sorted(self.keys, key=lambda k: k[0]):
            if f <= frame:
                val = v
        return val


class MovieSceneScriptingBoolChannel(_Channel):
    def add_key(self, time, new_value, sub_frame=0.0, time_unit="DISPLAY_RATE"):  # no interpolation arg
        _Channel.add_key(self, time, new_value, sub_frame, time_unit)


class MovieSceneScriptingDoubleChannel(_Channel):
    pass


class _Section(_Obj):
    def __init__(self, track):
        _Obj.__init__(self, camera_binding_id=None, params=MovieSceneSkeletalAnimationParams())
        self.track, self.range = track, None
        self.channels = track._make_channels()

    def set_range(self, start_frame, end_frame):
        self.range = (int(start_frame), int(end_frame))

    def get_all_channels(self):
        # UE lists channels grouped by type: bool before double (MovieSceneSectionExtensions.cpp)
        return sorted(self.channels, key=lambda c: c.kind != "bool")

    def set_camera_binding_id(self, camera_binding_id):
        self._props["camera_binding_id"] = camera_binding_id


class _Track(object):
    def __init__(self):
        self.sections = []
        self.property = None

    def _make_channels(self):
        return []

    def add_section(self):
        s = _Section(self)
        self.sections.append(s)
        return s

    def get_sections(self):
        return list(self.sections)


class MovieSceneVisibilityTrack(_Track):
    def _make_channels(self):
        return [MovieSceneScriptingBoolChannel("Bool", "bool")]

    def set_property_name_and_path(self, property_name, property_path):
        self.property = (property_name, property_path)


class MovieScene3DTransformTrack(_Track):
    def _make_channels(self):
        return [MovieSceneScriptingDoubleChannel("%s.%s" % (g, a), "double")
                for g in ("Location", "Rotation", "Scale") for a in "XYZ"]


class MovieSceneCameraCutTrack(_Track):
    pass


class MovieSceneSkeletalAnimationParams(_Obj):
    _defaults = {"animation": None, "force_custom_mode": False}


class MovieSceneSkeletalAnimationTrack(_Track):
    pass


class MovieSceneBindingProxy(object):
    def __init__(self, sequence, obj):
        self.sequence, self.object, self.guid = sequence, obj, _next_guid()
        self.tracks = []

    def add_track(self, track_type):
        t = track_type()
        self.tracks.append(t)
        return t

    def get_tracks(self):
        return list(self.tracks)

    def remove(self):
        self.sequence.bindings.remove(self)


class LevelSequence(_Obj):
    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self.bindings, self.tracks = [], []
        self.display_rate, self.playback = None, [None, None]

    def set_display_rate(self, display_rate):
        self.display_rate = display_rate

    def set_playback_start(self, start_frame):
        self.playback[0] = start_frame

    def set_playback_end(self, end_frame):
        self.playback[1] = end_frame

    def set_work_range_start(self, start_time_in_seconds):
        pass

    def set_work_range_end(self, end_time_in_seconds):
        pass

    def set_view_range_start(self, start_time_in_seconds):
        pass

    def set_view_range_end(self, end_time_in_seconds):
        pass

    def add_possessable(self, object_to_possess):
        b = MovieSceneBindingProxy(self, object_to_possess)
        self.bindings.append(b)
        return b

    def get_bindings(self):
        return list(self.bindings)

    def add_track(self, track_type):  # UE 5.2+
        t = track_type()
        self.tracks.append(t)
        return t

    def get_tracks(self):
        return list(self.tracks)

    def remove_track(self, track):
        self.tracks.remove(track)
        return True

    def get_binding_id(self, binding):  # UE 5.3+
        return MovieSceneObjectBindingID(guid=binding.guid)

    def get_portable_binding_id(self, destination_sequence, binding):
        return MovieSceneObjectBindingID(guid=binding.guid)


class LevelSequenceEditorBlueprintLibrary(object):
    @staticmethod
    def open_level_sequence(level_sequence):
        STATE.opened = level_sequence
        return True

    @staticmethod
    def close_level_sequence():
        STATE.opened = None


class SystemLibrary(object):
    @staticmethod
    def quit_editor():
        STATE.quit_called = True


# ------------------------------------------------------- Movie Render Queue
class _Delegate(object):
    def __init__(self):
        self._callbacks = []

    def add_callable_unique(self, fn):
        if fn not in self._callbacks:
            self._callbacks.append(fn)

    def broadcast(self, *args):
        for fn in list(self._callbacks):
            fn(*args)


class MoviePipelineSetting(_Obj):
    pass


class MoviePipelineDeferredPassBase(MoviePipelineSetting):
    _defaults = {"disable_multisample_effects": False}


class MoviePipelineImageSequenceOutput_PNG(MoviePipelineSetting):
    _defaults = {"write_alpha": False}


class MoviePipelineImageSequenceOutput_EXR(MoviePipelineSetting):
    _defaults = {"multilayer": False}


class MoviePipelineOutputSetting(MoviePipelineSetting):
    _defaults = {
        "output_directory": None,
        "file_name_format": "{sequence_name}.{frame_number}",
        "output_resolution": None,
        "override_existing_output": True,
        "auto_version": False,
        "zero_pad_frame_numbers": 4,
        "use_custom_frame_rate": False,
        "output_frame_rate": None,
        "use_custom_playback_range": False,
        "custom_start_frame": 0,
        "custom_end_frame": 0,
    }

    def __init__(self, **kw):
        MoviePipelineSetting.__init__(self, **kw)
        self._props["output_directory"] = DirectoryPath("")
        self._props["output_resolution"] = IntPoint(1280, 720)

    @property
    def output_directory(self):
        return self._props["output_directory"]


class MoviePipelineAntiAliasingSetting(MoviePipelineSetting):
    _defaults = {
        "spatial_sample_count": 1,
        "temporal_sample_count": 1,
        "override_anti_aliasing": False,
        "render_warm_up_count": 0,
        "engine_warm_up_count": 0,
    }


class MoviePipelinePrimaryConfig(_Obj):
    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self._settings = {}
        self.transient_initialized = False

    def find_or_add_setting_by_class(self, cls):
        if cls not in self._settings:
            self._settings[cls] = cls()
        return self._settings[cls]

    def find_setting_by_class(self, cls):
        return self._settings.get(cls)

    def get_all_settings(self):
        return list(self._settings.values())

    def initialize_transient_settings(self):
        self.transient_initialized = True


class MoviePipelineExecutorJob(_Obj):
    _defaults = {"job_name": "", "sequence": None, "map": None}

    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self.job_name = ""
        self.sequence = SoftObjectPath("")
        self.map = SoftObjectPath("")
        self._config = MoviePipelinePrimaryConfig()

    def get_configuration(self):
        return self._config


class MoviePipelineQueue(_Obj):
    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self._jobs = []

    def allocate_new_job(self, job_type=MoviePipelineExecutorJob):
        job = (job_type or MoviePipelineExecutorJob)()
        self._jobs.append(job)
        return job

    def delete_all_jobs(self):
        self._jobs.clear()

    def get_jobs(self):
        return list(self._jobs)

    def copy_from(self, other_queue):
        self._jobs = list(other_queue.get_jobs())


class MoviePipelinePIEExecutor(_Obj):
    def __init__(self, **kw):
        _Obj.__init__(self, **kw)
        self.on_executor_finished_delegate = _Delegate()
        self.on_executor_errored_delegate = _Delegate()
        self.allow_unsaved_levels = False

    def set_allow_using_unsaved_levels(self, allow):
        self.allow_unsaved_levels = bool(allow)


class MoviePipelineQueueSubsystem(object):
    def __init__(self):
        self._queue = MoviePipelineQueue()
        self._rendering = False
        self.executed = []

    def get_queue(self):
        return self._queue

    def is_rendering(self):
        return self._rendering

    def render_queue_with_executor_instance(self, executor):
        self.executed.append((executor, list(self._queue.get_jobs())))


def default_mannequin_rest_pose():
    """Minimal canonical UE5 Mannequin rest pose (Y-forward, X-left, Z-up, cm)."""
    order = [
        "root", "pelvis", "spine_01", "spine_02", "spine_03", "neck_01", "head",
        "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l",
        "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r",
        "thigh_l", "calf_l", "foot_l", "ball_l",
        "thigh_r", "calf_r", "foot_r", "ball_r",
    ]
    parents = {
        "root": None, "pelvis": "root",
        "spine_01": "pelvis", "spine_02": "spine_01", "spine_03": "spine_02",
        "neck_01": "spine_03", "head": "neck_01",
        "clavicle_l": "spine_03", "upperarm_l": "clavicle_l", "lowerarm_l": "upperarm_l", "hand_l": "lowerarm_l",
        "clavicle_r": "spine_03", "upperarm_r": "clavicle_r", "lowerarm_r": "upperarm_r", "hand_r": "lowerarm_r",
        "thigh_l": "pelvis", "calf_l": "thigh_l", "foot_l": "calf_l", "ball_l": "foot_l",
        "thigh_r": "pelvis", "calf_r": "thigh_r", "foot_r": "calf_r", "ball_r": "foot_r",
    }
    idq = [0.0, 0.0, 0.0, 1.0]
    local = {
        "root": {"t": [0.0, 0.0, 0.0], "q": idq},
        "pelvis": {"t": [0.0, 0.0, 95.0], "q": idq},
        "spine_01": {"t": [0.0, 0.0, 12.0], "q": idq},
        "spine_02": {"t": [0.0, 0.0, 14.0], "q": idq},
        "spine_03": {"t": [0.0, 0.0, 16.0], "q": idq},
        "neck_01": {"t": [0.0, 0.0, 16.0], "q": idq},
        "head": {"t": [0.0, 0.0, 14.0], "q": idq},
        "clavicle_l": {"t": [3.0, 0.0, 10.0], "q": idq},
        "upperarm_l": {"t": [16.0, 0.0, -2.0], "q": idq},
        "lowerarm_l": {"t": [16.0, 0.0, -22.0], "q": idq},
        "hand_l": {"t": [14.0, 8.0, -20.0], "q": idq},
        "clavicle_r": {"t": [-3.0, 0.0, 10.0], "q": idq},
        "upperarm_r": {"t": [-16.0, 0.0, -2.0], "q": idq},
        "lowerarm_r": {"t": [-16.0, 0.0, -22.0], "q": idq},
        "hand_r": {"t": [-14.0, 8.0, -20.0], "q": idq},
        "thigh_l": {"t": [10.0, 0.0, -2.0], "q": idq},
        "calf_l": {"t": [2.0, 0.0, -43.0], "q": idq},
        "foot_l": {"t": [1.0, 0.0, -42.0], "q": idq},
        "ball_l": {"t": [0.0, 14.0, -7.0], "q": idq},
        "thigh_r": {"t": [-10.0, 0.0, -2.0], "q": idq},
        "calf_r": {"t": [-2.0, 0.0, -43.0], "q": idq},
        "foot_r": {"t": [-1.0, 0.0, -42.0], "q": idq},
        "ball_r": {"t": [0.0, 14.0, -7.0], "q": idq},
    }
    # Compute global transforms via simple additive translation (all rest q = identity)
    globs = {}
    for b in order:
        p = parents[b]
        lt = local[b]["t"]
        if p is None:
            gt = list(lt)
        else:
            pt = globs[p]["t"]
            gt = [pt[0] + lt[0], pt[1] + lt[1], pt[2] + lt[2]]
        globs[b] = {"t": gt, "q": list(idq)}
    return {"order": order, "parents": parents, "local": local, "global": globs}


def register_mannequin(path="/ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SKM_Manny_Simple", rest_pose=None):
    """Register a fake SkeletalMesh + Skeleton in STATE.assets for mannequin retarget tests."""
    skel = Skeleton(_path="/ZEDLiveLink/Assets/Mannequin/Mesh/Manny/SK_Mannequin.SK_Mannequin")
    mesh = SkeletalMesh(rest_pose=rest_pose or default_mannequin_rest_pose(),
                        skeleton=skel, _path="%s.%s" % (_pkg(path), _pkg(path).rsplit("/", 1)[-1]))
    STATE.assets[_pkg(path)] = mesh
    return mesh


def make_legacy(module):
    """Switch to UE 5.1-era names so the script's fallback paths run."""
    seq, proxy, section = module.LevelSequence, module.MovieSceneBindingProxy, module._Section
    for cls, names in ((seq, ("add_track", "get_tracks", "remove_track", "get_binding_id")),
                       (section, ("get_all_channels",))):
        for n in names:
            setattr(cls, n, _missing(n))
    def add_master_track(self, track_type):
        t = track_type()
        self.tracks.append(t)
        return t

    def remove_master_track(self, master_track):
        self.tracks.remove(master_track)
        return True

    def make_binding_id(self, binding, space=module.MovieSceneObjectBindingSpace.ROOT):
        return module.MovieSceneObjectBindingID(guid=binding.guid)

    seq.add_master_track = add_master_track
    seq.get_master_tracks = lambda self: list(self.tracks)
    seq.remove_master_track = remove_master_track
    seq.make_binding_id = make_binding_id  # deprecated in 5.0-5.2, gone in 5.3
    proxy.get_binding_id = lambda self: module.MovieSceneObjectBindingID(guid=self.guid)  # 5.1/5.2
    section.get_channels = lambda self: list(self.channels)  # removed in 5.3
    module.SequenceTimeUnit = module.MovieSceneTimeUnit  # 5.1 name
    del module.MovieSceneTimeUnit
    del module.EditorActorSubsystem


def _missing(name):
    def f(*a, **k):
        raise AttributeError(name)
    return f
