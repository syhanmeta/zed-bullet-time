"""Minimal fake of the ``pyzed.sl`` subset used by ``bt.capture_zed`` (tests only).

Frames are rendered with ``bt.mock_capture.render_view``: the "connected" cameras
(``DEVICES``, serial numbers) sit on the mock ring around the performer, cam0 on +Z,
so a single fake camera reproduces the mock world exactly (world_from_cam0 = CV_TO_GL).

Behaviour mirrored from the real SDK so the capture code is exercised honestly:
  * retrieve_image -> BGRA uint8 HxWx4; retrieve_measure(DEPTH) -> float32 Z distance in
    ``coordinate_units`` with NaN (no data), +inf (beyond max), -inf (closer than min)
  * Mat.get_data() returns the Mat's own buffer, overwritten in place on the next retrieve
  * body keypoints in the CAMERA frame of ``coordinate_system`` (RH-Y-up = OpenGL)
  * body tracking with enable_tracking needs positional tracking enabled first
  * SVO "files" are small JSON documents (also written by enable/disable_recording);
    grab() returns END_OF_SVOFILE_REACHED after the last frame
  * ERROR_CODE is ordered like pyzed's (__lt__/__le__ on .value) with the SDK 5.x warning
    codes before SUCCESS (real member order; the negative numbers here are illustrative)
  * Mat.get_data(memory_type=MEM.CPU, deep_copy=False) rejects a non-MEM memory_type
  * get_timestamp() is 0 for an SVO recorded with LOSSLESS compression ("0 if not available
    (SVO file without compression)" in the real docs)
  * read_fusion_configuration_file reads ZED360-style JSON
    {"<serial>": {"input": {...}, "world": {"rotation": [rx,ry,rz], "translation": [x,y,z]}}}
    with the world pose in COORDINATE_SYSTEM.IMAGE + metres (as the real FusionConfiguration
    docs specify) and converts it to the requested coordinate system / unit. The rotation is a
    Rodrigues vector here; the real file's rotation encoding is not relied upon by bt.
"""
from __future__ import annotations

import enum
import json
import math

import numpy as np

from bt import mock_capture as _mc
from bt.geometry import invert_pose as _invert_pose
from bt.geometry import transform_points as _transform_points

# ------------------------------------------------------------ test knobs
DEVICES = [30000001]  # serial numbers of the "connected" cameras, in ring order
SCALE = 0.125  # render size = real resolution * SCALE (keeps tests fast)
DURATION = 2.0  # seconds of mock animation (loops)
BASE_MS = 1700000000000  # timestamp of frame 0
SKEW_MS = 3.0  # extra timestamp offset per camera index (simulated missing hw sync)
OPEN_WARNING = None  # e.g. ERROR_CODE.CONFIGURATION_FALLBACK: open() succeeds with a warning
GRAB_WARNING = None  # e.g. ERROR_CODE.POTENTIAL_CALIBRATION_ISSUE: every grab() warns


def reset() -> None:
    global DEVICES, SCALE, DURATION, OPEN_WARNING, GRAB_WARNING
    DEVICES = [30000001]
    SCALE = 0.125
    DURATION = 2.0
    OPEN_WARNING = None
    GRAB_WARNING = None


# ----------------------------------------------------------------- enums
class _OrderedEnum(enum.Enum):
    """pyzed defines these comparisons on ERROR_CODE / DEPTH_MODE (compares .value)."""

    def __lt__(self, other):
        return self.value < other.value if isinstance(other, type(self)) else NotImplemented

    def __le__(self, other):
        return self.value <= other.value if isinstance(other, type(self)) else NotImplemented

    def __gt__(self, other):
        return self.value > other.value if isinstance(other, type(self)) else NotImplemented

    def __ge__(self, other):
        return self.value >= other.value if isinstance(other, type(self)) else NotImplemented


class ERROR_CODE(_OrderedEnum):
    SENSOR_CONFIGURATION_CHANGED = -6
    POTENTIAL_CALIBRATION_ISSUE = -5
    CONFIGURATION_FALLBACK = -4
    SENSORS_DATA_REQUIRED = -3
    CORRUPTED_FRAME = -2
    CAMERA_REBOOTING = -1
    SUCCESS = 0
    FAILURE = 1
    CAMERA_NOT_DETECTED = 3
    INVALID_RESOLUTION = 5
    INVALID_SVO_FILE = 13
    END_OF_SVOFILE_REACHED = 14
    INVALID_FUNCTION_PARAMETERS = 17
    INVALID_FUNCTION_CALL = 18
    CAMERA_FAILED_TO_SETUP = 21
    CAMERA_STREAM_FAILED_TO_START = 22
    LAST = 99


class MEM(enum.Enum):
    CPU = 1
    GPU = 2
    BOTH = 3


class RESOLUTION(enum.Enum):
    HD2K = 0
    HD1080 = 1
    HD720 = 3
    VGA = 5
    AUTO = 10
    LAST = 11


_SIZES = {"HD2K": (2208, 1242), "HD1080": (1920, 1080), "HD720": (1280, 720), "VGA": (672, 376)}


class DEPTH_MODE(_OrderedEnum):  # member names as in pyzed (SDK 5.x)
    NONE = 0
    PERFORMANCE = 1
    QUALITY = 2
    ULTRA = 3
    NEURAL_LIGHT = 4
    NEURAL = 5
    NEURAL_PLUS = 6
    CUSTOM = 7
    NEURAL_MAX = 8
    LAST = 9


class UNIT(enum.Enum):
    MILLIMETER = 0
    CENTIMETER = 1
    METER = 2


_UNIT_SCALE = {"MILLIMETER": 1000.0, "CENTIMETER": 100.0, "METER": 1.0}


class COORDINATE_SYSTEM(enum.Enum):
    IMAGE = 0
    LEFT_HANDED_Y_UP = 1
    RIGHT_HANDED_Y_UP = 2


class REFERENCE_FRAME(enum.Enum):
    WORLD = 0
    CAMERA = 1


class VIEW(enum.Enum):
    LEFT = 0
    RIGHT = 1


class MEASURE(enum.Enum):
    DISPARITY = 0
    DEPTH = 1


class TIME_REFERENCE(enum.Enum):
    IMAGE = 0
    CURRENT = 1


class SVO_COMPRESSION_MODE(enum.Enum):
    LOSSLESS = 0
    H264 = 1
    H265 = 2
    H264_LOSSLESS = 3
    H265_LOSSLESS = 4
    LAST = 5


class MODEL(enum.Enum):
    ZED = 0
    ZED_M = 1
    ZED2 = 2
    ZED2i = 3
    LAST = 99


class BODY_FORMAT(enum.Enum):
    BODY_18 = 0
    BODY_34 = 1
    BODY_38 = 2
    LAST = 3


class BODY_TRACKING_MODEL(enum.Enum):
    HUMAN_BODY_FAST = 0
    HUMAN_BODY_MEDIUM = 1
    HUMAN_BODY_ACCURATE = 2
    LAST = 3


class OBJECT_TRACKING_STATE(enum.Enum):
    OFF = 0
    OK = 1
    SEARCHING = 2
    TERMINATE = 3
    LAST = 4


class VIDEO_SETTINGS(enum.Enum):
    BRIGHTNESS = 0
    CONTRAST = 1
    HUE = 2
    SATURATION = 3
    SHARPNESS = 4
    GAMMA = 5
    GAIN = 6
    EXPOSURE = 7
    AEC_AGC = 8
    WHITEBALANCE_TEMPERATURE = 9
    WHITEBALANCE_AUTO = 10
    LAST = 99


BODY_18_PARTS = enum.Enum("BODY_18_PARTS", [(n, i) for i, n in enumerate([
    "NOSE", "NECK", "RIGHT_SHOULDER", "RIGHT_ELBOW", "RIGHT_WRIST", "LEFT_SHOULDER",
    "LEFT_ELBOW", "LEFT_WRIST", "RIGHT_HIP", "RIGHT_KNEE", "RIGHT_ANKLE", "LEFT_HIP",
    "LEFT_KNEE", "LEFT_ANKLE", "RIGHT_EYE", "LEFT_EYE", "RIGHT_EAR", "LEFT_EAR", "LAST"])])
_P = BODY_18_PARTS
BODY_18_BONES = [
    (_P.NOSE, _P.NECK), (_P.NECK, _P.RIGHT_SHOULDER), (_P.RIGHT_SHOULDER, _P.RIGHT_ELBOW),
    (_P.RIGHT_ELBOW, _P.RIGHT_WRIST), (_P.NECK, _P.LEFT_SHOULDER), (_P.LEFT_SHOULDER, _P.LEFT_ELBOW),
    (_P.LEFT_ELBOW, _P.LEFT_WRIST), (_P.RIGHT_SHOULDER, _P.RIGHT_HIP), (_P.RIGHT_HIP, _P.RIGHT_KNEE),
    (_P.RIGHT_KNEE, _P.RIGHT_ANKLE), (_P.LEFT_SHOULDER, _P.LEFT_HIP), (_P.LEFT_HIP, _P.LEFT_KNEE),
    (_P.LEFT_KNEE, _P.LEFT_ANKLE), (_P.RIGHT_SHOULDER, _P.LEFT_SHOULDER), (_P.NOSE, _P.LEFT_EYE),
    (_P.LEFT_EYE, _P.LEFT_EAR), (_P.NOSE, _P.RIGHT_EYE), (_P.RIGHT_EYE, _P.RIGHT_EAR),
]
# BODY_34 / BODY_38: placeholder part names, chain bones (enough for the code path)
BODY_34_PARTS = enum.Enum("BODY_34_PARTS", [("KP%d" % i, i) for i in range(34)] + [("LAST", 34)])
BODY_38_PARTS = enum.Enum("BODY_38_PARTS", [("KP%d" % i, i) for i in range(38)] + [("LAST", 38)])
BODY_34_BONES = [(BODY_34_PARTS(i), BODY_34_PARTS(i + 1)) for i in range(33)]
BODY_38_BONES = [(BODY_38_PARTS(i), BODY_38_PARTS(i + 1)) for i in range(37)]

# mock skeleton joint -> BODY_18 slot (eyes / ears stay NaN = not detected)
_MOCK_TO_18 = {
    "head": 0, "neck": 1, "right_shoulder": 2, "right_elbow": 3, "right_hand": 4,
    "left_shoulder": 5, "left_elbow": 6, "left_hand": 7, "right_hip": 8, "right_knee": 9,
    "right_foot": 10, "left_hip": 11, "left_knee": 12, "left_foot": 13,
}


# --------------------------------------------------------- plain classes
class Resolution(object):
    def __init__(self, width=0, height=0):
        self.width = int(width)
        self.height = int(height)


class CameraParameters(object):
    def __init__(self, fx, fy, cx, cy):
        self.fx, self.fy, self.cx, self.cy = fx, fy, cx, cy


class CalibrationParameters(object):
    def __init__(self, left, right):
        self.left_cam = left
        self.right_cam = right


class CameraConfiguration(object):
    def __init__(self, calib, res, fps):
        self.calibration_parameters = calib
        self.resolution = res
        self.fps = float(fps)


class CameraInformation(object):
    def __init__(self, serial, cfg):
        self.serial_number = serial
        self.camera_model = MODEL.ZED2i
        self.camera_configuration = cfg


class DeviceProperties(object):
    def __init__(self, serial):
        self.serial_number = serial
        self.camera_model = MODEL.ZED2i


class Timestamp(object):
    def __init__(self, ns=0):
        self._ns = int(ns)

    def get_milliseconds(self):
        return self._ns // 1000000

    def get_nanoseconds(self):
        return self._ns


class Mat(object):
    def __init__(self):
        self._data = None

    def _store(self, arr):
        if self._data is None or self._data.shape != arr.shape or self._data.dtype != arr.dtype:
            self._data = np.empty_like(arr)
        self._data[...] = arr  # reuse the buffer like the SDK does

    def get_data(self, memory_type=MEM.CPU, deep_copy=False):
        if not isinstance(memory_type, MEM):
            raise TypeError("Argument is not of MEM type.")
        return self._data.copy() if deep_copy else self._data


class Transform(object):
    def __init__(self, m=None):
        self.m = np.eye(4) if m is None else np.asarray(m, dtype=np.float64).reshape(4, 4)


class FusionConfiguration(object):
    def __init__(self, serial, pose):
        self.serial_number = serial
        self.pose = pose


class InitParameters(object):
    def __init__(self):
        self.camera_resolution = RESOLUTION.AUTO  # real SDK default
        self.camera_fps = 0
        self.depth_mode = DEPTH_MODE.NEURAL
        self.coordinate_units = UNIT.MILLIMETER  # real SDK default
        self.coordinate_system = COORDINATE_SYSTEM.IMAGE  # real SDK default
        self.depth_minimum_distance = -1.0
        self.depth_maximum_distance = -1.0
        self.svo_real_time_mode = False
        self._svo = None
        self._serial = None

    def set_from_svo_file(self, path):
        self._svo = str(path)

    def set_from_serial_number(self, serial, bus_type=None):
        self._serial = int(serial)


class RuntimeParameters(object):
    def __init__(self):
        self.confidence_threshold = 95
        self.texture_confidence_threshold = 100
        self.measure3D_reference_frame = REFERENCE_FRAME.CAMERA
        self.enable_depth = True


class RecordingParameters(object):
    def __init__(self, video_filename="myRecording.svo2", compression_mode=SVO_COMPRESSION_MODE.H265,
                 target_framerate=0, bitrate=0, transcode_streaming_input=False):
        self.video_filename = video_filename
        self.compression_mode = compression_mode


class PositionalTrackingParameters(object):
    def __init__(self):
        self.set_as_static = False
        self.set_floor_as_origin = False


class BodyTrackingParameters(object):
    def __init__(self):
        self.enable_tracking = True
        self.enable_body_fitting = False
        self.detection_model = BODY_TRACKING_MODEL.HUMAN_BODY_ACCURATE
        self.body_format = BODY_FORMAT.BODY_18


class BodyTrackingRuntimeParameters(object):
    def __init__(self):
        self.detection_confidence_threshold = 50


class BodyData(object):
    def __init__(self):
        self.id = -1
        self.tracking_state = OBJECT_TRACKING_STATE.OFF
        self.keypoint = np.zeros((0, 3), np.float32)
        self.keypoint_confidence = np.zeros((0,), np.float32)


class Bodies(object):
    def __init__(self):
        self.body_list = []
        self.is_new = False


_IMAGE_TO_RH_Y_UP = np.diag([1.0, -1.0, -1.0, 1.0])  # axis flip, its own inverse


def read_fusion_configuration_file(json_config_filename, coord_system, unit):
    with open(json_config_filename, "r", encoding="utf-8") as f:
        d = json.load(f)
    scale = _UNIT_SCALE[unit.name]
    out = []
    for serial, conf in d.items():
        w = conf["world"]
        m = np.eye(4)  # world_from_cam with world AND camera in IMAGE convention, metres
        m[:3, :3] = _rodrigues(w["rotation"])
        m[:3, 3] = np.asarray(w["translation"], dtype=np.float64)
        if coord_system == COORDINATE_SYSTEM.RIGHT_HANDED_Y_UP:
            m = _IMAGE_TO_RH_Y_UP @ m @ _IMAGE_TO_RH_Y_UP
        elif coord_system != COORDINATE_SYSTEM.IMAGE:
            raise NotImplementedError("fake: coordinate system %s" % coord_system)
        m[:3, 3] *= scale
        out.append(FusionConfiguration(int(serial), Transform(m)))
    return out


def _rodrigues(rv):
    rv = np.asarray(rv, dtype=np.float64)
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


# ----------------------------------------------------------------- Camera
class Camera(object):
    def __init__(self):
        self._open = False
        self._rec = None
        self._tracking = False
        self._bodies = None
        self._settings = {}

    def set_camera_settings(self, settings, value=-1):
        if not isinstance(settings, VIDEO_SETTINGS):
            return ERROR_CODE.INVALID_FUNCTION_PARAMETERS
        self._settings[settings.name] = int(value)
        return ERROR_CODE.SUCCESS

    def get_camera_settings(self, settings):
        if not isinstance(settings, VIDEO_SETTINGS):
            return ERROR_CODE.INVALID_FUNCTION_PARAMETERS, -1
        return ERROR_CODE.SUCCESS, int(self._settings.get(settings.name, -1))

    @staticmethod
    def get_device_list():
        return [DeviceProperties(s) for s in DEVICES]

    @staticmethod
    def get_sdk_version():
        return "5.0.0-fake"

    def open(self, init):
        self._init = init
        self._svo = None
        if init._svo is not None:
            try:
                with open(init._svo, "r", encoding="utf-8") as f:
                    svo = json.load(f)
                assert svo.get("fake_svo") == 1
            except Exception:
                return ERROR_CODE.INVALID_SVO_FILE
            self._svo = svo
            serial, res_name, fps = int(svo["serial"]), svo["resolution"], float(svo["fps"])
            if res_name not in _SIZES:
                return ERROR_CODE.INVALID_SVO_FILE
        else:
            if not DEVICES:
                return ERROR_CODE.CAMERA_NOT_DETECTED
            serial = init._serial if init._serial is not None else DEVICES[0]
            if serial not in DEVICES:
                return ERROR_CODE.CAMERA_NOT_DETECTED
            res_name, fps = init.camera_resolution.name, float(init.camera_fps or 30)
        self._serial, self._res, self._fps = serial, res_name, fps
        w, h = _SIZES[res_name]
        w, h = max(8, int(round(w * SCALE))), max(8, int(round(h * SCALE)))
        ring = _mc.ring_cameras(max(1, len(DEVICES)), w, h)
        idx = DEVICES.index(serial) if serial in DEVICES else 0
        self._idx = idx
        self._cam = ring[idx]
        self._frame = -1  # index of the last grabbed frame (in "recording time")
        self._pos = 0  # SVO read position
        self._open = True
        return OPEN_WARNING or ERROR_CODE.SUCCESS

    def close(self):
        if self._rec is not None:
            self.disable_recording()
        self._open = False

    # ------------------------------------------------------------ info
    def get_camera_information(self, resizer=None):
        c = self._cam
        left = CameraParameters(c.fx, c.fy, c.cx, c.cy)
        cfg = CameraConfiguration(CalibrationParameters(left, left), Resolution(c.width, c.height), self._fps)
        return CameraInformation(self._serial, cfg)

    def get_frame_dropped_count(self):
        return 0

    def get_svo_number_of_frames(self):
        return int(self._svo["frames"]) if self._svo else -1

    def set_svo_position(self, frame_number):
        self._pos = int(frame_number)

    def get_svo_position(self):
        return self._pos

    # ------------------------------------------------------------ grab
    def grab(self, runtime=None):
        if not self._open:
            return ERROR_CODE.FAILURE
        if self._svo is not None:
            if self._pos >= int(self._svo["frames"]):
                return ERROR_CODE.END_OF_SVOFILE_REACHED
            self._frame = int(self._svo.get("first_frame", 0)) + self._pos
            self._pos += 1
        else:
            self._frame += 1
        self._runtime = runtime or RuntimeParameters()
        t = (self._frame / self._fps) % DURATION
        rgb, depth, _ = _mc.render_view(self._cam, t, DURATION, None, noise=False)
        self._t = t
        self._rgb = rgb
        self._depth = depth
        if self._rec is not None:
            if self._rec["first_frame"] is None:
                self._rec["first_frame"] = self._frame
            self._rec["frames"] += 1
        return GRAB_WARNING or ERROR_CODE.SUCCESS

    def get_timestamp(self, time_reference):
        if self._svo is not None and self._svo.get("compression") == "LOSSLESS":
            return Timestamp(0)  # real SDK: 0 if not available (SVO file without compression)
        offset = float(self._svo.get("ts_offset_ms", 0.0)) if self._svo is not None else 0.0
        ms = BASE_MS + self._frame * 1000.0 / self._fps + SKEW_MS * self._idx + offset
        return Timestamp(int(round(ms * 1e6)))

    def retrieve_image(self, mat, view=VIEW.LEFT, type=None, resolution=None):
        bgra = np.empty(self._rgb.shape[:2] + (4,), np.uint8)
        bgra[:, :, :3] = self._rgb[:, :, ::-1]
        bgra[:, :, 3] = 255
        mat._store(bgra)
        return ERROR_CODE.SUCCESS

    def retrieve_measure(self, mat, measure=MEASURE.DEPTH, type=None, resolution=None):
        init = self._init
        if init.depth_mode in (DEPTH_MODE.NONE, DEPTH_MODE.CUSTOM):
            return ERROR_CODE.INVALID_FUNCTION_PARAMETERS  # real: measure needs a disabled module
        d = self._depth.astype(np.float32)
        out = np.where(d > 0, d, np.nan).astype(np.float32)
        with np.errstate(invalid="ignore"):
            if init.depth_maximum_distance > 0:
                out[out > init.depth_maximum_distance] = np.inf
            if init.depth_minimum_distance > 0:
                out[out < init.depth_minimum_distance] = -np.inf
        mat._store(out * np.float32(_UNIT_SCALE[init.coordinate_units.name]))
        return ERROR_CODE.SUCCESS

    # -------------------------------------------------------- recording
    def enable_recording(self, params):
        self._rec = {"path": params.video_filename, "frames": 0, "first_frame": None,
                     "compression": params.compression_mode.name}
        return ERROR_CODE.SUCCESS

    def disable_recording(self):
        rec, self._rec = self._rec, None
        if rec is None:
            return
        with open(rec["path"], "w", encoding="utf-8") as f:
            json.dump({"fake_svo": 1, "serial": self._serial, "resolution": self._res, "fps": self._fps,
                       "frames": rec["frames"], "first_frame": rec["first_frame"] or 0,
                       "compression": rec["compression"]}, f)

    # ---------------------------------------------------- body tracking
    def enable_positional_tracking(self, params=None):
        self._tracking = True
        return ERROR_CODE.SUCCESS

    def enable_body_tracking(self, params=None):
        params = params or BodyTrackingParameters()
        if params.enable_tracking and not self._tracking:
            return ERROR_CODE.INVALID_FUNCTION_CALL
        self._bodies = params
        return ERROR_CODE.SUCCESS

    def retrieve_bodies(self, bodies, body_tracking_runtime_parameters=None, instance_id=0):
        if self._bodies is None:
            return ERROR_CODE.INVALID_FUNCTION_CALL
        fmt = self._bodies.body_format.name
        parts = globals()[fmt + "_PARTS"]
        k = len([p for p in parts if p.name != "LAST"])
        world = np.array(_mc.skeleton(self._t, DURATION), dtype=np.float64)
        cam_cv = _transform_points(_invert_pose(self._cam.pose), world)
        kp = np.full((k, 3), np.nan, np.float32)
        conf = np.full((k,), np.nan, np.float32)
        for j, name in enumerate(_mc.SKELETON_NAMES):
            slot = _MOCK_TO_18.get(name) if fmt == "BODY_18" else j
            if slot is None:
                continue
            p = cam_cv[j]
            if self._init.coordinate_system == COORDINATE_SYSTEM.RIGHT_HANDED_Y_UP:
                p = p * np.array([1.0, -1.0, -1.0])
            kp[slot] = p * _UNIT_SCALE[self._init.coordinate_units.name]
            conf[slot] = 90.0
        b = BodyData()
        b.id = 0
        b.tracking_state = OBJECT_TRACKING_STATE.OK
        b.keypoint = kp
        b.keypoint_confidence = conf
        bodies.body_list = [b]
        bodies.is_new = True
        return ERROR_CODE.SUCCESS
