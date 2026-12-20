"""ZED 2i capture -> take (live camera(s) or SVO/SVO2 playback).

    python -m bt capture --out captures/take01                        # 3 s from the first ZED 2i
    python -m bt capture --out captures/take01 --seconds 5 --body BODY_18
    python -m bt capture --out captures/svo01 --svo rec.svo2 --start-frame 120 --frames 90
    python -m bt capture --out captures/replays --replay-buffer 5     # Enter = save the last 5 s
    python -m bt capture --out captures/ring --serials 111,222,333 --calib zed360.json
    python -m bt capture --out captures/ring --svo c0.svo2,c1.svo2 --calib zed360.json
    python -m bt capture --out captures/long --seconds 60 --stream-save --matte auto-fixed

Notes
  * ``pyzed`` is imported lazily in ``main`` so the rest of ``bt`` works without the SDK.
  * By default, frames stay in memory (RGB uint8 + depth uint16 mm) during capture and are
    written to PNG afterwards so PNG encoding never throttles 30/60 fps; ``--stream-save``
    encodes and writes frames concurrently through a bounded queue to keep RAM bounded on
    long multi-camera captures.
  * Multi-camera: all cameras are grabbed and retrieved concurrently on per-camera worker
    threads. ZED 2i units are NOT hardware-synchronised, so cameras line up only to within
    ~1 frame; the per-tick timestamp skew is recorded in ``extra.capture.sync_skew_ms``.
    Multi-SVO playback aligns lagging streams to within half a frame on startup.
  * Coordinates: the SDK runs in RIGHT_HANDED_Y_UP / metres and reports 3D data in the
    CAMERA frame (x right, y up, z back = OpenGL). Body keypoints become world points via
    ``world_from_cam_cv @ CV_TO_GL @ kp_gl``. ``MEASURE.DEPTH`` is a positive Z distance.
    Single camera: world = cam0's OpenGL frame (world_from_cam0 = CV_TO_GL). Several
    cameras: world = the ZED360 calibration world (``--calib``).
  * Body tracking (``--body``) runs on cam0 by default (or all cameras with ``--body-cameras all``,
    fusing 3D world skeletons with confidence weighting and persistent ID tracking).
"""
from __future__ import annotations

import argparse
import math
import os
import queue
import re
import signal
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .bundle import META_NAME, CameraInfo, Take, decode_depth
from .geometry import CV_TO_GL, subject_pivot, transform_points, unproject_depth
from .live import emit
from .matte import auto_band, depth_band_matte

RESOLUTIONS = ("VGA", "HD720", "HD1080", "HD2K")
BODY_FORMATS = ("none", "BODY_18", "BODY_34", "BODY_38")
BODY_MODELS = ("FAST", "MEDIUM", "ACCURATE")
DEFAULT_SECONDS = 3.0
MAX_CONSECUTIVE_FAILS = 30
SYNC_NOTE = "software: ZED 2i units are not hardware-synced; cameras align within ~1 frame"

INSTALL_HELP = r"""[capture] the ZED SDK Python API (pyzed) is not available: %s

  1. Install the ZED SDK 4.x/5.x: https://www.stereolabs.com/developers/release
     (an NVIDIA GPU with a CUDA version/driver matching the SDK build is required).
  2. Install pyzed into THIS interpreter (%s, 64-bit) by running the script from the SDK folder:
       Windows: cd "C:\Program Files (x86)\ZED SDK" ; python get_python_api.py
                (PowerShell as administrator if you get "Permission denied")
       Linux  : cd /usr/local/zed ; python3 get_python_api.py   (no sudo)
     "Numpy binary incompatibility": upgrade/reinstall numpy, then rerun get_python_api.py.
  No camera at hand? `python -m bt mock --out captures/demo` writes a synthetic take.
"""
# verified: install folders and commands from docs.stereolabs.com/docs/app-development/python/install

OPEN_HINTS = """Hints:
  * plug the ZED 2i straight into a USB 3.x port (no unpowered hub); try another port / cable
  * the NVIDIA driver and CUDA must match the ZED SDK build (run "ZED Diagnostic")
  * close ZED Explorer / ZED Depth Viewer / any other program that is using the camera
  * with --serials, check the serial numbers (shown by ZED Explorer, or use --serials all)"""

SVO_HINTS = """Hints:
  * check the path; .svo2 files need ZED SDK 4.1 or newer
  * the file may be truncated if the recording was not stopped cleanly"""

MULTI_NEEDS_CALIB = """several cameras need a common world frame: calibrate the rig with ZED360
(ZED SDK tools -> ZED360 -> 'Auto Discover' -> 'Setup the room' -> one person walks slowly
through the whole area -> 'Finish calibration' -> save the configuration JSON),
then pass it with --calib zed360_config.json"""

# grab() codes ordered below SUCCESS are warnings (SDK 5.x; samples test `grab() <= SUCCESS`),
# but these two come without a usable image, so the tick is dropped.
NO_FRAME_WARNINGS = ("CORRUPTED_FRAME", "CAMERA_REBOOTING")
NO_DEPTH_MODES = ("NONE", "CUSTOM", "LAST")
USB2_FALLBACK_ERRORS = ("CAMERA_FAILED_TO_SETUP", "CAMERA_STREAM_FAILED_TO_START")
USB2_FALLBACK_HINT = (
    "  * USB 2.0 cable/port fallback causes HD720+ to fail: retry with --resolution VGA --fps 15 "
    "(or pass --usb2-fallback), or swap to a USB 3.0 data cable"
)


class CaptureError(Exception):
    """A user-facing problem (bad option, camera not found, ...): printed without a traceback."""


def _log(msg: str) -> None:
    emit("[capture] " + msg)


def _err(msg: str) -> None:
    sys.stderr.write("[capture] error: %s\n" % msg)
    sys.stderr.flush()


# ------------------------------------------------------------- small helpers
def depth_to_mm(depth_m) -> np.ndarray:
    """float metres (NaN / +-inf / <= 0 invalid) -> uint16 millimetres (0 = invalid).

    float32 fast path (bundle.encode_depth works in float64 and is too slow for 30 fps HD).
    """
    d = np.asarray(depth_m, dtype=np.float32)
    if d.ndim == 3:
        d = d[:, :, 0]
    mm = d * np.float32(1000.0)  # always a fresh array: never aliases the SDK buffer
    mm[~np.isfinite(mm)] = 0.0
    np.clip(mm, 0.0, 65535.0, out=mm)
    mm += np.float32(0.5)
    return mm.astype(np.uint16)


def bgra_to_rgb(bgra) -> np.ndarray:
    """HxWx4 BGRA (sl.Mat U8_C4) -> contiguous HxWx3 RGB copy."""
    a = np.asarray(bgra)
    return np.ascontiguousarray(a[:, :, 2::-1])


def keypoints_to_world(kp_gl, world_from_cam_cv) -> np.ndarray:
    """(K,3) keypoints in the camera's RH-Y-up (OpenGL) frame -> (K,3) world (NaN kept)."""
    kp = np.asarray(kp_gl, dtype=np.float64).reshape(-1, 3) * np.array([1.0, -1.0, -1.0])
    return transform_points(world_from_cam_cv, kp)


def sdk_ok(sl, err) -> bool:
    """True for ERROR_CODE.SUCCESS and for SDK 5.x warnings (codes ordered below SUCCESS).

    verified: pyzed's ERROR_CODE defines __lt__/__le__ on .value, its warning members
    (SENSOR_CONFIGURATION_CHANGED .. CAMERA_REBOOTING) precede SUCCESS, and the official
    samples test `open() > SUCCESS` for failure and `grab() <= SUCCESS` for a usable frame
    (zed-python-api src/pyzed/sl.pyx; zed-sdk body tracking / recording / playback samples).
    Older pyzed enums without ordering: only SUCCESS counts.
    """
    ok = sl.ERROR_CODE.SUCCESS
    if err == ok:
        return True
    try:
        return bool(err < ok)
    except TypeError:
        return False


def _val(x) -> int:
    return int(getattr(x, "value", x))


def _name(x) -> str:
    n = getattr(x, "name", None)
    return str(n) if n is not None else str(x).split(".")[-1]


def _enum_items(enum_cls) -> List[Tuple[str, Any]]:
    try:
        return [(m.name, m) for m in enum_cls]  # pyzed enums are enum.Enum subclasses
    except TypeError:
        return [(n, getattr(enum_cls, n)) for n in dir(enum_cls) if n.isupper() and not n.startswith("_")]


def enum_member(enum_cls, name: str, what: str):
    """``getattr(enum_cls, NAME)`` with an error that lists the valid names."""
    m = getattr(enum_cls, str(name).upper(), None)
    if m is None:
        names = [n for n, _ in _enum_items(enum_cls) if n != "LAST"]
        raise CaptureError("unknown %s %r; this ZED SDK offers: %s" % (what, name, ", ".join(names)))
    return m


def _default_workers(workers: Optional[int] = None) -> int:
    if workers is not None:
        w = int(workers)
        if w < 1:
            raise CaptureError("--workers must be >= 1")
        return w
    return min(16, max(4, (os.cpu_count() or 4) // 2))


def parse_matte(text: str) -> Tuple[str, Any, Any]:
    s = str(text).strip().lower()
    if s in ("auto", "auto-fixed", "none"):
        return s, None, None
    if s.startswith("world:"):
        rest = s[6:].strip()
        raw_parts = rest.split(",")
        if any(not p.strip() for p in raw_parts):
            vals: List[float] = []
        else:
            try:
                vals = [float(v.strip()) for v in raw_parts]
            except ValueError:
                vals = []
        if len(vals) == 1 and math.isfinite(vals[0]) and vals[0] > 0:
            return "world", vals[0], None
        if len(vals) == 3 and all(math.isfinite(v) for v in vals) and vals[0] > 0 and vals[1] < vals[2]:
            return "world", vals[0], (vals[1], vals[2])
        raise CaptureError(
            "--matte world: needs world:radius or world:radius,ymin,ymax in metres (got %r)" % text
        )
    try:
        near, far = [float(v) for v in s.split(",")]
    except ValueError:
        raise CaptureError("--matte must be auto, auto-fixed, none, near,far, or world:r[,ymin,ymax] (got %r)" % text)
    if not 0.0 <= near < far:
        raise CaptureError("--matte near,far needs 0 <= near < far (got %r)" % text)
    return "band", near, far


def parse_pivot(text: str) -> Optional[List[float]]:
    s = str(text).strip().lower()
    if s == "auto":
        return None
    try:
        p = [float(v) for v in s.split(",")]
    except ValueError:
        p = []
    if len(p) != 3:
        raise CaptureError("--pivot must be auto or x,y,z in world metres (got %r)" % text)
    return p


def parse_serials(text: Optional[str]):
    """None -> None (first camera); 'all' -> 'all'; '123,456' -> [123, 456]."""
    if text is None or not str(text).strip():
        return None
    if str(text).strip().lower() == "all":
        return "all"
    try:
        serials = [int(v) for v in str(text).replace(" ", "").split(",") if v]
    except ValueError:
        raise CaptureError("--serials must be comma-separated serial numbers or 'all' (got %r)" % text)
    if len(set(serials)) != len(serials):
        raise CaptureError("--serials lists a camera twice")
    return serials


def parse_svos(text: Optional[str]) -> Optional[List[str]]:
    """None -> None; 'a.svo2' -> ['a.svo2']; 'a.svo2,b.svo2' -> ['a.svo2', 'b.svo2']."""
    if text is None or not str(text).strip():
        return None
    paths = [p.strip() for p in str(text).split(",") if p.strip()]
    if not paths:
        raise CaptureError("--svo must list at least one SVO file path (got %r)" % text)
    return paths


def command_for_line(line: str) -> str:
    """Replay-buffer console command: Enter -> save, q -> quit, anything else -> help."""
    s = line.strip().lower()
    if s in ("", "s", "save"):
        return "save"
    if s.startswith("align "):
        token = s[6:]
        return s if token=="stop" or (token.isascii() and token.isdecimal() and len(token)<=12) else "help"
    if s.startswith("light "):
        from .optical_sync import parse_measure
        return s if s=="light stop" or parse_measure(s) else "help"
    if s in ("guide on", "guide off", "analysis on", "analysis off"):
        return s
    if s.startswith("ptz "):
        from .canon_tracking import parse_ptz
        return parse_ptz(s) or "help"
    if s.startswith("aim "):
        from .director import parse_mark
        fields = s.split()
        if len(fields)==6 and parse_mark("mark %s save manual basketball %s"%(fields[1]," ".join(fields[2:]))):
            return s
    if s.startswith("mark "):
        from .director import parse_mark
        return s if parse_mark(s) else "help"
    if s in ("q", "quit", "exit"):
        return "quit"
    return "help"


# ----------------------------------------------------------------- buffers
class Tick(object):
    """One grab tick: per-camera RGB uint8 + depth uint16 mm + timestamps (+ world bodies)."""

    __slots__ = ("rgb", "depth_mm", "ts_ms", "bodies", "received", "sync_time")

    def __init__(self, rgb: List[np.ndarray], depth_mm: List[np.ndarray], ts_ms: List[float],
                 bodies: Optional[List[Dict[str, Any]]] = None):
        self.rgb = rgb
        self.depth_mm = depth_mm
        self.ts_ms = ts_ms
        self.received = self.sync_time = time.monotonic()
        self.bodies = bodies

    @property
    def nbytes(self) -> int:
        return int(sum(a.nbytes for a in self.rgb) + sum(d.nbytes for d in self.depth_mm))


class RingBuffer(object):
    """Thread-safe fixed-capacity buffer keeping the newest items (instant replay)."""

    def __init__(self, capacity: int):
        if int(capacity) < 1:
            raise ValueError("ring buffer capacity must be >= 1")
        self.capacity = int(capacity)
        self._items = deque(maxlen=self.capacity)
        self._lock = threading.Lock()
        self.pushed = 0

    @classmethod
    def for_seconds(cls, seconds: float, fps: float) -> "RingBuffer":
        return cls(max(1, int(round(float(seconds) * float(fps)))))

    def push(self, item) -> None:
        with self._lock:
            self._items.append(item)  # deque(maxlen) silently drops the oldest
            self.pushed += 1

    def snapshot(self, last: Optional[int] = None) -> list:
        """Oldest-first copy of the newest ``last`` items (all if None); later pushes don't touch it."""
        with self._lock:
            items = list(self._items)
        if last is not None:
            items = items[-int(last):] if int(last) > 0 else []
        return items

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


class _SigintStop(object):
    """First Ctrl+C sets ``event`` (loops finish cleanly); a second one raises KeyboardInterrupt."""

    def __init__(self):
        self.event = threading.Event()
        self._old = None
        self._installed = False

    def _handler(self, signum, frame):
        if self.event.is_set():
            raise KeyboardInterrupt
        self.event.set()
        _log("Ctrl+C: stopping (press again to abort)")

    def __enter__(self) -> threading.Event:
        if threading.current_thread() is threading.main_thread():
            self._old = signal.signal(signal.SIGINT, self._handler)
            self._installed = True
        return self.event

    def __exit__(self, *exc) -> None:
        if self._installed:  # the previous handler may be None (installed outside Python)
            signal.signal(signal.SIGINT, self._old if self._old is not None else signal.SIG_DFL)
            self._installed = False


class CommandInbox:
    """Keep event saves FIFO, collapse preview updates, and prioritize stopping."""

    STOPS = ("ptz off", "ptz native-off", "ptz fixed")

    def __init__(self):
        self.pending = deque()
        self.lock = threading.Lock()
        self.controlled = False

    def put(self, command):
        with self.lock:
            entry = (time.monotonic(), command)
            if command in self.STOPS or command in ("eof","quit"):
                self.pending = deque((t,c) for t,c in self.pending
                                     if not c.startswith(("aim ","ptz ")) or c in self.STOPS)
                if command in self.STOPS:
                    if not self.pending or self.pending[0][1] not in self.STOPS:
                        self.pending.appendleft(entry)
                    elif command == "ptz native-off":
                        self.pending[0] = entry
                    self.controlled = False
                    return
                if self.controlled:
                    self.pending.appendleft((entry[0],"ptz off"))
                    self.controlled = False
            elif command.startswith("ptz "):
                self.controlled = True
            # Keep only the newest sample in the current run. Never move a target
            # backwards across a hold, selection, or arm boundary.
            if command.startswith(("aim ","guide ")) or command in ("ptz ping","ptz lost"):
                key = command.split()[0]+" " if not command.startswith("ptz ") else command
                for i in range(len(self.pending)-1,-1,-1):
                    previous = self.pending[i][1]
                    if command=="ptz lost" and previous.startswith("aim "):
                        break
                    if previous.startswith(key):
                        self.pending[i] = entry
                        return
                    if previous not in ("ptz ping",) and not previous.startswith(("aim ","guide ")):
                        break
            self.pending.append(entry)

    def get_nowait(self):
        with self.lock:
            if not self.pending:
                raise queue.Empty
            stamp, command = self.pending.popleft()
            if (command.startswith(("aim ","ptz ")) and command not in self.STOPS
                    and time.monotonic()-stamp >= .45):
                self.pending = deque((t,c) for t,c in self.pending
                                     if not c.startswith(("aim ","ptz ")) or c in self.STOPS)
                return "ptz off"
            return command


def stdin_poller(log: Callable[[str], None] = _log) -> Callable[[], Optional[str]]:
    """Start a daemon thread reading console lines; returns ``poll() -> command | None``.

    Uses ``os.read`` on the raw fd (not ``sys.stdin.readline``) so the blocked thread holds
    no Python-level buffer lock: no shutdown hang/fatal error on Windows when we exit.
    """
    q = CommandInbox()
    try:
        fd = sys.stdin.fileno()
    except Exception:
        log("no console stdin: Ctrl+C stops the replay buffer")
        return lambda: None

    def reader() -> None:
        buf = b""
        while True:
            try:
                chunk = os.read(fd, 1024)
            except (OSError, ValueError):
                chunk = b""
            if not chunk:
                q.put("eof")
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                q.put(command_for_line(line.decode("utf-8", "replace")))

    threading.Thread(target=reader, name="bt-stdin", daemon=True).start()
    state = {"eof": False}

    def poll() -> Optional[str]:
        try:
            cmd = q.get_nowait()
        except queue.Empty:
            return None
        if cmd == "eof":
            if not state["eof"]:
                state["eof"] = True
                log("stdin closed: Ctrl+C stops the replay buffer")
            return None
        return cmd

    return poll


class _TakeWriter(object):
    """Background thread that writes replay snapshots so capture keeps running."""

    def __init__(self, write_fn: Callable[[Path, list], Any]):
        self._fn = write_fn
        self._q: "queue.Queue" = queue.Queue()
        self.written: List[Path] = []
        self.failed: List[Path] = []
        self._t = threading.Thread(target=self._run, name="bt-take-writer", daemon=True)
        self._t.start()

    def submit(self, root: Path, ticks: list) -> None:
        self._q.put((root, ticks))

    def _run(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            try:
                self._fn(*job)
                self.written.append(job[0])
            except Exception as exc:  # keep capturing even if one save fails
                self.failed.append(job[0])
                _err("saving %s failed: %s" % (job[0], exc))
            finally:
                del job  # release snapshot while waiting for the next event

    def close(self) -> None:
        self._q.put(None)
        self._t.join()


def new_take_dir(parent: Path) -> Path:
    """Reserve ``parent/take_YYYYmmdd_HHMMSS`` (suffix _2, _3... if taken)."""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    base = time.strftime("take_%Y%m%d_%H%M%S")
    for k in range(1, 1000):
        p = parent / (base if k == 1 else "%s_%d" % (base, k))
        try:
            p.mkdir()
            return p
        except FileExistsError:
            continue
    raise CaptureError("could not create a new take folder in %s" % parent)


# ------------------------------------------------------------ take writing
_FRAME_FILE = re.compile(r"^\d{6}_(rgb|depth|mask)\.png$")
_BODY_FILE = re.compile(r"^\d{6}\.json$")


def clear_take_frames(root) -> int:
    """Delete the frame files of an existing take (``--force``) so none of them is mistaken
    for part of the new take: a shorter take, ``--matte none`` or no ``--body`` would
    otherwise leave old masks / bodies that readers pick up. Returns the number removed."""
    root = Path(root)
    removed = 0
    for sub in list(root.iterdir()) if root.is_dir() else []:
        if not sub.is_dir():
            continue
        if re.match(r"^cam\d+$", sub.name):
            pattern = _FRAME_FILE
        elif sub.name == "bodies":
            pattern = _BODY_FILE
        else:
            continue  # derived outputs (web/, unreal/, bullet/...) are left alone
        for f in sub.iterdir():
            if f.is_file() and pattern.match(f.name):
                f.unlink()
                removed += 1
        try:
            sub.rmdir()  # only succeeds if now empty
        except OSError:
            pass
    return removed


def _center_window(h: int, w: int, frac: float = 1.0 / 3.0) -> np.ndarray:
    ch, cw = max(1, int(round(h * frac))), max(1, int(round(w * frac)))
    win = np.zeros((h, w), dtype=bool)
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    win[y0:y0 + ch, x0:x0 + cw] = True
    return win


def auto_subject_band(depth_m: np.ndarray, margin_m: float = 0.6, window_m: float = 0.5,
                      min_frac: float = 0.08) -> Tuple[float, float]:
    """Depth band of the nearest substantial surface in the central third of the image.

    With the ZED 2i's wide FOV (~100 deg) a performer 3 m away covers only ~1/4 of the
    central window, so a plain median lands on the background. ``matte.auto_band`` (shared
    with the other stages) takes the first ``window_m`` slice of sorted centre depths that
    holds >= ``min_frac`` of the pixels; band = its median +- margin.
    """
    return auto_band(depth_m, center_frac=1.0 / 3.0, margin_m=margin_m, window_m=window_m, min_frac=min_frac)


def subject_matte(depth_m: np.ndarray, near: Optional[float] = None, far: Optional[float] = None) -> np.ndarray:
    """matte.depth_band_matte with ``auto_subject_band`` when no band is given."""
    if near is None or far is None:
        near, far = auto_subject_band(depth_m)
    return depth_band_matte(depth_m, near, far)


def world_cylinder_matte(cam: CameraInfo, depth_m: np.ndarray, pivot, radius: float,
                         y_bounds: Optional[Tuple[float, float]] = None) -> np.ndarray:
    """3D world-space cylinder subject matte around ``pivot`` (consistent across all cameras).

    Keeps valid depth pixels whose world position satisfies ``(x-px)^2 + (z-pz)^2 <= radius^2``
    and, when ``y_bounds = (ymin, ymax)`` is given, ``ymin <= y <= ymax``.
    """
    d = np.asarray(depth_m, dtype=np.float32)
    mask = np.zeros(d.shape, dtype=bool)
    pts_cam, valid = unproject_depth(d, cam.fx, cam.fy, cam.cx, cam.cy, stride=1)
    if len(pts_cam) == 0:
        return mask
    w = transform_points(cam.pose, pts_cam)
    p = np.asarray(pivot, dtype=np.float64)
    dx = w[:, 0] - p[0]
    dz = w[:, 2] - p[2]
    inside = (dx * dx + dz * dz) <= float(radius) * float(radius)
    if y_bounds is not None:
        inside &= (w[:, 1] >= float(y_bounds[0])) & (w[:, 1] <= float(y_bounds[1]))
    mask[valid] = inside
    return mask


def fuse_bodies(per_cam_bodies: Sequence[List[Dict[str, Any]]],
                match_radius_m: float = 0.6,
                outlier_m: float = 0.35,
                prev_tracks: Optional[Dict[int, np.ndarray]] = None) -> List[Dict[str, Any]]:
    """Fuse 3D world-space skeleton detections from multiple cameras into one body list.

    Clusters detections of the same performer across cameras by median 3D torso/keypoint
    centroid (within ``match_radius_m``), rejects per-joint outliers (> ``outlier_m`` from
    median when >= 3 cameras observe the joint), and blends finite joints by confidence.
    Occluded joints (``NaN`` or ``None`` in one camera) are seamlessly filled by other cameras.
    When ``prev_tracks`` (a mutable ``{id: centroid}`` dict) is provided across frames,
    fused performers retain stable IDs even if one camera loses sight of a person.
    """
    non_empty = [(ci, bl) for ci, bl in enumerate(per_cam_bodies) if bl]
    if not non_empty:
        return []
    if len(per_cam_bodies) <= 1:
        return list(per_cam_bodies[0])

    # Each cluster: {"cams": set, "centroid": (3,), "items": [(kp_arr, conf_arr), ...]}
    clusters: List[Dict[str, Any]] = []
    for ci, blist in non_empty:
        for b in blist:
            raw_kps = b.get("keypoints") or []
            norm_kps = [([np.nan, np.nan, np.nan] if p is None else p) for p in raw_kps]
            kp = np.asarray(norm_kps, dtype=np.float64).reshape(-1, 3)
            if len(kp) == 0:
                continue
            fin = np.all(np.isfinite(kp), axis=1)
            if not fin.any():
                continue
            centroid = np.median(kp[fin], axis=0)
            raw_conf = b.get("confidence") or []
            norm_conf = [(np.nan if c is None else c) for c in raw_conf]
            conf = np.asarray(norm_conf, dtype=np.float64).ravel()
            if len(conf) < len(kp):
                pad = np.full(len(kp), 50.0, dtype=np.float64)
                pad[:len(conf)] = conf
                conf = pad
            else:
                conf = conf[:len(kp)]

            best_cl = None
            best_dist = float(match_radius_m)
            for cl in clusters:
                if ci in cl["cams"]:
                    continue
                dist = float(np.linalg.norm(centroid - cl["centroid"]))
                if dist <= best_dist:
                    best_dist = dist
                    best_cl = cl
            if best_cl is None:
                clusters.append({"cams": {ci}, "centroid": centroid, "items": [(kp, conf)]})
            else:
                best_cl["cams"].add(ci)
                best_cl["items"].append((kp, conf))
                all_c = [np.median(it[0][np.all(np.isfinite(it[0]), axis=1)], axis=0) for it in best_cl["items"]]
                best_cl["centroid"] = np.mean(all_c, axis=0)

    # Assign stable performer IDs across frames when prev_tracks is supplied (H5).
    assigned_ids: List[int] = [-1] * len(clusters)
    if prev_tracks is not None:
        track_radius = max(float(match_radius_m), 1.0)
        pairs: List[Tuple[float, int, int]] = []
        for idx, cl in enumerate(clusters):
            for tid, prev_c in prev_tracks.items():
                d = float(np.linalg.norm(cl["centroid"] - prev_c))
                if d <= track_radius:
                    pairs.append((d, idx, int(tid)))
        pairs.sort(key=lambda item: (item[0], item[2], item[1]))
        used_cl = set()
        used_tid = set()
        for _d, idx, tid in pairs:
            if idx in used_cl or tid in used_tid:
                continue
            assigned_ids[idx] = tid
            used_cl.add(idx)
            used_tid.add(tid)
        next_id = (max(prev_tracks.keys()) + 1) if prev_tracks else 0
        for idx, cl in enumerate(clusters):
            if assigned_ids[idx] < 0:
                while next_id in used_tid or next_id in prev_tracks:
                    next_id += 1
                assigned_ids[idx] = next_id
                used_tid.add(next_id)
                next_id += 1
            prev_tracks[assigned_ids[idx]] = cl["centroid"].copy()
    else:
        assigned_ids = list(range(len(clusters)))

    fused: List[Dict[str, Any]] = []
    for cid, cl in zip(assigned_ids, clusters):
        k_max = max(len(it[0]) for it in cl["items"])
        out_kp = np.full((k_max, 3), np.nan, dtype=np.float64)
        out_conf = np.full((k_max,), np.nan, dtype=np.float64)
        for j in range(k_max):
            pts_j, w_j = [], []
            for kp, conf in cl["items"]:
                if j < len(kp) and np.all(np.isfinite(kp[j])):
                    pts_j.append(kp[j])
                    cval = float(conf[j]) if (j < len(conf) and np.isfinite(conf[j])) else 50.0
                    w_j.append(max(0.0, cval))
            if not pts_j:
                continue
            arr = np.asarray(pts_j, dtype=np.float64)
            wts = np.asarray(w_j, dtype=np.float64)
            positive = wts > 0
            if not positive.any():
                continue
            arr, wts = arr[positive], wts[positive]
            if len(arr) >= 3:
                med = np.median(arr, axis=0)
                inlier = np.linalg.norm(arr - med, axis=1) <= float(outlier_m)
                if inlier.any():
                    arr, wts = arr[inlier], wts[inlier]
            out_kp[j] = np.average(arr, axis=0, weights=wts)
            out_conf[j] = float(np.max(wts))
        fused.append({
            "id": int(cid),
            "keypoints": out_kp.tolist(),
            "confidence": out_conf.tolist(),
            "cameras": len(cl["cams"]),
        })
    fused.sort(key=lambda b: b["id"])
    return fused


def estimate_pivot(cameras: List[CameraInfo], depths_m: List[np.ndarray],
                   masks: List[Optional[np.ndarray]], min_points: int = 20) -> np.ndarray:
    """World-space orbit pivot from one tick.

    Median of the masked points inside each camera's central third (a depth-band matte
    also catches the floor around the performer's feet; the image centre keeps mostly the
    subject). Fallback: the point at cam0's median centre depth on its optical axis.
    """
    pts = []
    for cam, d, m in zip(cameras, depths_m, masks):
        d = np.asarray(d, dtype=np.float32)
        if m is None:
            m = subject_matte(d)
        sel = np.asarray(m, dtype=bool) & _center_window(*d.shape)
        p, _ = unproject_depth(np.where(sel, d, 0.0), cam.fx, cam.fy, cam.cx, cam.cy)
        if len(p):
            pts.append(transform_points(cam.pose, p))
    if pts and sum(len(p) for p in pts) >= min_points:
        return subject_pivot(np.concatenate(pts))
    d0 = np.asarray(depths_m[0], dtype=np.float32)
    v = d0[_center_window(*d0.shape) & np.isfinite(d0) & (d0 > 0)]
    z = float(np.median(v)) if v.size else 2.0
    return transform_points(cameras[0].pose, np.array([[0.0, 0.0, z]]))[0]


def write_take(root, ticks: List[Tick], cameras: List[CameraInfo], name: Optional[str] = None,
               source: str = "zed2i", fps: float = 30.0,
               matte: Tuple[str, Any, Any] = ("auto", None, None),
               pivot: Optional[List[float]] = None, body_info=None,
               extra: Optional[Dict[str, Any]] = None, workers: Optional[int] = None) -> Take:
    """Encode buffered ticks into a take folder (PNG encoding in a thread pool)."""
    if not ticks:
        raise CaptureError("no frames to write")
    root = Path(root)
    extra = dict(extra or {})
    if len(cameras) > 1:
        skew = [max(t.ts_ms) - min(t.ts_ms) for t in ticks]
        cap = dict(extra.get("capture", {}))
        cap["sync_skew_ms"] = {"mean": round(float(np.mean(skew)), 3), "max": round(float(np.max(skew)), 3)}
        extra["capture"] = cap
    take = Take.create(root, name or root.name, source, fps, cameras, extra=extra)
    if body_info:
        take.set_body_info(*body_info)
    mode, near, far = matte
    fixed_bands: Optional[List[Tuple[float, float]]] = None
    world_pivot: Optional[np.ndarray] = None
    if mode == "auto-fixed":
        mid_tick = ticks[len(ticks) // 2]
        fixed_bands = [auto_subject_band(decode_depth(d, take.depth_scale_mm)) for d in mid_tick.depth_mm]
    elif mode == "world":
        if pivot is not None:
            world_pivot = np.asarray(pivot, dtype=np.float64)
        else:
            mid_depths = [decode_depth(d, take.depth_scale_mm) for d in ticks[len(ticks) // 2].depth_mm]
            world_pivot = estimate_pivot(cameras, mid_depths, [None] * len(cameras))

    def depths_masks(tick: Tick):
        depths = [decode_depth(d, take.depth_scale_mm) for d in tick.depth_mm]
        if mode == "none":
            return depths, [None] * len(depths)
        if mode == "world":
            return depths, [world_cylinder_matte(c, d, world_pivot, float(near), far)
                            for c, d in zip(cameras, depths)]
        if fixed_bands is not None:
            return depths, [subject_matte(d, b[0], b[1]) for d, b in zip(depths, fixed_bands)]
        return depths, [subject_matte(d, near, far) for d in depths]

    def write_one(i: int) -> None:
        tick = ticks[i]
        depths, masks = depths_masks(tick)
        for cam, rgb, d, m in zip(cameras, tick.rgb, depths, masks):
            take.write_frame(cam.id, i, rgb, d, m)
        if tick.bodies is not None:
            take.write_bodies(i, tick.bodies)

    t0 = time.time()
    n_workers = _default_workers(workers)
    _log("writing %d frame(s) x %d camera(s) to %s (%d workers) ..." % (len(ticks), len(cameras), root, n_workers))
    with ThreadPoolExecutor(max_workers=n_workers) as ex:
        futures = [ex.submit(write_one, i) for i in range(len(ticks))]
        try:
            for f in futures:
                f.result()  # re-raises worker exceptions
        except BaseException:  # Ctrl+C / error: drop queued frames (no cancel_futures on 3.8)
            for f in futures:
                f.cancel()
            raise
    # set counters once (write_frame's own bookkeeping is not thread-safe)
    take.frame_count = len(ticks)
    ts = [float(t.ts_ms[0]) for t in ticks]
    if any(not (v > 0) for v in ts):  # get_timestamp() is 0 for SVOs recorded without compression
        _log("no image timestamps from the SDK; using frame index / %.0f fps" % fps)
        ts = [i * 1000.0 / float(fps or 30.0) for i in range(len(ticks))]
    take.timestamps_ms = ts
    if pivot is None:
        d, m = depths_masks(ticks[len(ticks) // 2])
        pivot = estimate_pivot(cameras, d, m)
    take.pivot = [float(v) for v in pivot]
    take.save_meta()
    _log("wrote %d frame(s) x %d camera(s) to %s in %.1f s (pivot %s)"
         % (take.frame_count, len(cameras), root, time.time() - t0, ["%.2f" % v for v in take.pivot]))
    return take


class _StreamTakeWriter(object):
    """Streaming take writer: encodes & writes frames on worker threads with bounded RAM.

    Creates the ``Take`` up front (calling ``clear_take_frames`` if ``force`` and
    ``take.json`` already exists), queues incoming ``Tick``s through a bounded
    ``queue.Queue`` for backpressure, keeps at most one reference frame's depth/mask for
    pivot estimation, and persists final ``take.json`` on ``close()``.
    """

    def __init__(
        self,
        root,
        cameras: List[CameraInfo],
        name: Optional[str] = None,
        source: str = "zed2i",
        fps: float = 30.0,
        matte: Tuple[str, Any, Any] = ("auto", None, None),
        pivot: Optional[List[float]] = None,
        body_info=None,
        extra: Optional[Dict[str, Any]] = None,
        workers: Optional[int] = None,
        queue_size: Optional[int] = None,
        force: bool = False,
        planned_frames: Optional[int] = None,
    ):
        self.root = Path(root)
        self.cameras = list(cameras)
        self.fps = float(fps)
        self._matte_mode, self._matte_near, self._matte_far = matte
        self._pivot = [float(v) for v in pivot] if pivot is not None else None
        self._world_pivot: Optional[np.ndarray] = (
            np.asarray(self._pivot, dtype=np.float64) if (self._matte_mode == "world" and self._pivot is not None) else None
        )
        if workers is not None and int(workers) < 1:
            raise ValueError("workers must be >= 1")
        self._n_workers = _default_workers(workers)
        qsize = int(queue_size) if queue_size is not None else max(4, self._n_workers * 2)
        if qsize < 1:
            raise ValueError("queue_size must be >= 1")

        if force and (self.root / META_NAME).exists():
            _log("--force: removed %d file(s) of the previous take" % clear_take_frames(self.root))
        self.take = Take.create(
            self.root, name or self.root.name, source, self.fps, self.cameras, extra=dict(extra or {})
        )
        if body_info:
            self.take.set_body_info(*body_info)

        self._q: "queue.Queue" = queue.Queue(maxsize=qsize)
        self._finish = threading.Event()
        self._abort = threading.Event()
        self._err_lock = threading.Lock()
        self._error: Optional[BaseException] = None
        self._ref_lock = threading.Lock()
        self._ref_pivot: Optional[Tuple[List[np.ndarray], List[Optional[np.ndarray]]]] = None
        self._ref_has_depth = False
        self._ref_is_mid = False
        self._mid_target: Optional[int] = (
            int(planned_frames) // 2 if (planned_frames is not None and int(planned_frames) > 0) else None
        )
        self._fixed_bands: Optional[List[Optional[Tuple[float, float]]]] = (
            [None] * len(self.cameras) if self._matte_mode == "auto-fixed" else None
        )
        self._count = 0
        self._ts0: List[float] = []
        self._skews: List[float] = []
        self._closed = False
        self._t0 = time.time()

        self._pool = ThreadPoolExecutor(max_workers=self._n_workers, thread_name_prefix="bt-stream-write")
        self._workers = [self._pool.submit(self._worker_loop) for _ in range(self._n_workers)]

    @property
    def frame_count(self) -> int:
        return self._count

    @property
    def fixed_bands(self) -> Optional[List[Optional[Tuple[float, float]]]]:
        return list(self._fixed_bands) if self._fixed_bands is not None else None

    def update_capture_extra(self, **kwargs) -> None:
        cap = dict(self.take.extra.get("capture", {}))
        cap.update(kwargs)
        self.take.extra["capture"] = cap

    def _raise_if_error(self) -> None:
        with self._err_lock:
            err = self._error
        if err is None:
            return
        if isinstance(err, (CaptureError, OSError, KeyboardInterrupt)):
            raise err
        raise CaptureError("streaming write failed: %s" % err) from err

    def _drain_queue(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    def _wake_workers(self) -> None:
        for _ in range(self._n_workers):
            try:
                self._q.put_nowait(None)
            except queue.Full:
                break

    def _write_tick(self, index: int, tick: Tick,
                    bands: Optional[Tuple[Optional[Tuple[float, float]], ...]],
                    world_pivot: Optional[np.ndarray] = None) -> None:
        depths = [decode_depth(d, self.take.depth_scale_mm) for d in tick.depth_mm]
        if self._matte_mode == "none":
            masks: List[Optional[np.ndarray]] = [None] * len(depths)
        elif self._matte_mode == "world":
            if world_pivot is not None:
                masks = [world_cylinder_matte(c, d, world_pivot, float(self._matte_near), self._matte_far)
                         for c, d in zip(self.cameras, depths)]
            else:
                masks = [np.zeros(d.shape, dtype=bool) for d in depths]
        elif bands is not None:
            masks = [
                subject_matte(d, b[0], b[1]) if b is not None else np.zeros(d.shape, dtype=bool)
                for d, b in zip(depths, bands)
            ]
        else:
            masks = [subject_matte(d, self._matte_near, self._matte_far) for d in depths]

        for cam, rgb, d, m in zip(self.cameras, tick.rgb, depths, masks):
            self.take.write_frame(cam.id, index, rgb, d, m)
        if tick.bodies is not None:
            self.take.write_bodies(index, tick.bodies)

        if self._pivot is None:
            is_mid = self._mid_target is not None and index == self._mid_target
            if is_mid:
                with self._ref_lock:
                    self._ref_pivot = (depths, masks)
                    self._ref_has_depth = True
                    self._ref_is_mid = True
            elif index == 0:
                has_depth = any(bool(np.any(d > 0)) for d in depths)
                with self._ref_lock:
                    if self._ref_pivot is None:
                        self._ref_pivot = (depths, masks)
                        self._ref_has_depth = has_depth
            elif not self._ref_has_depth:
                if any(bool(np.any(d > 0)) for d in depths):
                    with self._ref_lock:
                        if not self._ref_is_mid and not self._ref_has_depth:
                            self._ref_pivot = (depths, masks)
                            self._ref_has_depth = True

    def _worker_loop(self) -> None:
        while not self._abort.is_set():
            if self._finish.is_set():
                try:
                    item = self._q.get_nowait()
                except queue.Empty:
                    return
            else:
                try:
                    item = self._q.get(timeout=0.05)
                except queue.Empty:
                    continue
            if item is None:
                return
            index, tick, bands, wp = item
            try:
                self._write_tick(index, tick, bands, wp)
            except BaseException as exc:
                with self._err_lock:
                    if self._error is None:
                        self._error = exc
                self._abort.set()
                return

    def submit(self, tick: Tick) -> int:
        if self._closed:
            raise CaptureError("cannot submit frames to a closed take writer")
        self._raise_if_error()

        bands: Optional[Tuple[Optional[Tuple[float, float]], ...]] = None
        if self._fixed_bands is not None:
            for ci, d_u16 in enumerate(tick.depth_mm):
                if self._fixed_bands[ci] is None and bool(np.any(d_u16 > 0)):
                    d_m = decode_depth(d_u16, self.take.depth_scale_mm)
                    self._fixed_bands[ci] = auto_subject_band(d_m)
            bands = tuple(self._fixed_bands)

        if self._matte_mode == "world" and self._world_pivot is None:
            if any(bool(np.any(d_u16 > 0)) for d_u16 in tick.depth_mm):
                ds = [decode_depth(d_u16, self.take.depth_scale_mm) for d_u16 in tick.depth_mm]
                self._world_pivot = estimate_pivot(self.cameras, ds, [None] * len(self.cameras))

        index = self._count
        item = (index, tick, bands, self._world_pivot)
        while True:
            self._raise_if_error()
            try:
                self._q.put(item, timeout=0.05)
                break
            except queue.Full:
                continue
        self._count += 1
        self._ts0.append(float(tick.ts_ms[0]))
        if len(self.cameras) > 1:
            self._skews.append(float(max(tick.ts_ms) - min(tick.ts_ms)))
        return index

    def abort(self) -> None:
        """Stop workers immediately, drop queued frames, and shut down the thread pool."""
        if self._closed:
            return
        self._closed = True
        self._abort.set()
        self._drain_queue()
        self._wake_workers()
        try:
            for f in self._workers:
                try:
                    f.result()
                except BaseException:
                    pass
        finally:
            self._pool.shutdown(wait=True)
            self._ref_pivot = None

    def close(self) -> Take:
        """Flush all queued frames, wait for workers, and write final ``take.json``."""
        if self._closed:
            return self.take
        self._closed = True
        self._finish.set()
        self._wake_workers()
        try:
            for f in self._workers:
                f.result()
        except BaseException:
            self._abort.set()
            self._drain_queue()
            self._wake_workers()
            for f in self._workers:
                try:
                    f.result()
                except BaseException:
                    pass
            raise
        finally:
            self._pool.shutdown(wait=True)

        self._raise_if_error()
        if self._count == 0:
            raise CaptureError("no frames to write")

        if len(self.cameras) > 1 and self._skews:
            cap = dict(self.take.extra.get("capture", {}))
            cap["sync_skew_ms"] = {
                "mean": round(float(np.mean(self._skews)), 3),
                "max": round(float(np.max(self._skews)), 3),
            }
            self.take.extra["capture"] = cap

        self.take.frame_count = self._count
        ts = list(self._ts0)
        if any(not (v > 0) for v in ts):  # get_timestamp() is 0 for SVOs recorded without compression
            _log("no image timestamps from the SDK; using frame index / %.0f fps" % self.fps)
            ts = [i * 1000.0 / float(self.fps or 30.0) for i in range(self._count)]
        self.take.timestamps_ms = ts

        if self._pivot is None:
            if self._ref_pivot is not None:
                d, m = self._ref_pivot
                pivot_val = estimate_pivot(self.cameras, d, m)
            else:
                pivot_val = [0.0, 0.0, -2.0]
        else:
            pivot_val = self._pivot
        self._ref_pivot = None
        self.take.pivot = [float(v) for v in pivot_val]
        self.take.save_meta()
        _log("streamed %d frame(s) x %d camera(s) to %s in %.1f s (pivot %s)"
             % (self.take.frame_count, len(self.cameras), self.root, time.time() - self._t0,
                ["%.2f" % v for v in self.take.pivot]))
        return self.take


# --------------------------------------------------------------- ZED access
def import_pyzed():
    try:
        import pyzed.sl as sl  # ZED SDK Python API (installed by get_python_api.py)
    except Exception as exc:  # ImportError, or OSError/DLL errors when CUDA is missing
        sys.stderr.write(INSTALL_HELP % (exc, sys.executable))
        return None
    return sl


def camera_params(info) -> Tuple[int, int, float, float, float, float, float]:
    """(width, height, fx, fy, cx, cy, fps) of the rectified left image.

    SDK 4.x/5.x: info.camera_configuration.{calibration_parameters,resolution,fps};
    SDK 3.x fallback: info.{calibration_parameters,camera_resolution,camera_fps}.
    verified (4.x/5.x path): CameraInformation.{camera_configuration,serial_number,camera_model},
    CameraConfiguration.{calibration_parameters,resolution,fps}, CalibrationParameters.left_cam
    (rectified fx, fy, cx, cy) (sl.pyx). The 3.x names are untested.
    """
    cfg = getattr(info, "camera_configuration", None)
    calib = getattr(cfg, "calibration_parameters", None)
    if calib is None:
        calib = getattr(info, "calibration_parameters")
    res = getattr(cfg, "resolution", None)
    if res is None:
        res = getattr(info, "camera_resolution")
    fps = getattr(cfg, "fps", None)
    if fps is None:
        fps = getattr(info, "camera_fps", 0.0)
    left = calib.left_cam
    return (int(res.width), int(res.height), float(left.fx), float(left.fy),
            float(left.cx), float(left.cy), float(fps or 0.0))


def load_calibration(sl, path) -> Dict[int, np.ndarray]:
    """ZED360 fusion configuration JSON -> {serial: world_from_cam (OpenCV camera frame)}."""
    if not os.path.isfile(str(path)):
        raise CaptureError("calibration file not found: %s" % path)
    reader = getattr(sl, "read_fusion_configuration_file", None)
    if reader is None:
        raise CaptureError("this pyzed has no read_fusion_configuration_file (ZED SDK 4.0+ needed)")
    # verified: read_fusion_configuration_file(json_config_filename, coord_system, unit) ->
    # list[FusionConfiguration] with .serial_number (int) and .pose (Transform, the camera's
    # WORLD pose in the requested unit / coordinate system) (sl.pyx; fused_cameras.py sample)
    try:
        confs = reader(str(path), sl.COORDINATE_SYSTEM.RIGHT_HANDED_Y_UP, sl.UNIT.METER)
    except Exception as exc:  # malformed JSON etc.
        raise CaptureError("could not read calibration file %s: %s" % (path, exc))
    out: Dict[int, np.ndarray] = {}
    for c in confs or []:
        # verified: Transform(Matrix4f).m -> 4x4 numpy, row-major, translation in column 3 (sl.pyx)
        pose_gl = np.asarray(c.pose.m, dtype=np.float64).reshape(4, 4)
        out[int(c.serial_number)] = pose_gl @ CV_TO_GL  # camera pose in RH-Y-up -> OpenCV camera
    if not out:
        raise CaptureError("no cameras found in calibration file %s" % path)
    return out


def body_layout(sl, fmt: str) -> Tuple[List[Tuple[int, int]], Optional[List[str]]]:
    """Bones (index pairs) and keypoint names of a ZED body format, e.g. 'BODY_18'."""
    # verified: module-level sl.BODY_{18,34,38}_BONES = [(PARTS.A, PARTS.B), ...] and
    # sl.BODY_{18,34,38}_PARTS enum.Enum classes ending with LAST (sl.pyx)
    bones_src = getattr(sl, fmt + "_BONES", None)
    if bones_src is None:
        raise CaptureError("this pyzed has no %s_BONES (ZED SDK 4.0+ needed)" % fmt)
    bones = [(_val(a), _val(b)) for a, b in bones_src]
    parts = getattr(sl, fmt + "_PARTS", None)
    names = None
    if parts is not None:
        items = sorted((_val(m), n) for n, m in _enum_items(parts) if n != "LAST")
        names = [n.lower() for _, n in items]
    return bones, names


class _Unit(object):
    """One opened ZED (live or SVO) plus its reusable sl.Mat buffers."""

    def __init__(self, sl, zed, cam: CameraInfo, fps: float, recording: bool = False):
        self.sl = sl
        self.zed = zed
        self.cam = cam
        self.fps = fps
        self.recording = recording
        self.image = sl.Mat()
        self.depth = sl.Mat()
        self.body_rt = None
        self.bodies = None
        self.kp_count = None  # keypoints per body of the chosen format (None = keep all)
        self.depth_sign = 1.0
        self.svo_left: Optional[int] = None  # SVO frames from the start position to the end
        self.warned = set()  # grab() warning names already reported
        self.usb2_fallback = False
        self.applied_settings: Dict[str, int] = {}
        self._checked = False
        self._closed = False

    def warn_once(self, err) -> None:
        name = _name(err)
        if name not in self.warned:
            self.warned.add(name)
            _log("warning: %s (serial %s) reports %s; frames are kept" % (self.cam.id, self.cam.serial, name))

    def retrieve(self) -> Optional[Tuple[np.ndarray, np.ndarray, float]]:
        """Copy the grabbed image / depth out of the SDK; None if a retrieve call failed."""
        sl = self.sl
        err = self.zed.retrieve_image(self.image, sl.VIEW.LEFT)
        if not sdk_ok(sl, err):
            return None
        rgb = bgra_to_rgb(self.image.get_data())  # copy: get_data() aliases the Mat buffer
        err = self.zed.retrieve_measure(self.depth, sl.MEASURE.DEPTH)
        if not sdk_ok(sl, err):
            return None
        raw = self.depth.get_data()
        if not self._checked:
            self._first_frame_checks(rgb, raw)
        dmm = depth_to_mm(raw if self.depth_sign > 0 else -np.asarray(raw, dtype=np.float32))
        ts = float(self.zed.get_timestamp(sl.TIME_REFERENCE.IMAGE).get_milliseconds())
        if dmm.shape != rgb.shape[:2]:
            raise CaptureError("%s: depth %r and image %r sizes differ" % (self.cam.id, dmm.shape, rgb.shape))
        return rgb, dmm, ts

    def _first_frame_checks(self, rgb: np.ndarray, raw) -> None:
        self._checked = True
        h, w = rgb.shape[:2]
        if (w, h) != (self.cam.width, self.cam.height):
            _log("%s: image is %dx%d but calibration says %dx%d; rescaling intrinsics"
                 % (self.cam.id, w, h, self.cam.width, self.cam.height))
            self.cam = self.cam.scaled(w, h)
        d = np.asarray(raw, dtype=np.float32)
        fin = d[np.isfinite(d)]
        pos, neg = int(np.count_nonzero(fin > 0)), int(np.count_nonzero(fin < 0))
        if neg > pos:  # MEASURE.DEPTH should be a positive distance; never lose a take over a sign
            self.depth_sign = -1.0
            _log("warning: %s depth values are negative in this SDK build; using |Z|" % self.cam.id)
        elif pos == 0:
            _log("warning: %s first frame has no valid depth (lens covered? subject outside "
                 "--min-depth/--max-depth? depth module failed?)" % self.cam.id)

    def retrieve_bodies(self) -> List[Dict[str, Any]]:
        err = self.zed.retrieve_bodies(self.bodies, self.body_rt)
        if err is not None and not sdk_ok(self.sl, err):
            return []
        out = []
        k = self.kp_count
        for b in self.bodies.body_list:
            if _name(getattr(b, "tracking_state", "OK")) in ("SEARCHING", "TERMINATE"):
                continue  # lost/occluded: positions are only extrapolated
            kp = keypoints_to_world(b.keypoint, self.cam.pose)[:k]
            conf = np.asarray(getattr(b, "keypoint_confidence", []), dtype=np.float64).ravel()[:k]
            out.append({"id": int(b.id), "keypoints": kp.tolist(), "confidence": conf.tolist()})
        return out

    def dropped(self) -> int:
        # verified: Camera.get_frame_dropped_count() -> int, frames dropped since the first grab (sl.pyx)
        fn = getattr(self.zed, "get_frame_dropped_count", None)
        try:
            return int(fn()) if fn else 0
        except Exception:
            return 0

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.recording:
                self.zed.disable_recording()
        finally:
            self.zed.close()


def _grab_unit(sl, u: _Unit, runtime, eof) -> Tuple[str, Any]:
    """Grab and retrieve one camera -> ('ok', (rgb, depth_mm, ts, bodies)) | ('eof', None) | ('fail', err)."""
    err = u.zed.grab(runtime)
    if eof is not None and err == eof:
        return "eof", None
    if not sdk_ok(sl, err) or _name(err) in NO_FRAME_WARNINGS:
        return "fail", err
    if err != sl.ERROR_CODE.SUCCESS:
        u.warn_once(err)  # SDK 5.x warning: the frame is valid
    got = u.retrieve()
    if got is None:
        return "fail", "retrieve failed"
    rgb, dmm, ts = got
    bodies = u.retrieve_bodies() if u.body_rt is not None else None
    return "ok", (rgb, dmm, ts, bodies)


def _grab_units_parallel(sl, units: List[_Unit], runtime, eof,
                         executor: ThreadPoolExecutor) -> List[Tuple[str, Any]]:
    """Grab and retrieve units concurrently, preserving deterministic ``units`` order.

    Always waits for all submitted grabs to settle before re-raising so no worker thread
    touches a camera after the caller begins cleanup.
    """
    futures = [executor.submit(_grab_unit, sl, u, runtime, eof) for u in units]
    results: List[Tuple[str, Any]] = []
    first_exc: Optional[BaseException] = None
    for f in futures:
        try:
            results.append(f.result())
        except BaseException as exc:
            if first_exc is None:
                first_exc = exc
    if first_exc is not None:
        raise first_exc
    return results


def grab_tick(sl, units: List[_Unit], runtime,
              executor: Optional[ThreadPoolExecutor] = None,
              body_tracks: Optional[Dict[int, np.ndarray]] = None) -> Tuple[str, Any]:
    """Grab every camera once -> ('ok', Tick) | ('eof', None) | ('fail', error_code).

    Single camera uses a direct zero-overhead path. Multi-camera grabs and retrieves
    concurrently using ``executor`` (or a temporary pool when None) in ``units`` order.
    """
    if not units:
        raise CaptureError("no cameras open")
    eof = getattr(sl.ERROR_CODE, "END_OF_SVOFILE_REACHED", None)
    if len(units) == 1:
        status, payload = _grab_unit(sl, units[0], runtime, eof)
        if status != "ok":
            return status, payload
        rgb, dmm, ts, bodies = payload
        return "ok", Tick([rgb], [dmm], [ts], bodies)

    if all(getattr(u, "is_svo", False) for u in units):
        return align_svo_units(sl, units, runtime, max(u.fps for u in units), executor, body_tracks=body_tracks)

    if executor is not None:
        results = _grab_units_parallel(sl, units, runtime, eof, executor)
    else:
        with ThreadPoolExecutor(max_workers=len(units), thread_name_prefix="bt-grab") as local_ex:
            results = _grab_units_parallel(sl, units, runtime, eof, local_ex)

    for status, _ in results:
        if status == "eof":
            return "eof", None
    for status, payload in results:
        if status == "fail":
            return "fail", payload
    rgbs, depths, tss = [], [], []
    body_lists: List[List[Dict[str, Any]]] = []
    has_body = False
    for _, (rgb, dmm, ts, u_bodies) in results:
        rgbs.append(rgb)
        depths.append(dmm)
        tss.append(ts)
        if u_bodies is not None:
            has_body = True
            body_lists.append(u_bodies)
    bodies = fuse_bodies(body_lists, prev_tracks=body_tracks) if has_body else None
    return "ok", Tick(rgbs, depths, tss, bodies)


def align_svo_units(sl, units: List[_Unit], runtime, fps: float,
                    executor: Optional[ThreadPoolExecutor] = None,
                    stop: Optional[threading.Event] = None,
                    body_tracks: Optional[Dict[int, np.ndarray]] = None) -> Tuple[str, Any]:
    """Grab initial frames across multi-SVO units and advance lagging ones until aligned.

    Any SVO unit lagging the newest timestamp by more than ``0.5 * (1000.0 / fps)`` ms
    (when all timestamps are > 0) is advanced alone until aligned or EOF is reached.
    Retains per-camera body detections across catch-up grabs and fuses them once aligned.
    Returns ``('ok', aligned_first_tick) | ('eof', None) | ('stop', None)``.
    """
    eof = getattr(sl.ERROR_CODE, "END_OF_SVOFILE_REACHED", None)
    fails = 0
    while True:
        if stop is not None and stop.is_set():
            return "stop", None
        if len(units) == 1:
            init_results = [_grab_unit(sl, units[0], runtime, eof)]
        elif executor is not None:
            init_results = _grab_units_parallel(sl, units, runtime, eof, executor)
        else:
            with ThreadPoolExecutor(max_workers=len(units), thread_name_prefix="bt-grab") as local_ex:
                init_results = _grab_units_parallel(sl, units, runtime, eof, local_ex)
        any_eof = False
        fail_err = None
        for status, payload in init_results:
            if status == "eof":
                any_eof = True
                break
            if status == "fail" and fail_err is None:
                fail_err = payload
        if any_eof:
            return "eof", None
        if fail_err is not None:
            fails += 1
            if fails >= MAX_CONSECUTIVE_FAILS:
                raise CaptureError("grab failed %d times in a row (%s)\n%s" % (fails, _name(fail_err), SVO_HINTS))
            continue
        break

    rgbs = [payload[0] for _, payload in init_results]
    depths = [payload[1] for _, payload in init_results]
    tss = [payload[2] for _, payload in init_results]
    per_cam_bodies: List[Optional[List[Dict[str, Any]]]] = [payload[3] for _, payload in init_results]

    def _fused_bodies() -> Optional[List[Dict[str, Any]]]:
        active = [b for b in per_cam_bodies if b is not None]
        if not active:
            return None
        return fuse_bodies(active, prev_tracks=body_tracks)

    if len(units) <= 1 or any(not (t > 0) for t in tss):
        return "ok", Tick(rgbs, depths, tss, _fused_bodies())

    threshold_ms = 0.5 * (1000.0 / max(u.fps for u in units)) + 0.5  # integer-ms rounding
    skipped = [0] * len(units)
    stalled = 0
    fails = 0
    while True:
        if stop is not None and stop.is_set():
            return "stop", None
        newest = max(tss)
        lagging = [i for i, t in enumerate(tss) if (newest - t) > threshold_ms]
        if not lagging:
            break
        if len(lagging) > 1:
            sub_units = [units[i] for i in lagging]
            if executor is not None:
                results = _grab_units_parallel(sl, sub_units, runtime, eof, executor)
            else:
                with ThreadPoolExecutor(max_workers=len(lagging), thread_name_prefix="bt-grab") as local_ex:
                    results = _grab_units_parallel(sl, sub_units, runtime, eof, local_ex)
        else:
            results = [_grab_unit(sl, units[lagging[0]], runtime, eof)]

        any_eof = False
        fail_err = None
        for status, payload in results:
            if status == "eof":
                any_eof = True
                break
            if status == "fail" and fail_err is None:
                fail_err = payload
        if any_eof:
            _log("SVO timestamp alignment reached end of file before streams overlapped")
            return "eof", None
        if fail_err is not None:
            fails += 1
            if fails >= MAX_CONSECUTIVE_FAILS:
                raise CaptureError("grab failed %d times in a row (%s)\n%s" % (fails, _name(fail_err), SVO_HINTS))
            continue
        fails = 0

        advanced_ts = False
        zero_ts = False
        for idx, (_, (rgb, dmm, ts, u_bodies)) in zip(lagging, results):
            prev_ts = tss[idx]
            rgbs[idx] = rgb
            depths[idx] = dmm
            tss[idx] = ts
            per_cam_bodies[idx] = u_bodies
            skipped[idx] += 1
            if not (ts > 0):
                zero_ts = True
            elif ts > prev_ts:
                advanced_ts = True
        if zero_ts:
            break
        if not advanced_ts:
            stalled += 1
            if stalled >= MAX_CONSECUTIVE_FAILS:
                _log("warning: SVO timestamps did not advance during alignment; proceeding with current frames")
                break
        else:
            stalled = 0

    if any(skipped):
        for u, sk in zip(units, skipped):
            if u.svo_left is not None:
                u.svo_left = max(0, u.svo_left - sk)
        _log("aligned %d SVO streams (skipped %s frames; skew %.1f ms)"
             % (len(units), skipped, max(tss) - min(tss)))
    return "ok", Tick(rgbs, depths, tss, _fused_bodies())


def _apply_camera_settings(sl, zed, args, what: str) -> Dict[str, int]:
    """Lock exposure / gain / white balance uniformly across live cameras (prevents 4-cam color seams).

    verified (pyzed 5.6): sl.VIDEO_SETTINGS.{EXPOSURE, GAIN, AEC_AGC, WHITEBALANCE_TEMPERATURE,
    WHITEBALANCE_AUTO} and Camera.set_camera_settings(setting, int value=-1) -> ERROR_CODE.
    """
    applied: Dict[str, int] = {}
    vs = getattr(sl, "VIDEO_SETTINGS", None)
    setter = getattr(zed, "set_camera_settings", None)
    exp = getattr(args, "exposure", None)
    gain = getattr(args, "gain", None)
    wb = getattr(args, "whitebalance", None)
    if exp is None and gain is None and wb is None:
        return applied
    if vs is None or setter is None:
        _log("warning: %s does not expose VIDEO_SETTINGS/set_camera_settings; ignoring manual exposure/WB" % what)
        return applied

    def _set(attr: str, val: int) -> bool:
        member = getattr(vs, attr, None)
        if member is None:
            return False
        err = setter(member, int(val))
        if not sdk_ok(sl, err):
            _log("warning: %s set_camera_settings(%s=%d) returned %s" % (what, attr, int(val), _name(err)))
            return False
        return True

    if exp is not None or gain is not None:
        if (exp is not None and exp >= 0) or (gain is not None and gain >= 0):
            if _set("AEC_AGC", 0):
                if exp is not None and exp >= 0 and _set("EXPOSURE", exp):
                    applied["exposure"] = int(exp)
                if gain is not None and gain >= 0 and _set("GAIN", gain):
                    applied["gain"] = int(gain)
        else:
            if _set("AEC_AGC", 1):
                applied["aec_agc"] = 1
    if wb is not None:
        if wb >= 0:
            if _set("WHITEBALANCE_AUTO", 0) and _set("WHITEBALANCE_TEMPERATURE", wb):
                applied["whitebalance"] = int(wb)
        else:
            if _set("WHITEBALANCE_AUTO", 1):
                applied["whitebalance_auto"] = 1
    return applied


def _open_unit(sl, index: int, serial: Optional[int], args, depth_mode, resolution,
               calib: Optional[Dict[int, np.ndarray]], multi: bool,
               svo_path: Optional[str] = None) -> _Unit:
    init = sl.InitParameters()
    init.depth_mode = depth_mode
    init.coordinate_units = sl.UNIT.METER
    init.coordinate_system = sl.COORDINATE_SYSTEM.RIGHT_HANDED_Y_UP
    init.depth_minimum_distance = float(args.min_depth)
    init.depth_maximum_distance = float(args.max_depth)
    svo = svo_path if svo_path is not None else args.svo
    if svo:
        init.set_from_svo_file(str(svo))
        init.svo_real_time_mode = False  # process every recorded frame
        what = "SVO file %s" % svo
    else:
        init.camera_resolution = resolution
        init.camera_fps = int(args.fps)
        if serial is not None:
            init.set_from_serial_number(int(serial))
        what = "ZED serial %s" % serial if serial is not None else "the first ZED camera"
    zed = sl.Camera()
    _log("opening %s ..." % what)
    err = zed.open(init)
    used_usb2_fallback = False
    if not sdk_ok(sl, err):
        err_name = _name(err)
        vga_res = getattr(sl.RESOLUTION, "VGA", None)
        can_fallback = (
            not svo
            and bool(getattr(args, "usb2_fallback", False))
            and err_name in USB2_FALLBACK_ERRORS
            and vga_res is not None
            and resolution != vga_res
        )
        if can_fallback:
            try:
                zed.close()
            except Exception:
                pass
            fb_fps = min(int(args.fps), 15)
            _log("warning: %s failed with %s at %s @ %d fps; retrying VGA @ %d fps (--usb2-fallback)"
                 % (what, err_name, _name(resolution), int(args.fps), fb_fps))
            init.camera_resolution = vga_res
            init.camera_fps = fb_fps
            zed = sl.Camera()
            err = zed.open(init)
            used_usb2_fallback = sdk_ok(sl, err)
        if not sdk_ok(sl, err):
            try:
                zed.close()
            except Exception:
                pass
            hints = SVO_HINTS if svo else OPEN_HINTS
            if not svo and _name(err) in USB2_FALLBACK_ERRORS and _name(resolution) != "VGA":
                hints = hints + "\n" + USB2_FALLBACK_HINT
            raise CaptureError("could not open %s: %s\n%s" % (what, _name(err), hints))
    if err != sl.ERROR_CODE.SUCCESS:  # e.g. CONFIGURATION_FALLBACK: opened, but not as requested
        _log("warning: %s opened with %s" % (what, _name(err)))

    try:
        info = zed.get_camera_information()
        w, h, fx, fy, cx, cy, fps = camera_params(info)
        real_serial = int(getattr(info, "serial_number", serial or 0) or 0)
        model = _name(getattr(info, "camera_model", "ZED2i"))
        if calib is not None:
            if real_serial not in calib:
                raise CaptureError("camera %d is not in the calibration file (it has %s); re-run ZED360"
                                   % (real_serial, ", ".join(str(s) for s in sorted(calib))))
            pose = calib[real_serial]
        else:
            pose = CV_TO_GL  # single camera: world = cam0's OpenGL frame
        cam = CameraInfo(id="cam%d" % index, width=w, height=h, fx=fx, fy=fy, cx=cx, cy=cy,
                         world_from_cam=np.asarray(pose).tolist(), serial=real_serial or None, model=model)
        fps = fps or float(args.fps)

        svo_left = None
        applied_cfg: Dict[str, int] = {}
        if svo:
            # verified: get_svo_number_of_frames() -> int (-1 if not an SVO), set_svo_position(int)
            # = frame read by the next grab(), grab() -> END_OF_SVOFILE_REACHED at the end (sl.pyx;
            # svo_export.py / svo_playback.py samples)
            total = int(zed.get_svo_number_of_frames())
            if args.start_frame:
                if total > 0 and args.start_frame >= total:
                    raise CaptureError("--start-frame %d is past the end of the SVO (%d frames)" % (args.start_frame, total))
                zed.set_svo_position(int(args.start_frame))
            svo_left = total - int(args.start_frame) if total > 0 else None
            if multi:
                _log("SVO cam%d (serial %s): %d frames, %dx%d @ %.0f fps, starting at frame %d"
                     % (index, real_serial, total, w, h, fps, args.start_frame))
            else:
                _log("SVO: %d frames, %dx%d @ %.0f fps, starting at frame %d" % (total, w, h, fps, args.start_frame))
        else:
            _log("opened %s serial %s: %dx%d @ %.0f fps" % (model, real_serial, w, h, fps))
            applied_cfg = _apply_camera_settings(sl, zed, args, "cam%d (serial %s)" % (index, real_serial))
            if applied_cfg:
                _log("  cam%d settings locked: %s" % (index, ", ".join("%s=%s" % kv for kv in applied_cfg.items())))

        recording = False
        if args.record_svo:
            path = Path(args.record_svo)
            if multi:  # one file per camera
                path = path.with_name("%s_%d%s" % (path.stem, real_serial, path.suffix or ".svo2"))
            path.parent.mkdir(parents=True, exist_ok=True)
            # verified: RecordingParameters(video_filename, compression_mode, ...) and
            # SVO_COMPRESSION_MODE.{LOSSLESS,H264,H265,H264_LOSSLESS,H265_LOSSLESS} (sl.pyx)
            rec = sl.RecordingParameters(str(path), sl.SVO_COMPRESSION_MODE.H264)
            rerr = zed.enable_recording(rec)
            if not sdk_ok(sl, rerr):
                raise CaptureError("could not start SVO recording to %s: %s (H264 needs NVENC; "
                                   "update the GPU driver or try another path)" % (path, _name(rerr)))
            recording = True
            _log("recording SVO to %s" % path)
        unit = _Unit(sl, zed, cam, fps, recording)
        unit.is_svo = bool(svo)
        unit.svo_left = svo_left
        unit.usb2_fallback = used_usb2_fallback
        unit.applied_settings = applied_cfg
        return unit
    except BaseException:
        zed.close()
        raise


def _enable_body(sl, unit: _Unit, args):
    fmt = args.body
    bones, names = body_layout(sl, fmt)
    zed = unit.zed
    ptp = sl.PositionalTrackingParameters()
    # verified: PositionalTrackingParameters.set_as_static ("camera will not move"; tracking-
    # dependent modules work without extra computation) (sl.pyx). Body tracking with
    # enable_tracking needs positional tracking first (body tracking samples / tutorial 8).
    ptp.set_as_static = True
    err = zed.enable_positional_tracking(ptp)
    if not sdk_ok(sl, err):
        raise CaptureError("enable_positional_tracking failed: %s" % _name(err))
    btp = sl.BodyTrackingParameters()
    btp.enable_tracking = True
    # verified: BODY_FORMAT.BODY_34 "Requires body fitting enabled"; optional for BODY_38,
    # not used for BODY_18 (sl.pyx BODY_FORMAT docs)
    btp.enable_body_fitting = fmt != "BODY_18"
    btp.detection_model = getattr(sl.BODY_TRACKING_MODEL, "HUMAN_BODY_" + args.body_model)
    btp.body_format = getattr(sl.BODY_FORMAT, fmt)
    _log("enabling body tracking %s / HUMAN_BODY_%s (the first run optimises the AI model; "
         "this can take several minutes)" % (fmt, args.body_model))
    err = zed.enable_body_tracking(btp)
    if not sdk_ok(sl, err):
        raise CaptureError("enable_body_tracking failed: %s (needs internet once to download the model)" % _name(err))
    unit.body_rt = sl.BodyTrackingRuntimeParameters()
    unit.bodies = sl.Bodies()
    unit.kp_count = len(names) if names else None
    return fmt, bones, names


class _SkewGuard(object):
    """Unified multi-camera timestamp skew monitor / optional drop guard (M2).

    Prevents a 30:1 drop stall loop on persistent skew: if ``drop_skewed`` drops
    ``MAX_CONSECUTIVE_FAILS`` consecutive ticks, further dropping is automatically
    disabled with a single warning while skew exceedance counts continue accurately.
    """

    def __init__(self, max_skew_ms: Optional[float], drop_skewed: bool, n_units: int):
        self.enabled = max_skew_ms is not None and int(n_units) > 1
        self.max_skew_ms = float(max_skew_ms) if self.enabled else 0.0
        self.drop_skewed = bool(drop_skewed) and self.enabled
        self.exceeded = 0
        self.dropped = 0
        self._warned = 0
        self._consecutive_drops = 0
        self._drop_disabled = False

    def should_drop(self, tick: Tick) -> bool:
        if not self.enabled:
            return False
        skew = float(max(tick.ts_ms) - min(tick.ts_ms))
        if skew <= self.max_skew_ms:
            self._consecutive_drops = 0
            return False
        self.exceeded += 1
        if self.drop_skewed and not self._drop_disabled:
            if self._consecutive_drops < MAX_CONSECUTIVE_FAILS:
                if self._warned < 3:
                    _log("warning: multi-cam sync skew %.1f ms > --max-skew-ms %.1f ms (dropping tick)"
                         % (skew, self.max_skew_ms))
                    self._warned += 1
                self._consecutive_drops += 1
                self.dropped += 1
                return True
            self._drop_disabled = True
            _log("warning: persistent multi-cam sync skew %.1f ms > %.1f ms for %d ticks in a row; "
                 "disabling --drop-skewed to avoid stalling capture"
                 % (skew, self.max_skew_ms, MAX_CONSECUTIVE_FAILS))
            return False
        if self._warned < 3:
            _log("warning: multi-cam sync skew %.1f ms > --max-skew-ms %.1f ms"
                 % (skew, self.max_skew_ms))
            self._warned += 1
        return False

    def extra_fields(self) -> Dict[str, Any]:
        if not self.enabled:
            return {}
        return {
            "max_skew_ms": float(self.max_skew_ms),
            "skew_exceeded": int(self.exceeded),
            "skew_dropped": int(self.dropped),
        }


def capture_ticks(sl, units: List[_Unit], runtime, n_frames: int, stop: threading.Event,
                  fps: float = 30.0, executor: Optional[ThreadPoolExecutor] = None,
                  initial_tick: Optional[Tick] = None,
                  max_skew_ms: Optional[float] = None,
                  drop_skewed: bool = False,
                  skew_stats: Optional[Dict[str, int]] = None,
                  body_tracks: Optional[Dict[int, np.ndarray]] = None) -> List[Tick]:
    """Grab ticks into memory until ``n_frames`` (0 = unlimited), end of SVO or ``stop``."""
    ticks: List[Tick] = []
    fails = 0
    guard = _SkewGuard(max_skew_ms, drop_skewed, len(units))
    if body_tracks is None:
        body_tracks = {}
    every = max(1, int(round(fps)))
    if initial_tick is not None and not guard.should_drop(initial_tick):
        ticks.append(initial_tick)
        if len(ticks) % every == 0:
            _log("  %d frame(s)" % len(ticks) + ("/%d" % n_frames if n_frames > 0 else ""))
    while (n_frames <= 0 or len(ticks) < n_frames) and not stop.is_set():
        try:
            status, tick = grab_tick(sl, units, runtime, executor=executor, body_tracks=body_tracks)
        except MemoryError:  # frames live in RAM until the end: keep what fits
            _log("warning: out of memory after %d frame(s); stopping and writing those "
                 "(use --frames/--seconds or a lower --resolution)" % len(ticks))
            break
        if status == "eof":
            _log("end of SVO file reached")
            break
        if status == "fail":
            fails += 1
            if fails >= MAX_CONSECUTIVE_FAILS:
                raise CaptureError("grab failed %d times in a row (%s)\n%s" % (fails, _name(tick), OPEN_HINTS))
            continue
        fails = 0
        if guard.should_drop(tick):
            continue
        ticks.append(tick)
        if len(ticks) % every == 0:
            _log("  %d frame(s)" % len(ticks) + ("/%d" % n_frames if n_frames > 0 else ""))
    if skew_stats is not None:
        skew_stats["exceeded"] = guard.exceeded
        skew_stats["dropped"] = guard.dropped
    return ticks


# --------------------------------------------------------------------- runs
def _planned_frames(units: List[_Unit], n: int) -> Optional[int]:
    svo_lefts = [u.svo_left for u in units if u.svo_left is not None]
    svo_left = min(svo_lefts) if svo_lefts else None
    planned = n if n > 0 else svo_left
    if planned is not None and svo_left is not None:
        planned = min(planned, svo_left)
    return planned


def _run_capture(sl, args, units, runtime, matte, pivot, body_info, extra,
                 executor: Optional[ThreadPoolExecutor] = None,
                 multi_svo: bool = False) -> int:
    fps = min(u.fps for u in units)
    if args.frames is not None:
        n = int(args.frames)
    else:  # at least one frame: 0 would mean "unlimited"
        n = max(1, int(round((args.seconds if args.seconds is not None else DEFAULT_SECONDS) * fps)))
    per_tick = sum(u.cam.width * u.cam.height * 5 for u in units)  # RGB 3 B + depth 2 B per pixel
    planned = _planned_frames(units, n)
    _log("capturing %s from %d camera(s) at %.0f fps (~%.0f MB RAM per second%s; Ctrl+C stops early)"
         % ("%d frames" % n if n > 0 else "until Ctrl+C / end of file", len(units), fps, per_tick * fps / 1e6,
            ", ~%.1f GB in total" % (per_tick * planned / 1e9) if planned else ""))
    max_skew_ms = getattr(args, "max_skew_ms", None)
    drop_skewed = bool(getattr(args, "drop_skewed", False))
    skew_stats: Dict[str, int] = {}
    body_tracks: Dict[int, np.ndarray] = {}
    with _SigintStop() as stop:
        initial_tick = None
        if multi_svo:
            status, initial_tick = align_svo_units(
                sl, units, runtime, fps, executor=executor, stop=stop, body_tracks=body_tracks
            )
            if status != "ok":
                initial_tick = None
        if not multi_svo or initial_tick is not None:
            ticks = capture_ticks(
                sl, units, runtime, n, stop, fps, executor=executor, initial_tick=initial_tick,
                max_skew_ms=max_skew_ms, drop_skewed=drop_skewed, skew_stats=skew_stats,
                body_tracks=body_tracks,
            )
        else:
            ticks = []
        if stop.is_set():
            _log("stopped after %d frame(s)" % len(ticks))
    if max_skew_ms is not None and len(units) > 1:
        extra["max_skew_ms"] = float(max_skew_ms)
        extra["skew_exceeded"] = int(skew_stats.get("exceeded", 0))
        extra["skew_dropped"] = int(skew_stats.get("dropped", 0))
    is_svo = bool(parse_svos(args.svo))
    if not is_svo:
        extra["dropped_frames"] = sum(u.dropped() for u in units)
        if extra["dropped_frames"]:
            _log("warning: the SDK dropped %d frame(s) (USB bandwidth / CPU / GPU load)" % extra["dropped_frames"])
    cams = [u.cam for u in units]
    for u in units:  # finish SVO recording and free the GPU before PNG encoding
        u.close()
    if not ticks:
        raise CaptureError("no frames were captured")
    if (Path(args.out) / META_NAME).exists():  # --force: old frame files must not leak into the new take
        _log("--force: removed %d file(s) of the previous take" % clear_take_frames(args.out))
    write_take(args.out, ticks, cams, source="svo" if is_svo else "zed2i", fps=fps, matte=matte,
               pivot=pivot, body_info=body_info, extra={"capture": extra},
               workers=getattr(args, "workers", None))
    _log("inspect with: python -m bt info %s" % args.out)
    return 0


def _run_stream_capture(sl, args, units, runtime, matte, pivot, body_info, extra,
                        executor: Optional[ThreadPoolExecutor] = None,
                        multi_svo: bool = False) -> int:
    fps = min(u.fps for u in units)
    if args.frames is not None:
        n = int(args.frames)
    else:  # at least one frame: 0 would mean "unlimited"
        n = max(1, int(round((args.seconds if args.seconds is not None else DEFAULT_SECONDS) * fps)))
    is_svo = bool(parse_svos(args.svo))
    source = "svo" if is_svo else "zed2i"
    writer: Optional[_StreamTakeWriter] = None
    captured = 0
    fails = 0
    guard = _SkewGuard(getattr(args, "max_skew_ms", None), bool(getattr(args, "drop_skewed", False)), len(units))
    body_tracks: Dict[int, np.ndarray] = {}
    every = max(1, int(round(fps)))

    def _start_writer() -> _StreamTakeWriter:
        return _StreamTakeWriter(
            args.out,
            [u.cam for u in units],
            source=source,
            fps=fps,
            matte=matte,
            pivot=pivot,
            body_info=body_info,
            extra={"capture": dict(extra)},
            workers=getattr(args, "workers", None),
            force=bool(args.force),
            planned_frames=_planned_frames(units, n),
        )

    _log("streaming %s from %d camera(s) at %.0f fps -> %s (Ctrl+C stops early)"
         % ("%d frames" % n if n > 0 else "until Ctrl+C / end of file", len(units), fps, args.out))
    try:
        with _SigintStop() as stop:
            initial_tick = None
            if multi_svo:
                status, initial_tick = align_svo_units(
                    sl, units, runtime, fps, executor=executor, stop=stop, body_tracks=body_tracks
                )
                if status != "ok":
                    initial_tick = None
            if initial_tick is not None and not guard.should_drop(initial_tick):
                writer = _start_writer()
                writer.submit(initial_tick)
                captured += 1
                if captured % every == 0:
                    _log("  %d frame(s)" % captured + ("/%d" % n if n > 0 else ""))

            if not multi_svo or initial_tick is not None:
                while (n <= 0 or captured < n) and not stop.is_set():
                    try:
                        status, tick = grab_tick(sl, units, runtime, executor=executor, body_tracks=body_tracks)
                    except MemoryError:
                        _log("warning: out of memory after %d frame(s); stopping and flushing those" % captured)
                        break
                    if status == "eof":
                        _log("end of SVO file reached")
                        break
                    if status == "fail":
                        fails += 1
                        if fails >= MAX_CONSECUTIVE_FAILS:
                            raise CaptureError("grab failed %d times in a row (%s)\n%s"
                                               % (fails, _name(tick), OPEN_HINTS))
                        continue
                    fails = 0
                    if guard.should_drop(tick):
                        continue
                    if writer is None:
                        writer = _start_writer()
                    writer.submit(tick)
                    captured += 1
                    if captured % every == 0:
                        _log("  %d frame(s)" % captured + ("/%d" % n if n > 0 else ""))
            if stop.is_set():
                _log("stopped after %d frame(s)" % captured)

        if not is_svo:
            extra["dropped_frames"] = sum(u.dropped() for u in units)
            if extra["dropped_frames"]:
                _log("warning: the SDK dropped %d frame(s) (USB bandwidth / CPU / GPU load)" % extra["dropped_frames"])
        for u in units:  # finish SVO recording and free the GPU while final PNGs flush
            u.close()
        if writer is None or captured == 0:
            raise CaptureError("no frames were captured")
        if not is_svo:
            writer.update_capture_extra(dropped_frames=extra["dropped_frames"])
        if guard.enabled:
            writer.update_capture_extra(**guard.extra_fields())
        writer.close()
    except BaseException:
        if writer is not None:
            writer.abort()
        raise
    _log("inspect with: python -m bt info %s" % args.out)
    return 0


def _run_replay(sl, args, units, runtime, matte, pivot, body_info, extra, poll=None,
                executor: Optional[ThreadPoolExecutor] = None,
                multi_svo: bool = False) -> int:
    fps = min(u.fps for u in units)
    ring = RingBuffer.for_seconds(args.replay_buffer, fps)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    is_svo = bool(parse_svos(args.svo))
    source = "svo" if is_svo else "zed2i"
    guard = _SkewGuard(getattr(args, "max_skew_ms", None), bool(getattr(args, "drop_skewed", False)), len(units))
    body_tracks: Dict[int, np.ndarray] = {}

    def save(root: Path, event) -> None:
        index, ticks, mark, pair = event
        cap_meta = dict(extra, replay_buffer_s=args.replay_buffer)
        cap_meta.update(guard.extra_fields())
        cap_meta["event_frame"] = index
        event_pivot = pivot
        if mark:
            cap_meta["director"] = mark
            if mark.get("box"):
                from .director import depth_coverage
                mark["depth_valid_pct"] = depth_coverage(ticks[index].depth_mm[0],mark["box"])
            if mark.get("box") and pivot is None:
                from .director import focus
                event_pivot = focus(units[0].cam,ticks[index].depth_mm[0],mark["box"])
                mark["athlete_pivot"] = event_pivot
        cap_meta["camera_timestamps_ms"] = [[float(ts) for ts in tick.ts_ms] for tick in ticks]
        write_take(root, ticks, [u.cam for u in units], source=source, fps=fps, matte=matte,
                   pivot=event_pivot, body_info=body_info,
                   extra={"capture": cap_meta},
                   workers=getattr(args, "workers", None))

        if hybrid:
            from .canon import save_pair
            try:
                rear, telemetry = pair.result()
                report = save_pair(root,ticks,index,rear,hybrid.cfg,telemetry)
                _log("CR-N300 matched %d/%d"%(report["matched"],len(ticks)))
            except Exception as exc:
                raise CaptureError("ZED saved, CR-N300 save failed: "+type(exc).__name__) from None
        if feed:
            emit("@saved " + root.name)

    from .frame_sync import MediaClock,lookahead
    sync_clock = MediaClock()
    hybrid = None
    feed = None
    if getattr(args, "live_monitor", False):
        from .live import LiveFeed
        config = os.environ.pop("BT_HYBRID_SESSION",None)
        if config:
            import json
            from .canon import Hybrid
            hybrid = Hybrid(json.loads(config),args.replay_buffer)
        feed = LiveFeed(hybrid)
    collector = ThreadPoolExecutor(max_workers=1) if hybrid else None
    writer = _TakeWriter(save)
    pending_events = []
    post_frames = round(fps) if feed else 0
    submitted = 0

    def flush_events(final=False):
        nonlocal submitted
        while pending_events:
            index, frames, mark = pending_events[0]
            if not final and len(frames) <= index + post_frames:
                break
            pending_events.pop(0)
            from .director import clip_window
            index, frames = clip_window(index, frames, mark, fps)
            root = new_take_dir(out)
            _log("saving the last %.1f s (%d frames) -> %s" % (len(frames) / fps, len(frames), root))
            pair = None
            if hybrid:
                # Freeze history now. A slow disk must not age it out of the ring.
                deadline = min(frames[-1].sync_time,time.monotonic())+lookahead(hybrid.cfg)
                pair = collector.submit(hybrid.finish_pair,hybrid.snapshot(),deadline)
            writer.submit(root, (index, frames, mark, pair))
            submitted += 1

    if poll is None:
        poll = stdin_poller()
    per_tick = sum(u.cam.width * u.cam.height * 5 for u in units)
    _log("replay buffer: last %.1f s (%d ticks, ~%.0f MB RAM). Enter = save a take into %s, "
         "q + Enter = quit, Ctrl+C = quit" % (args.replay_buffer, ring.capacity, per_tick * ring.capacity / 1e6, out))
    fails = 0
    try:
        with _SigintStop() as stop:
            pending_tick: Optional[Tick] = None
            svo_aligned_ok = not multi_svo
            if multi_svo:
                status, pending_tick = align_svo_units(
                    sl, units, runtime, fps, executor=executor, stop=stop, body_tracks=body_tracks
                )
                if status == "ok" and pending_tick is not None:
                    svo_aligned_ok = True
                else:
                    pending_tick = None
            while not stop.is_set():
                if pending_tick is not None:
                    tick, pending_tick = pending_tick, None
                else:
                    if multi_svo and not svo_aligned_ok:
                        break
                    status, tick = grab_tick(sl, units, runtime, executor=executor, body_tracks=body_tracks)
                    if status == "eof":
                        _log("end of SVO file reached")
                        break
                    if status == "fail":
                        fails += 1
                        if fails >= MAX_CONSECUTIVE_FAILS:
                            raise CaptureError("grab failed %d times in a row (%s)\n%s" % (fails, _name(tick), OPEN_HINTS))
                        continue
                    fails = 0
                if not guard.should_drop(tick):
                    tick.sync_time = sync_clock.map(tick.received,tick.ts_ms[0]/1000)
                    ring.push(tick)
                    for _, frames, _ in pending_events:
                        frames.append(tick)
                    flush_events()
                    if feed:
                        feed.submit(tick, units, ring)
                cmd = poll() if not stop.is_set() else None
                if hybrid and cmd and cmd.startswith("align "):
                    hybrid.align_video(cmd)
                elif hybrid and cmd and cmd.startswith("light "):
                    hybrid.light(cmd)
                elif cmd in ("analysis on", "analysis off"):
                    if feed:
                        feed.analysis_enabled = cmd == "analysis on"
                elif cmd in ("guide on", "guide off"):
                    if feed:
                        feed.guide_enabled = cmd == "guide on"
                elif hybrid and cmd and cmd.startswith("ptz "):
                    hybrid.command(cmd)
                elif hybrid and cmd and cmd.startswith("aim "):
                    _,seq,*box = cmd.split()
                    back = ring.pushed-int(seq)
                    if 0<=back<len(ring):
                        chosen = ring.snapshot(back+1)[0]
                        if time.monotonic()-chosen.received<.45:
                            hybrid.point(units[0].cam,chosen,list(map(float,box)),int(seq))
                elif cmd == "save" or (feed and cmd and cmd.startswith("mark ")):
                    from .director import parse_mark, mark_index
                    mark = parse_mark(cmd)
                    snap = ring.snapshot()
                    if not snap:
                        _log("replay buffer is empty; wait for frames before saving")
                    elif feed and submitted + len(pending_events) - len(writer.written) - len(writer.failed) >= 3:
                        emit("@busy")
                    else:
                        index = mark_index(mark, ring.pushed, len(snap))
                        if index is None:
                            emit("@expired")
                            continue
                        pending_events.append((index, snap, mark))
                        flush_events()
                elif cmd == "quit":
                    break
                elif cmd == "help":
                    _log("Enter = save the last %.1f s, q + Enter = quit" % args.replay_buffer)
    finally:
        from contextlib import ExitStack
        with ExitStack() as cleanup:
            # LIFO: collect late frames, close inputs, then drain disk writes.
            cleanup.callback(writer.close)
            if hybrid:
                hybrid.stop_control()
                cleanup.callback(hybrid.close)
            if feed:
                cleanup.callback(feed.close)
            if collector:
                cleanup.callback(collector.shutdown,wait=True)
            cleanup.callback(flush_events, final=True)
            for u in units:
                cleanup.callback(u.close)
    _log("saved %d take(s)%s" % (len(writer.written), " (%d failed)" % len(writer.failed) if writer.failed else ""))
    return 1 if writer.failed else 0


def run(args, sl, poll: Optional[Callable[[], Optional[str]]] = None) -> int:
    """Capture with an already imported ``pyzed.sl`` (tests pass a fake). Returns an exit code."""
    try:
        return _run(args, sl, poll)
    except CaptureError as exc:
        _err(str(exc))
        return 2
    except OSError as exc:  # disk full, no permission, --out is a file, ...
        _err("file system error: %s (check --out / --record-svo paths and free disk space)" % exc)
        return 2
    except KeyboardInterrupt:  # second Ctrl+C (or Ctrl+C while writing PNGs)
        _err("aborted by Ctrl+C; the take may be incomplete")
        return 130


def _check_args(args) -> None:
    svos = parse_svos(args.svo)
    if args.start_frame and not svos:
        raise CaptureError("--start-frame needs --svo")
    if svos and args.serials:
        raise CaptureError("--svo and --serials are exclusive (the SVO file defines the camera)")
    if svos and args.record_svo:
        raise CaptureError("--record-svo cannot be combined with --svo playback")
    if getattr(args, "stream_save", False) and args.replay_buffer is not None:
        raise CaptureError("--stream-save cannot be combined with --replay-buffer")
    if svos:
        if len(svos) > 1 and not args.calib:
            raise CaptureError(MULTI_NEEDS_CALIB)
        for p in svos:
            if not os.path.isfile(p):
                raise CaptureError("SVO file not found: %s" % p)
    if os.path.exists(args.out) and not os.path.isdir(args.out):
        raise CaptureError("--out %s is a file; give a folder" % args.out)
    if args.frames is not None and args.frames < 0:
        raise CaptureError("--frames must be >= 0 (0 = until Ctrl+C / end of SVO)")
    if args.seconds is not None and args.seconds <= 0:
        raise CaptureError("--seconds must be > 0")
    if args.replay_buffer is not None and args.replay_buffer <= 0:
        raise CaptureError("--replay-buffer must be > 0 seconds")
    if not 0 < args.min_depth < args.max_depth:
        raise CaptureError("need 0 < --min-depth < --max-depth")
    if not 1 <= args.confidence <= 100:
        raise CaptureError("--confidence must be 1..100 (100 keeps every depth pixel)")
    if args.fps <= 0:
        raise CaptureError("--fps must be > 0")
    if args.start_frame < 0:
        raise CaptureError("--start-frame must be >= 0")
    if getattr(args, "workers", None) is not None and int(args.workers) < 1:
        raise CaptureError("--workers must be >= 1")
    max_skew = getattr(args, "max_skew_ms", None)
    if max_skew is not None:
        ms = float(max_skew)
        if not (math.isfinite(ms) and ms > 0.0):
            raise CaptureError("--max-skew-ms must be a finite number > 0")
    if getattr(args, "drop_skewed", False) and max_skew is None:
        raise CaptureError("--drop-skewed requires --max-skew-ms")
    exp = getattr(args, "exposure", None)
    if exp is not None and not (exp == -1 or 0 <= exp <= 100):
        raise CaptureError("--exposure must be -1 (auto) or 0..100 (got %r)" % exp)
    gain = getattr(args, "gain", None)
    if gain is not None and not (gain == -1 or 0 <= gain <= 100):
        raise CaptureError("--gain must be -1 (auto) or 0..100 (got %r)" % gain)
    if (exp == -1 and gain is not None and gain >= 0) or (gain == -1 and exp is not None and exp >= 0):
        raise CaptureError("--exposure and --gain cannot mix auto (-1) with a manual value (ZED shares AEC/AGC)")
    wb = getattr(args, "whitebalance", None)
    if wb is not None and not (wb == -1 or 2800 <= wb <= 6500):
        raise CaptureError("--whitebalance must be -1 (auto) or 2800..6500 K (got %r)" % wb)
    parse_matte(args.matte)
    parse_pivot(args.pivot)
    parse_serials(args.serials)


def _run(args, sl, poll) -> int:
    _check_args(args)
    matte = parse_matte(args.matte)
    pivot = parse_pivot(args.pivot)
    depth_mode = enum_member(sl.DEPTH_MODE, args.depth_mode, "depth mode")
    if _name(depth_mode) in NO_DEPTH_MODES:
        raise CaptureError("--depth-mode %s computes no depth; a take needs depth (try NEURAL, "
                           "NEURAL_LIGHT for speed or NEURAL_PLUS for quality)" % _name(depth_mode))
    resolution = enum_member(sl.RESOLUTION, args.resolution, "resolution")
    svos = parse_svos(args.svo)
    if svos:
        multi = len(svos) > 1
        serials = None
    else:
        serials = parse_serials(args.serials)
        if serials == "all":
            # verified: static Camera.get_device_list() -> list[DeviceProperties] with .serial_number (sl.pyx)
            serials = [int(d.serial_number) for d in sl.Camera.get_device_list()]
            if not serials:
                raise CaptureError("no ZED camera detected\n" + OPEN_HINTS)
            _log("cameras found: %s" % ", ".join(str(s) for s in serials))
        serials = serials or [None]
        multi = len(serials) > 1
    if multi and not args.calib:
        raise CaptureError(MULTI_NEEDS_CALIB)
    calib = load_calibration(sl, args.calib) if args.calib else None
    if not args.replay_buffer and (Path(args.out) / META_NAME).exists() and not args.force:
        raise CaptureError("%s already holds a take; pass --force to overwrite or choose another --out" % args.out)

    units: List[_Unit] = []
    grab_executor: Optional[ThreadPoolExecutor] = None
    multi_svo = bool(svos and len(svos) > 1)
    stream_save = bool(getattr(args, "stream_save", False))
    try:
        if svos:
            for i, svo_path in enumerate(svos):
                units.append(_open_unit(sl, i, None, args, depth_mode, resolution, calib, multi, svo_path=svo_path))
        else:
            for i, s in enumerate(serials):
                units.append(_open_unit(sl, i, s, args, depth_mode, resolution, calib, multi))
        runtime = sl.RuntimeParameters()
        runtime.confidence_threshold = int(args.confidence)
        # 3D outputs (incl. body keypoints) in each camera's own frame. verified: BodyData.keypoint
        # is "defined in InitParameters.coordinate_units and expressed in
        # RuntimeParameters.measure3D_reference_frame"; undetected keypoints are non-finite (sl.pyx)
        runtime.measure3D_reference_frame = sl.REFERENCE_FRAME.CAMERA
        body_info = None
        body_cams_mode = getattr(args, "body_cameras", "cam0")
        if args.body != "none":
            target_units = units if (multi and body_cams_mode == "all") else units[:1]
            for u in target_units:
                body_info = _enable_body(sl, u, args)
        if multi:
            grab_executor = ThreadPoolExecutor(max_workers=len(units), thread_name_prefix="bt-grab")
            # Multi-cam stream consistency guard (mixed USB 2.0 fallback / mismatched FPS or resolution)
            fps_set = {round(float(u.fps), 2) for u in units}
            res_set = {(u.cam.width, u.cam.height) for u in units}
            mixed_stream = len(fps_set) > 1 or len(res_set) > 1
            if mixed_stream:
                summary = ", ".join(
                    "%s(%s): %dx%d@%.0ffps" % (u.cam.id, u.cam.serial, u.cam.width, u.cam.height, u.fps)
                    for u in units
                )
                _log("warning: multi-cam resolution/FPS mismatch (%s); capping take fps to %.0f"
                     % (summary, min(u.fps for u in units)))
                if any(u.usb2_fallback for u in units) and not all(u.usb2_fallback for u in units):
                    _log("warning: only some cameras fell back to USB 2.0 VGA@15 - check USB 3.0 cables/controllers")
        else:
            mixed_stream = False
        sdk = getattr(sl.Camera, "get_sdk_version", None)  # verified: static, returns str (sl.pyx)
        used_fb = any(u.usb2_fallback for u in units)
        all_fb = all(u.usb2_fallback for u in units)
        if svos:
            res_label = "svo"
        elif mixed_stream:
            res_label = "MIXED"
        elif all_fb:
            res_label = "VGA"
        else:
            res_label = args.resolution
        extra = {
            "sdk": str(sdk()) if callable(sdk) else None,
            "resolution": res_label,
            "depth_mode": _name(depth_mode),
            "depth_range_m": [float(args.min_depth), float(args.max_depth)],
            "confidence_threshold": int(args.confidence),
            "serials": [u.cam.serial for u in units],
            "svo": (svos[0] if len(svos) == 1 else list(svos)) if svos else None,
            "start_frame": int(args.start_frame),
            "record_svo": str(args.record_svo) if args.record_svo else None,
            "matte": args.matte,
            "sync": SYNC_NOTE if multi else None,
        }
        if used_fb:
            extra["usb2_fallback"] = True
        if multi:
            extra["parallel_grab"] = True
            extra["camera_fps"] = [round(float(u.fps), 2) for u in units]
            if mixed_stream:
                extra["mixed_stream_config"] = True
                extra["camera_resolutions"] = ["%dx%d" % (u.cam.width, u.cam.height) for u in units]
            if args.body != "none" and body_cams_mode == "all":
                extra["body_fusion"] = True
        requested_settings = any(
            getattr(args, k, None) is not None for k in ("exposure", "gain", "whitebalance")
        )
        if svos and requested_settings:
            _log("warning: --exposure/--gain/--whitebalance only apply to live cameras and are ignored for --svo")
        elif not svos:
            applied_merged: Dict[str, int] = {}
            for u in units:
                applied_merged.update(u.applied_settings)
            if applied_merged:
                extra["camera_settings"] = applied_merged
        if stream_save:
            extra["stream_save"] = True
        if getattr(args,"concert_callback",None):
            return args.concert_callback(sl,units,runtime,grab_executor)
        if args.replay_buffer:
            return _run_replay(sl, args, units, runtime, matte, pivot, body_info, extra, poll,
                               executor=grab_executor, multi_svo=multi_svo)
        if stream_save:
            return _run_stream_capture(sl, args, units, runtime, matte, pivot, body_info, extra,
                                       executor=grab_executor, multi_svo=multi_svo)
        return _run_capture(sl, args, units, runtime, matte, pivot, body_info, extra,
                            executor=grab_executor, multi_svo=multi_svo)
    finally:
        if grab_executor is not None:
            grab_executor.shutdown(wait=True)
        for u in units:
            u.close()


# ---------------------------------------------------------------------- CLI
def register(subparsers) -> None:
    p = subparsers.add_parser("capture", help="record a take from ZED 2i camera(s) or an SVO file",
                              description=__doc__.split("\n\n")[0])
    p.add_argument("--out", required=True, help="take folder (with --replay-buffer: parent folder of saved takes)")
    src = p.add_argument_group("source")
    src.add_argument("--serials", default=None, help="comma-separated camera serials, or 'all' (default: first camera)")
    src.add_argument("--svo", default=None,
                     help=".svo/.svo2 file(s) to play back instead of a live camera (comma-separated for multi-camera)")
    src.add_argument("--start-frame", type=int, default=0, help="first SVO frame")
    src.add_argument("--calib", default=None, help="ZED360 fusion configuration JSON (required for several cameras)")
    cam = p.add_argument_group("camera")
    cam.add_argument("--resolution", choices=RESOLUTIONS, default="HD720")
    cam.add_argument("--fps", type=int, default=30)
    cam.add_argument("--depth-mode", default="NEURAL",
                     help="sl.DEPTH_MODE name: NEURAL_LIGHT, NEURAL (default), NEURAL_PLUS, ... (5.x)")
    cam.add_argument("--min-depth", type=float, default=0.3, help="metres")
    cam.add_argument("--max-depth", type=float, default=10.0, help="metres")
    cam.add_argument("--confidence", type=int, default=95, help="RuntimeParameters.confidence_threshold (1-100)")
    cam.add_argument("--usb2-fallback", action="store_true",
                     help="if live HD720+ fails with CAMERA_FAILED_TO_SETUP (USB 2.0 cable/port), retry VGA @ 15fps")
    cam.add_argument("--exposure", type=int, default=None,
                     help="lock camera exposure 0..100 (-1 = auto) across all cameras to prevent color seams")
    cam.add_argument("--gain", type=int, default=None,
                     help="lock camera gain 0..100 (-1 = auto) across all cameras")
    cam.add_argument("--whitebalance", type=int, default=None,
                     help="lock white balance 2800..6500 K (-1 = auto) across all cameras")
    length = p.add_mutually_exclusive_group()
    length.add_argument("--frames", type=int, default=None, help="frames to capture (0 = until Ctrl+C / end of SVO)")
    length.add_argument("--seconds", type=float, default=None, help="seconds to capture (default %.0f)" % DEFAULT_SECONDS)
    p.add_argument("--record-svo", default=None, metavar="PATH", help="also record an H264 SVO while capturing")
    p.add_argument("--live-monitor", action="store_true", help="emit operator preview with --replay-buffer")
    p.add_argument("--replay-buffer", type=float, default=None, metavar="SECONDS",
                   help="instant replay: keep the last SECONDS in RAM, Enter saves them as a new take")
    p.add_argument("--stream-save", action="store_true",
                   help="encode and write frames to disk while capturing (bounded RAM for long captures)")
    p.add_argument("--workers", type=int, default=None,
                   help="PNG encoder worker threads (default: scales with CPU cores up to 16)")
    p.add_argument("--max-skew-ms", type=float, default=None,
                   help="multi-cam sync skew warning threshold in ms (e.g. 20)")
    p.add_argument("--drop-skewed", action="store_true",
                   help="with --max-skew-ms: drop ticks exceeding the threshold and re-grab")
    p.add_argument("--body", choices=BODY_FORMATS, default="none", help="ZED body tracking format")
    p.add_argument("--body-cameras", choices=("cam0", "all"), default="cam0",
                   help="multi-cam body tracking: cam0 (default) or all (3D confidence-weighted fusion)")
    p.add_argument("--body-model", choices=BODY_MODELS, default="FAST", help="HUMAN_BODY_<model>")
    p.add_argument("--matte", default="auto",
                   help="auto | auto-fixed | none | near,far | world:r[,ymin,ymax] (3D cylinder around pivot)")
    p.add_argument("--pivot", default="auto", help="auto | x,y,z orbit pivot in world metres")
    p.add_argument("--force", action="store_true", help="overwrite an existing take in --out")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    try:
        _check_args(args)  # cheap checks before touching the SDK
    except CaptureError as exc:
        _err(str(exc))
        return 2
    sl = import_pyzed()
    if sl is None:
        return 3
    return run(args, sl)
