# zed-bullet-time — design contract

Prototype of an "RT 360"-style replay (Alibaba's Real-Time 360° Replay at Barclays
Center: 64 cameras ring the arena, AI stitches a free-viewpoint replay in 15–20 s)
scaled down to **one ZED 2i** (and optionally a few more), **ComfyUI** and **Unreal Engine**.

What one ZED 2i can and cannot do (agreed in the planning conversation):

| Approach | Coverage | Real pixels? | Where in this repo |
|---|---|---|---|
| ① Depth "mini rotation": freeze a frame, orbit a virtual camera around the RGB-D point cloud | ±20–30° (sweep) | yes | `geometry`, `timeline`, web viewer, Unreal |
| ② Skeleton replay: ZED body tracking (BODY_18/34/38) shown as a 3D skeleton | 360° | no (avatar) | `capture_zed --body`, `bodies/`, viewer, Unreal |
| ③ Generative fill: AI paints the disoccluded holes / hallucinates the far side | 360° (guessed) | partly | `comfy_stage` (inpaint, SV3D) |
| ④ More ZED 2i units on a ring (ZED360 calibration) → real fused 360° | 360° | yes | multi-camera takes everywhere |

ZED 2i facts that shape defaults: HD720 @ 30/60 fps, HD1080 @ 30, HD2K @ 15; depth 0.3–20 m
(2.1 mm lens); rolling shutter; ZED SDK needs an NVIDIA GPU (CUDA).

## Pipeline

```
ZED 2i (live / SVO2) ──capture──▶ take/ (RGB + depth + mask + bodies, take.json)
   or `bt mock` (synthetic)           │
                                      ├──export-web────▶ take/web/      ──▶ viewer/index.html (WebGL2)
                                      ├──comfy inpaint─▶ take/bullet/inpaint/ (novel views, holes AI-filled)
                                      ├──comfy sv3d────▶ take/bullet/sv3d/    (21-view generative orbit)
                                      └──export-unreal─▶ take/unreal/ (glTF per frame + manifest)
                                                              └──▶ unreal/import_bullet_time.py (Level Sequence)
```

## Conventions (non-negotiable — every module uses these)

* **Units**: metres in all Python/JSON data. Unreal export converts to centimetres.
* **Camera frame**: OpenCV — x right, y down, z forward.
* **World frame**: right-handed, **Y up**. For a single camera, world = cam0's OpenGL frame
  (`world_from_cam0 = CV_TO_GL = diag(1,-1,-1,1)`: cam0 at the origin looking down −Z).
* **Pose**: 4x4 `world_from_cam` (maps camera-frame points to world), stored row-major as
  nested lists in JSON.
* **Depth**: Z along the optical axis (ZED `MEASURE.DEPTH`), metres in memory, uint16
  millimetres on disk (`value * depth_scale_mm`), 0 = invalid.
* **Pixels**: (u, v) = (column, row), integer = pixel centre. Rescaled intrinsics use
  `CameraInfo.scaled()` (pixel-centre convention).
* **Orbit**: azimuth 0 = +Z side of the pivot, increasing towards +X; elevation positive up.
  See `geometry.orbit_eye / orbit_params / orbit_from_reference`.
* **glTF** is RH, Y-up, metres → world coordinates go into glTF **unchanged**.
* **Unreal** is LH, Z-up, cm. Mapping world→UE must match what UE's glTF importer does to
  glTF vertex data; it is defined in exactly one place (`export_unreal`) and recorded in the
  Unreal manifest.

## Shared core (already written & tested — do not change without reporting it)

* `bt/bundle.py` — `Take`, `CameraInfo`; take layout `take.json`, `camN/%06d_{rgb,depth,mask}.png`,
  `bodies/%06d.json` (world-space keypoints, `null` = missing), `extra.body = {format, bones, names}`.
* `bt/geometry.py` — `unproject_depth`, `project_points`, `transform_points`, `invert_pose`,
  `look_at`, `orbit_*`, `take_point_cloud`, `render_points` (z-buffer splatting),
  `filter_depth_edges`, `mesh_from_depth` (glTF UVs, CCW front faces toward the camera), `subject_pivot`.
* `bt/timeline.py` — `bullet_time_plan(frame_count, freeze_frame, mode="orbit"|"sweep", orbit_deg,
  orbit_frames, fps, orbit_seconds, pitch_deg)` → list of `Shot(t, capture_frame, yaw_deg, pitch_deg,
  phase)`. Camera at shot s = `orbit_from_reference(cam0.pose, take.pivot, s.yaw_deg, s.pitch_deg)`.
  Defaults: single camera → `sweep` ±30°; multi-camera → `orbit` 360°.
* `bt/matte.py` — depth-band matte (`depth_band_matte`, `auto_band`, `bbox`, `dilate`, `erode`).
* `bt/mock_capture.py` — synthetic takes (`python -m bt mock --out captures/demo [--cameras 4]`),
  including a synthetic skeleton (`MOCK_16`).
* `bt/__main__.py` — CLI. Each stage module exposes `register(subparsers)` (adds a sub-command,
  `set_defaults(func=main)`) and `main(args) -> int`. Missing modules are skipped.

## Rules for every module

* Python **3.8+ compatible** (ZED SDK wheels lag CPython): `from __future__ import annotations`,
  no `match`, no runtime `X | Y` types, no walrus-only tricks needed.
* Dependencies: **numpy + Pillow + stdlib only** (urllib for HTTP). No OpenCV/Open3D/scipy/requests.
  `pyzed` is imported lazily inside `capture_zed` only; `unreal` only inside the UE script.
* Tests in `tests/test_<module>.py`, run with `PYTHONPATH=.deps python -m pytest tests/test_<module>.py`.
* Demo data: `captures/demo` (1 camera, 60 frames, 640x360) and `captures/ring4` (4 cameras).
* Errors a user can hit (no server, missing model, missing SDK, no CUDA) must print a clear,
  actionable message, not a traceback.
