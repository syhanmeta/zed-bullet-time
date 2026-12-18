"""Capture bundle ("take") format shared by every stage of the pipeline.

Layout on disk::

    <take>/
      take.json                 metadata (cameras, intrinsics, poses, fps, pivot)
      cam0/000000_rgb.png       8-bit RGB  (ZED left rectified image)
      cam0/000000_depth.png     16-bit gray, depth along the optical axis,
                                value * depth_scale_mm = millimetres, 0 = invalid
      cam0/000000_mask.png      optional 8-bit subject matte (255 = subject)
      cam1/...                  additional ZED units (multi-camera rigs)

Conventions (see DESIGN.md):
  * camera frame  = OpenCV: x right, y down, z forward, metres
  * world frame   = right-handed, Y up, metres
  * pose          = 4x4 ``world_from_cam`` (maps camera-frame points to world)
  * all cameras share frame indices 0..frame_count-1 (one index per grab tick)

Only numpy and Pillow are required. Kept compatible with Python 3.8+ because
the ZED SDK Python wheels lag behind the newest CPython releases.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

FORMAT = "zed-bullet-time/1"
META_NAME = "take.json"


@dataclass
class CameraInfo:
    """Pinhole intrinsics + extrinsic pose of one (left) ZED image stream."""

    id: str
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    world_from_cam: List[List[float]] = field(
        default_factory=lambda: np.eye(4).tolist()
    )
    serial: Optional[int] = None
    model: str = "ZED2i"

    @property
    def K(self) -> np.ndarray:
        return np.array(
            [[self.fx, 0.0, self.cx], [0.0, self.fy, self.cy], [0.0, 0.0, 1.0]]
        )

    @property
    def pose(self) -> np.ndarray:
        """4x4 world_from_cam as float64 array."""
        return np.asarray(self.world_from_cam, dtype=np.float64).reshape(4, 4)

    @property
    def position(self) -> np.ndarray:
        return self.pose[:3, 3].copy()

    def scaled(self, width: int, height: int) -> "CameraInfo":
        """Intrinsics for the same camera resampled to ``width`` x ``height``.

        Uses the pixel-centre convention: u' + 0.5 = (u + 0.5) * s.
        """
        sx = width / float(self.width)
        sy = height / float(self.height)
        return CameraInfo(
            id=self.id,
            width=int(width),
            height=int(height),
            fx=self.fx * sx,
            fy=self.fy * sy,
            cx=(self.cx + 0.5) * sx - 0.5,
            cy=(self.cy + 0.5) * sy - 0.5,
            world_from_cam=[list(map(float, r)) for r in self.pose],
            serial=self.serial,
            model=self.model,
        )

    def to_json(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "model": self.model,
            "serial": self.serial,
            "width": int(self.width),
            "height": int(self.height),
            "fx": float(self.fx),
            "fy": float(self.fy),
            "cx": float(self.cx),
            "cy": float(self.cy),
            "world_from_cam": [[float(v) for v in row] for row in self.pose],
        }

    @classmethod
    def from_json(cls, d: Dict[str, Any]) -> "CameraInfo":
        pose = np.asarray(d.get("world_from_cam", np.eye(4)), dtype=np.float64)
        return cls(
            id=str(d["id"]),
            width=int(d["width"]),
            height=int(d["height"]),
            fx=float(d["fx"]),
            fy=float(d["fy"]),
            cx=float(d["cx"]),
            cy=float(d["cy"]),
            world_from_cam=pose.reshape(4, 4).tolist(),
            serial=d.get("serial"),
            model=d.get("model", "ZED2i"),
        )


@dataclass
class Take:
    """A captured (or synthetic) multi-frame, multi-camera RGB-D sequence."""

    root: Path
    name: str
    source: str  # "zed2i" | "svo" | "mock"
    fps: float
    cameras: List[CameraInfo]
    frame_count: int = 0
    timestamps_ms: List[float] = field(default_factory=list)
    pivot: List[float] = field(default_factory=lambda: [0.0, 0.0, -2.0])
    depth_scale_mm: float = 1.0
    world_up: List[float] = field(default_factory=lambda: [0.0, 1.0, 0.0])
    extra: Dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ paths
    def frame_path(self, cam_id: str, index: int, kind: str) -> Path:
        """kind in {"rgb", "depth", "mask"}."""
        return Path(self.root) / cam_id / ("%06d_%s.png" % (int(index), kind))

    @property
    def meta_path(self) -> Path:
        return Path(self.root) / META_NAME

    def camera(self, cam_id: str) -> CameraInfo:
        for c in self.cameras:
            if c.id == cam_id:
                return c
        raise KeyError("unknown camera id %r" % cam_id)

    @property
    def pivot_array(self) -> np.ndarray:
        return np.asarray(self.pivot, dtype=np.float64)

    # --------------------------------------------------------------- metadata
    def to_json(self) -> Dict[str, Any]:
        return {
            "format": FORMAT,
            "name": self.name,
            "source": self.source,
            "fps": float(self.fps),
            "frame_count": int(self.frame_count),
            "timestamps_ms": [float(t) for t in self.timestamps_ms],
            "pivot": [float(v) for v in self.pivot],
            "world_up": [float(v) for v in self.world_up],
            "depth_scale_mm": float(self.depth_scale_mm),
            "cameras": [c.to_json() for c in self.cameras],
            "extra": self.extra,
        }

    def save_meta(self) -> Path:
        Path(self.root).mkdir(parents=True, exist_ok=True)
        tmp = self.meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")
        tmp.replace(self.meta_path)
        return self.meta_path

    @classmethod
    def create(
        cls,
        root,
        name: str,
        source: str,
        fps: float,
        cameras: List[CameraInfo],
        pivot=None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> "Take":
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        for c in cameras:
            (root / c.id).mkdir(parents=True, exist_ok=True)
        take = cls(
            root=root,
            name=name,
            source=source,
            fps=float(fps),
            cameras=list(cameras),
            pivot=list(pivot) if pivot is not None else [0.0, 0.0, -2.0],
            extra=dict(extra or {}),
        )
        take.save_meta()
        return take

    @classmethod
    def load(cls, root) -> "Take":
        root = Path(root)
        meta_file = root / META_NAME if root.is_dir() else root
        root = meta_file.parent
        d = json.loads(meta_file.read_text(encoding="utf-8"))
        fmt = d.get("format", "")
        if not str(fmt).startswith("zed-bullet-time/"):
            raise ValueError("%s is not a zed-bullet-time take (format=%r)" % (meta_file, fmt))
        return cls(
            root=root,
            name=d.get("name", root.name),
            source=d.get("source", "unknown"),
            fps=float(d.get("fps", 30.0)),
            cameras=[CameraInfo.from_json(c) for c in d["cameras"]],
            frame_count=int(d.get("frame_count", 0)),
            timestamps_ms=[float(t) for t in d.get("timestamps_ms", [])],
            pivot=[float(v) for v in d.get("pivot", [0.0, 0.0, -2.0])],
            depth_scale_mm=float(d.get("depth_scale_mm", 1.0)),
            world_up=[float(v) for v in d.get("world_up", [0.0, 1.0, 0.0])],
            extra=d.get("extra", {}) or {},
        )

    # ----------------------------------------------------------------- frames
    def write_frame(
        self,
        cam_id: str,
        index: int,
        rgb: np.ndarray,
        depth_m: np.ndarray,
        mask: Optional[np.ndarray] = None,
        timestamp_ms: Optional[float] = None,
    ) -> None:
        """Store one RGB-D frame. ``depth_m`` is float metres; NaN/inf/<=0 = invalid.

        Updates frame_count / timestamps in memory; call ``save_meta()`` when done
        (or periodically) to persist them.
        """
        cam = self.camera(cam_id)
        rgb = np.asarray(rgb)
        if rgb.ndim != 3 or rgb.shape[2] < 3:
            raise ValueError("rgb must be HxWx3 (got %r)" % (rgb.shape,))
        rgb = rgb[:, :, :3]
        if rgb.dtype != np.uint8:
            rgb = np.clip(rgb, 0, 255).astype(np.uint8)
        if rgb.shape[:2] != (cam.height, cam.width):
            raise ValueError(
                "rgb %r does not match camera %s %dx%d"
                % (rgb.shape, cam_id, cam.width, cam.height)
            )
        depth_u16 = encode_depth(depth_m, self.depth_scale_mm)
        if depth_u16.shape != (cam.height, cam.width):
            raise ValueError("depth %r does not match camera" % (depth_u16.shape,))
        out_dir = Path(self.root) / cam_id
        out_dir.mkdir(parents=True, exist_ok=True)
        Image.fromarray(rgb, "RGB").save(self.frame_path(cam_id, index, "rgb"), compress_level=1)
        save_u16_png(self.frame_path(cam_id, index, "depth"), depth_u16)
        if mask is not None:
            m = (np.asarray(mask) > 0).astype(np.uint8) * 255
            Image.fromarray(m, "L").save(self.frame_path(cam_id, index, "mask"))
        if index + 1 > self.frame_count:
            self.frame_count = int(index) + 1
        if timestamp_ms is not None:
            while len(self.timestamps_ms) <= index:
                self.timestamps_ms.append(float("nan"))
            if not np.isfinite(self.timestamps_ms[index]):
                self.timestamps_ms[index] = float(timestamp_ms)

    def read_rgb(self, cam_id: str, index: int) -> np.ndarray:
        with Image.open(self.frame_path(cam_id, index, "rgb")) as im:
            return np.asarray(im.convert("RGB"), dtype=np.uint8).copy()

    def read_depth_m(self, cam_id: str, index: int) -> np.ndarray:
        """float32 metres, 0.0 where invalid."""
        raw = load_u16_png(self.frame_path(cam_id, index, "depth"))
        return decode_depth(raw, self.depth_scale_mm)

    def read_mask(self, cam_id: str, index: int) -> Optional[np.ndarray]:
        p = self.frame_path(cam_id, index, "mask")
        if not p.exists():
            return None
        with Image.open(p) as im:
            return np.asarray(im.convert("L")) > 127

    def write_mask(self, cam_id: str, index: int, mask: np.ndarray) -> None:
        m = (np.asarray(mask) > 0).astype(np.uint8) * 255
        Image.fromarray(m, "L").save(self.frame_path(cam_id, index, "mask"))

    # ----------------------------------------------------------------- bodies
    # Optional skeleton layer (ZED SDK body tracking, or the mock's synthetic one).
    #   <take>/bodies/000000.json = [{"id": 0, "keypoints": [[x,y,z] | null, ...],
    #                                 "confidence": [0..100, ...]}, ...]
    # keypoints are WORLD metres (already transformed by the camera pose);
    # take.json extra.body = {"format": "BODY_38", "bones": [[a,b],...], "names": [...]}
    def bodies_path(self, index: int) -> Path:
        return Path(self.root) / "bodies" / ("%06d.json" % int(index))

    @property
    def body_info(self) -> Optional[Dict[str, Any]]:
        return (self.extra or {}).get("body")

    def set_body_info(self, fmt: str, bones, names=None) -> None:
        self.extra = dict(self.extra or {})
        self.extra["body"] = {
            "format": str(fmt),
            "bones": [[int(a), int(b)] for a, b in bones],
            "names": list(names) if names is not None else None,
        }

    def write_bodies(self, index: int, bodies: List[Dict[str, Any]]) -> None:
        clean = []
        for b in bodies:
            kps = []
            for kp in b.get("keypoints", []):
                if kp is None or not np.all(np.isfinite(np.asarray(kp, dtype=np.float64))):
                    kps.append(None)
                else:
                    kps.append([round(float(v), 5) for v in kp])
            conf = [None if (c is None or not np.isfinite(c)) else round(float(c), 2)
                    for c in b.get("confidence", [])]
            clean.append({"id": int(b.get("id", len(clean))), "keypoints": kps, "confidence": conf})
        p = self.bodies_path(index)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(clean), encoding="utf-8")

    def read_bodies(self, index: int) -> List[Dict[str, Any]]:
        p = self.bodies_path(index)
        if not p.exists():
            return []
        return json.loads(p.read_text(encoding="utf-8"))

    def frame_time_s(self, index: int) -> float:
        if index < len(self.timestamps_ms) and np.isfinite(self.timestamps_ms[index]):
            t0 = self.timestamps_ms[0] if np.isfinite(self.timestamps_ms[0]) else 0.0
            return (self.timestamps_ms[index] - t0) / 1000.0
        return index / float(self.fps or 30.0)


# ---------------------------------------------------------------- depth codec
def encode_depth(depth_m: np.ndarray, depth_scale_mm: float = 1.0) -> np.ndarray:
    d = np.asarray(depth_m, dtype=np.float64)
    valid = np.isfinite(d) & (d > 0)
    q = np.zeros(d.shape, dtype=np.float64)
    q[valid] = np.round(d[valid] * 1000.0 / depth_scale_mm)
    q = np.clip(q, 0, 65535)
    return q.astype(np.uint16)


def decode_depth(raw: np.ndarray, depth_scale_mm: float = 1.0) -> np.ndarray:
    return (np.asarray(raw, dtype=np.float32) * np.float32(depth_scale_mm / 1000.0)).astype(np.float32)


def save_u16_png(path, arr: np.ndarray) -> None:
    arr = np.ascontiguousarray(arr, dtype=np.uint16)
    Image.fromarray(arr).save(path)  # Pillow writes mode I;16 as 16-bit PNG


def load_u16_png(path) -> np.ndarray:
    with Image.open(path) as im:
        a = np.asarray(im)
    if a.ndim == 3:  # defensive: someone saved it as RGB
        a = a[:, :, 0]
    return a.astype(np.uint16)
