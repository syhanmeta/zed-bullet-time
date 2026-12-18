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
        obj = asset_class(_path="%s.%s" % (path, asset_name))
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


class CineCameraComponent(_Obj):
    _defaults = {"current_focal_length": 35.0}

    def __init__(self):
        _Obj.__init__(self)
        self._props["filmback"] = _Struct(sensor_width=24.89, sensor_height=18.67)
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
        _Obj.__init__(self, camera_binding_id=None)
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
