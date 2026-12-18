"""Bullet-time timeline ("plan").

A plan is a list of output frames. Each says which *capture* frame to show and
where the virtual camera is, expressed as a yaw/pitch offset around the pivot
relative to a reference camera (normally cam0). The same plan drives the
browser viewer, the ComfyUI novel-view stage and the Unreal Level Sequence, so
all three show the same shot.

    pre    : normal playback up to the freeze frame, camera at the reference pose
    freeze : time stops on ``freeze_frame`` while the camera orbits
    post   : playback resumes from the orbit's end pose
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import List, Optional

MODES = ("orbit", "sweep")


@dataclass
class Shot:
    t: int  # output frame index (at the plan's fps)
    capture_frame: int
    yaw_deg: float  # orbit offset around world +Y through the pivot
    pitch_deg: float  # elevation offset
    phase: str  # "pre" | "freeze" | "post"

    def to_json(self) -> dict:
        d = asdict(self)
        d["yaw_deg"] = round(float(d["yaw_deg"]), 4)
        d["pitch_deg"] = round(float(d["pitch_deg"]), 4)
        return d


def default_mode(camera_count: int) -> str:
    """Single ZED 2i -> "sweep" (RGB-D only covers about +-30 deg); a ring -> "orbit"."""
    return "sweep" if int(camera_count) <= 1 else "orbit"


def default_orbit_deg(mode: str) -> float:
    """360 for "orbit", 30 for "sweep" (the one place this default lives)."""
    return 360.0 if mode == "orbit" else 30.0


def ease_in_out(x: float) -> float:
    """Cosine ease, 0->0, 1->1, zero velocity at both ends."""
    x = min(1.0, max(0.0, x))
    return 0.5 - 0.5 * math.cos(math.pi * x)


def bullet_time_plan(
    frame_count: int,
    freeze_frame: Optional[int] = None,
    mode: str = "orbit",
    orbit_deg: Optional[float] = None,
    orbit_frames: Optional[int] = None,
    fps: float = 30.0,
    orbit_seconds: float = 3.0,
    pitch_deg: float = 0.0,
    include_pre: bool = True,
    include_post: bool = True,
) -> List[Shot]:
    """Build the classic "play -> freeze + orbit -> play" bullet-time plan.

    mode="orbit": yaw eases 0 -> orbit_deg (default 360; use with multi-camera rigs)
    mode="sweep": yaw swings 0 -> +orbit_deg -> 0 -> -orbit_deg -> 0
                  (default 30; suits a single ZED 2i, whose RGB-D only covers
                  roughly +-30..45 degrees before disocclusion holes dominate)
    pitch_deg   : extra elevation that rises and returns during the freeze
    """
    if frame_count <= 0:
        raise ValueError("frame_count must be > 0")
    if mode not in MODES:
        raise ValueError("mode must be one of %s" % (MODES,))
    if freeze_frame is None:
        freeze_frame = frame_count // 2
    freeze_frame = int(min(max(0, freeze_frame), frame_count - 1))
    if orbit_deg is None:
        orbit_deg = default_orbit_deg(mode)
    if orbit_frames is None:
        orbit_frames = int(round(orbit_seconds * fps))
    orbit_frames = max(2, int(orbit_frames))

    plan: List[Shot] = []

    def add(capture_frame: int, yaw: float, pitch: float, phase: str) -> None:
        plan.append(Shot(len(plan), int(capture_frame), float(yaw), float(pitch), phase))

    if include_pre:
        for f in range(0, freeze_frame):
            add(f, 0.0, 0.0, "pre")

    end_yaw = 0.0
    for k in range(orbit_frames):
        s = k / float(orbit_frames - 1)
        if mode == "orbit":
            yaw = orbit_deg * ease_in_out(s)
        else:
            yaw = orbit_deg * math.sin(2.0 * math.pi * ease_in_out(s))
        pitch = pitch_deg * math.sin(math.pi * s)
        add(freeze_frame, yaw, pitch, "freeze")
        end_yaw = yaw
    if mode == "sweep":
        end_yaw = 0.0
    # A full turn ends where it started; keep post-roll at the canonical angle.
    if abs(round(end_yaw / 360.0) * 360.0 - end_yaw) < 1e-6:
        end_yaw = 0.0

    if include_post:
        for f in range(freeze_frame + 1, frame_count):
            add(f, end_yaw, 0.0, "post")
    return plan


def plan_to_json(plan: List[Shot]) -> List[dict]:
    return [s.to_json() for s in plan]


def freeze_shots(plan: List[Shot]) -> List[Shot]:
    return [s for s in plan if s.phase == "freeze"]
