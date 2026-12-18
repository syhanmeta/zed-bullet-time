"""Environment and hardware diagnostic CLI: ``python -m bt doctor [--server URL] [--calib JSON] [--json]``.

Inspects the local PC (Python packages, NVIDIA GPU VRAM, ZED SDK + connected ZED cameras +
per-camera USB 3.x/2.0 link & xHCI host-controller topology, optional ZED360 calibration
serial/coverage audit, ComfyUI server & ready backends, Unreal Engine, FFmpeg) and prints
concrete, ready-to-run commands matched to this machine's capabilities.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .bundle import CameraInfo
from .comfy_client import DEFAULT_URL, ComfyClient, ComfyError
from .comfy_stage import _backend_ready, assign_multiview_slots
from .comfy_workflows import (DEFAULT_FLUX_CLIP1, DEFAULT_FLUX_CLIP2, DEFAULT_FLUX_UNET,
                              DEFAULT_FLUX_VAE, DEFAULT_LAMA_MODEL, DEFAULT_SD15_CKPT, sv3d_workflow)

# Stereolabs ZED 2i USB vendor ID and internal USB 2.0 fallback hub ID (SMSC USB2512B).
ZED_USB_VID = "VID_2B03"
ZED_USB2_FALLBACK_HUB = "VID_0424&PID_2512"
MAX_ZED_PER_CONTROLLER = 2  # ~5 Gbps per USB 3.0 xHCI root hub -> >2 ZED 2i risks frame drops
_ZED_SERIAL_RE = re.compile(r"^USB\\VID_2B03&PID_[0-9A-F]+\\(\d+)$", re.IGNORECASE)
_ZED_USB_ROOT_RE = re.compile(r"^USB\\VID_2B03&PID_[0-9A-F]+\\[^\\]+$", re.IGNORECASE)


def _check_python() -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "executable": sys.executable,
        "version": platform.python_version(),
        "packages": {},
    }
    for mod_name, label in (("numpy", "numpy"), ("PIL", "Pillow")):
        try:
            m = __import__(mod_name)
            out["packages"][label] = getattr(m, "__version__", "installed")
        except Exception as exc:
            out["packages"][label] = None
            out.setdefault("errors", []).append("%s: %s" % (label, exc))
    out["ok"] = all(out["packages"].get(k) for k in ("numpy", "Pillow"))
    return out


def _probe_nvidia_smi() -> Optional[List[Dict[str, Any]]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free,driver_version",
             "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, text=True, errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    gpus: List[Dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        try:
            total_mb = float(parts[1])
            free_mb = float(parts[2])
        except ValueError:
            total_mb, free_mb = 0.0, 0.0
        gpus.append({
            "name": parts[0],
            "vram_total_mb": int(round(total_mb)),
            "vram_free_mb": int(round(free_mb)),
            "vram_total_gb": round(total_mb / 1024.0, 1),
            "driver": parts[3],
        })
    return gpus


def parse_pnputil_usb_topology(text: str) -> Optional[Dict[str, Any]]:
    """Parse ``pnputil /enum-devices /connected /relations`` into per-camera USB link & controller info.

    ZED 2i hardware routes its HID/IMU sensor (``PID_F881\\<serial>``) through an internal USB 2.0
    hub (``VID_0424&PID_2512``) even on a healthy 5 Gbps USB 3.0 link, while its UVC stereo video
    root (``PID_F880\\...``) attaches directly to ``USB\\ROOT_HUB30`` on USB 3.0 and drops onto that
    ``VID_0424&PID_2512`` hub *only* during USB 2.0 fallback. We therefore classify a camera as
    USB 2.0 fallback only when a ZED **video** root shares that ``VID_0424&PID_2512`` hub.

    Returns ``None`` if the output does not contain recognisable English ``Instance ID`` / ``Parent``
    headers (e.g. non-English Windows locale), so callers can fall back to PowerShell.
    """
    parent_of: Dict[str, str] = {}
    present_ids: List[str] = []
    cur_id: Optional[str] = None
    saw_instance_hdr = False
    saw_parent_hdr = False

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            cur_id = None
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "instance id":
            saw_instance_hdr = True
            cur_id = v
            if v:
                present_ids.append(v)
        elif k == "parent" and cur_id is not None and v:
            saw_parent_hdr = True
            parent_of[cur_id.upper()] = v

    if not saw_instance_hdr or not saw_parent_hdr:
        return None

    # Separate ZED HID/serial roots (e.g. PID_F881\<serial>) from ZED UVC video roots (e.g. PID_F880\OV0001).
    zed_serial_devs: Dict[int, str] = {}
    zed_video_devs: List[str] = []
    for dev_id in present_ids:
        up = dev_id.upper()
        if ZED_USB_VID not in up or "&MI_" in up:
            continue
        m_ser = _ZED_SERIAL_RE.match(dev_id)
        if m_ser:
            zed_serial_devs[int(m_ser.group(1))] = dev_id
        elif _ZED_USB_ROOT_RE.match(dev_id):
            zed_video_devs.append(dev_id)

    def _trace(dev_id: str) -> Dict[str, Any]:
        cur = dev_id
        usb2_hub: Optional[str] = None
        root_hub: Optional[str] = None
        controller: Optional[str] = None
        seen = set()
        for _ in range(10):
            p = parent_of.get(cur.upper())
            if not p or p.upper() in seen:
                break
            seen.add(p.upper())
            up = p.upper()
            if ZED_USB2_FALLBACK_HUB in up and usb2_hub is None:
                usb2_hub = p
            if up.startswith("USB\\ROOT_HUB") and root_hub is None:
                root_hub = p
            if up.startswith("PCI\\") and controller is None:
                controller = p
                break
            cur = p
        return {
            "usb2_hub": usb2_hub,
            "root_hub": root_hub,
            "controller": controller,
        }

    # Trace ZED UVC video roots first: ONLY a VID_0424&PID_2512 hub parenting a video root is USB 2.0 fallback.
    video_usb2_hubs = set()
    video_controllers: Dict[str, int] = {}
    any_video_usb2 = False
    for dev_id in zed_video_devs:
        tr = _trace(dev_id)
        if tr["usb2_hub"]:
            any_video_usb2 = True
            video_usb2_hubs.add(tr["usb2_hub"].upper())
        host = tr["controller"] or tr["root_hub"]
        if host:
            video_controllers[host] = video_controllers.get(host, 0) + 1

    per_serial: Dict[int, Dict[str, Any]] = {}
    controllers: Dict[str, List[int]] = {}
    for serial in sorted(zed_serial_devs):
        tr = _trace(zed_serial_devs[serial])
        hid_hub_up = tr["usb2_hub"].upper() if tr["usb2_hub"] else None
        is_usb2 = bool(hid_hub_up is not None and hid_hub_up in video_usb2_hubs) if zed_video_devs else False
        per_serial[serial] = {
            "usb2_fallback": is_usb2,
            "usb2_hub": tr["usb2_hub"] if is_usb2 else None,
            "root_hub": tr["root_hub"],
            "controller": tr["controller"],
        }
        host = tr["controller"] or tr["root_hub"]
        if host:
            controllers.setdefault(host, []).append(serial)

    overloaded: List[Dict[str, Any]] = []
    seen_ov = set()
    for ctrl, serials in sorted(controllers.items()):
        if len(serials) > MAX_ZED_PER_CONTROLLER:
            seen_ov.add(ctrl)
            overloaded.append({
                "controller": ctrl,
                "camera_count": len(serials),
                "serials": list(serials),
            })
    for ctrl, cnt in sorted(video_controllers.items()):
        if cnt > MAX_ZED_PER_CONTROLLER and ctrl not in seen_ov:
            overloaded.append({
                "controller": ctrl,
                "camera_count": cnt,
                "serials": list(controllers.get(ctrl, [])),
            })

    usb2_flag: Optional[bool]
    if not zed_video_devs:
        usb2_flag = None
    else:
        usb2_flag = bool(any_video_usb2)

    return {
        "usb2_fallback": usb2_flag,
        "usb2_hub_count": len(video_usb2_hubs),
        "video_device_count": len(zed_video_devs),
        "per_serial": per_serial,
        "controllers": controllers,
        "overloaded_controllers": overloaded,
    }


def _probe_windows_zed_usb2() -> Optional[bool]:
    """Return True if any connected ZED UVC video device sits behind the USB 2.0 fallback hub."""
    if sys.platform != "win32":
        return None
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return None
    # Check ONLY ZED UVC video roots (PID_*0 without &MI_); HID/MCU (PID_*1) always uses USB 2.0.
    cmd = (
        "$vids = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
        "Where-Object { $_.InstanceId -match '^USB\\\\VID_2B03&PID_[0-9A-F]+0\\\\[^\\\\]+$' }); "
        "if ($vids.Count -eq 0) { Write-Output 'NONE'; exit 0 } "
        "$usb2 = $false; "
        "foreach ($v in $vids) { "
        "  $p = (Get-PnpDeviceProperty -InstanceId $v.InstanceId -KeyName 'DEVPKEY_Device_Parent' -ErrorAction SilentlyContinue).Data; "
        "  if ($p -like '*VID_0424&PID_2512*') { $usb2 = $true; break } "
        "} "
        "if ($usb2) { Write-Output 'USB2' } else { Write-Output 'USB3' }"
    )
    try:
        proc = subprocess.run(
            [ps, "-NoProfile", "-Command", cmd],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=6, text=True, errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = (proc.stdout or "").strip().splitlines()
    if not out:
        return None
    tag = out[-1].strip().upper()
    if tag == "USB2":
        return True
    if tag == "USB3":
        return False
    return None


def _probe_windows_zed_usb_topology() -> Optional[Dict[str, Any]]:
    """Inspect Windows USB tree for per-camera USB 2.0 fallback and xHCI host-controller sharing."""
    if sys.platform != "win32":
        return None
    pnputil = shutil.which("pnputil")
    if pnputil:
        try:
            proc = subprocess.run(
                [pnputil, "/enum-devices", "/connected", "/relations"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=6, text=True, errors="replace",
            )
            if proc.returncode == 0 and proc.stdout:
                parsed = parse_pnputil_usb_topology(proc.stdout)
                if parsed is not None:
                    return parsed
        except (OSError, subprocess.SubprocessError):
            pass
    usb2 = _probe_windows_zed_usb2()
    if usb2 is None:
        return None
    return {
        "usb2_fallback": usb2,
        "usb2_hub_count": 1 if usb2 else 0,
        "per_serial": {},
        "controllers": {},
        "overloaded_controllers": [],
    }


def _probe_zed() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "pyzed_installed": False,
        "sdk_version": None,
        "cameras": [],
        "usb2_fallback": None,
        "usb_topology": None,
        "warnings": [],
        "hint": None,
    }
    try:
        import pyzed.sl as sl
    except Exception as exc:
        info["error"] = str(exc)
        info["hint"] = (
            "pyzed is not installed in this Python interpreter. "
            "If you installed it in a dedicated venv (e.g. C:\\Users\\MFC\\venvs\\zed-bt), "
            "run bt doctor / bt capture with that venv's python."
        )
        return info

    info["pyzed_installed"] = True
    try:
        info["sdk_version"] = str(sl.Camera.get_sdk_version())
    except Exception:
        info["sdk_version"] = "unknown"

    try:
        devs = sl.Camera.get_device_list() or []
    except Exception as exc:
        info["error"] = "get_device_list failed: %s" % exc
        devs = []

    for d in devs:
        model = str(getattr(d, "camera_model", "ZED"))
        state = str(getattr(d, "camera_state", "UNKNOWN"))
        serial = int(getattr(d, "serial_number", 0) or 0)
        info["cameras"].append({
            "serial": serial,
            "model": model,
            "state": state,
            "input_type": str(getattr(d, "input_type", "")),
        })

    if info["cameras"]:
        topo = _probe_windows_zed_usb_topology()
        info["usb_topology"] = topo
        usb2 = topo["usb2_fallback"] if topo is not None else None
        info["usb2_fallback"] = usb2
        per_serial = (topo or {}).get("per_serial") or {}
        usb2_serials: List[int] = []
        usb3_serials: List[int] = []
        for c in info["cameras"]:
            tr = per_serial.get(c["serial"])
            if tr is not None:
                c["usb_link"] = "USB 2.0" if tr["usb2_fallback"] else "USB 3.x"
                c["controller"] = tr.get("controller") or tr.get("root_hub")
                if tr["usb2_fallback"]:
                    usb2_serials.append(c["serial"])
                else:
                    usb3_serials.append(c["serial"])
        if usb2_serials and usb3_serials:
            msg = (
                "Mixed USB 2.0 / USB 3.x rig: serial(s) %s fell back to USB 2.0 (VID_0424&PID_2512) "
                "while %s are on USB 3.x. Swap those cables/ports to USB 3.0 so all cameras lock to the same FPS."
                % (", ".join(str(s) for s in usb2_serials), ", ".join(str(s) for s in usb3_serials))
            )
            info["warnings"].append(msg)
            info["hint"] = msg
        elif usb2 is True:
            info["hint"] = (
                "ZED camera is negotiating USB 2.0 (VID_0424&PID_2512 fallback hub): "
                "HD720/HD1080 will fail with CAMERA_FAILED_TO_SETUP. "
                "Use --resolution VGA --fps 15 (or --usb2-fallback), or swap to a USB 3.0 data cable."
            )
        for ov in (topo or {}).get("overloaded_controllers") or []:
            info["warnings"].append(
                "%d ZED cameras (%s) share one USB 3.x controller (%s); "
                "keep <= %d ZED 2i per 5 Gbps xHCI controller (use a PCIe USB 3.x card) to avoid frame drops."
                % (ov["camera_count"], ", ".join(str(s) for s in ov["serials"]),
                   ov["controller"], MAX_ZED_PER_CONTROLLER)
            )
    else:
        info["hint"] = "No ZED camera detected. Connect a ZED 2i to a USB 3.x port, or test with: python -m bt mock --out captures/demo"
    return info


def _parse_vec3(val: Any) -> Optional[Tuple[float, float, float]]:
    if isinstance(val, dict):
        try:
            return float(val["x"]), float(val["y"]), float(val["z"])
        except (KeyError, TypeError, ValueError):
            return None
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        try:
            return float(val[0]), float(val[1]), float(val[2])
        except (TypeError, ValueError):
            return None
    return None


def _rodrigues(rv: Tuple[float, float, float]) -> np.ndarray:
    v = np.asarray(rv, dtype=np.float64)
    th = float(np.linalg.norm(v))
    if not math.isfinite(th) or th < 1e-12:
        return np.eye(3, dtype=np.float64)
    k = v / th
    K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]], dtype=np.float64)
    return np.eye(3, dtype=np.float64) + math.sin(th) * K + (1.0 - math.cos(th)) * (K @ K)


def _estimate_capture_center(positions: np.ndarray, forwards: List[Optional[np.ndarray]]) -> Tuple[np.ndarray, bool]:
    """Estimate capture center via least-squares optical ray intersection, falling back to centroid."""
    centroid = positions.mean(axis=0)
    rays = [(p, d) for p, d in zip(positions, forwards) if d is not None]
    if len(rays) < 2:
        return centroid, False
    A = np.zeros((3, 3), dtype=np.float64)
    b = np.zeros(3, dtype=np.float64)
    I3 = np.eye(3, dtype=np.float64)
    for p, d in rays:
        P = I3 - np.outer(d, d)
        A += P
        b += P @ p
    svals = np.linalg.svd(A, compute_uv=False)
    if float(svals[-1]) <= 1e-3:
        return centroid, False
    center, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    if not np.all(np.isfinite(center)):
        return centroid, False
    depths = [float(np.dot(center - p, d)) for p, d in rays]
    in_front = sum(1 for dep in depths if dep > 0.1)
    if in_front < max(1, (len(rays) + 1) // 2) or min(depths) < -0.5:
        return centroid, False
    if float(np.linalg.norm(center - centroid)) > 50.0:
        return centroid, False
    return center, True


def inspect_zed360_calib(
    calib_path: Any,
    connected_serials: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """Validate a ZED360 calibration JSON without requiring ``pyzed``.

    Parses camera poses (converting ZED360's IMAGE metres to RH-Y-up world metres), estimates
    the capture center via optical-axis intersection (falling back to camera centroid), checks
    rig baselines and 360-degree horizontal angular coverage, assigns Hunyuan3D multi-view
    slots (front/left/back/right), and cross-checks serial numbers against connected cameras.
    """
    p = Path(calib_path)
    out: Dict[str, Any] = {
        "path": str(p),
        "ok": False,
        "camera_count": 0,
        "cameras": [],
        "centroid": None,
        "capture_center": None,
        "rotation_converged": False,
        "min_baseline_m": None,
        "max_baseline_m": None,
        "max_angular_gap_deg": None,
        "ring_coverage_ok": False,
        "multiview_slots": {},
        "missing_serials": [],
        "uncalibrated_serials": [],
        "warnings": [],
    }
    if not p.is_file():
        out["error"] = "calibration file not found: %s" % p
        return out
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        out["error"] = "invalid JSON in calibration file: %s" % exc
        return out
    if not isinstance(raw, dict):
        out["error"] = "calibration JSON root must be an object mapping serial -> config"
        return out

    entries: List[Tuple[int, np.ndarray, Optional[np.ndarray]]] = []
    for k, v in raw.items():
        if not isinstance(v, dict) or "world" not in v:
            continue
        try:
            serial = int(str(k).strip())
        except ValueError:
            continue
        world = v.get("world")
        if not isinstance(world, dict):
            continue
        t = _parse_vec3(world.get("translation"))
        if t is None:
            continue
        # ZED360 stores poses in COORDINATE_SYSTEM.IMAGE (x right, y down, z forward), metres.
        # Converting to bt's RIGHT_HANDED_Y_UP world flips Y and Z: [tx, -ty, -tz].
        pos = np.array([t[0], -t[1], -t[2]], dtype=np.float64)
        if not np.all(np.isfinite(pos)):
            out["warnings"].append("serial %d has non-finite translation" % serial)
            continue
        fwd: Optional[np.ndarray] = None
        rot = _parse_vec3(world.get("rotation"))
        if rot is not None and all(math.isfinite(c) for c in rot):
            R_img = _rodrigues(rot)
            # world_from_cam_cv = diag(1,-1,-1) @ R_img; OpenCV +Z column is the optical forward axis.
            fvec = np.array([R_img[0, 2], -R_img[1, 2], -R_img[2, 2]], dtype=np.float64)
            fn = float(np.linalg.norm(fvec))
            if fn > 1e-6:
                fwd = fvec / fn
        entries.append((serial, pos, fwd))

    entries.sort(key=lambda item: item[0])
    n = len(entries)
    out["camera_count"] = n
    if n == 0:
        out["error"] = "no calibrated cameras with world.translation found in %s" % p
        return out

    positions = np.stack([pos for _, pos, _ in entries], axis=0)
    forwards = [fwd for _, _, fwd in entries]
    centroid = positions.mean(axis=0)
    center, converged = _estimate_capture_center(positions, forwards)
    out["centroid"] = [round(float(v), 4) for v in centroid]
    out["capture_center"] = [round(float(v), 4) for v in center]
    out["rotation_converged"] = bool(converged)

    # Build lightweight CameraInfo stubs to reuse assign_multiview_slots for front/left/back/right.
    stub_cams: List[CameraInfo] = []
    cam_records: List[Dict[str, Any]] = []
    for idx, (serial, pos, _fwd) in enumerate(entries):
        pose = np.eye(4, dtype=np.float64)
        pose[:3, 3] = pos
        cid = "cam%d" % idx
        stub_cams.append(CameraInfo(id=cid, width=1280, height=720,
                                    fx=700.0, fy=700.0, cx=640.0, cy=360.0,
                                    world_from_cam=pose.tolist(), serial=serial))
        rel = pos - center
        radius = float(math.hypot(float(rel[0]), float(rel[2])))
        az = float(math.degrees(math.atan2(float(rel[0]), float(rel[2]))) % 360.0) if radius > 1e-6 else 0.0
        cam_records.append({
            "id": cid,
            "serial": serial,
            "position_m": [round(float(v), 4) for v in pos],
            "radius_m": round(radius, 3),
            "azimuth_deg": round(az, 1),
            "slot": None,
        })

    slot_map = assign_multiview_slots(stub_cams, center, front_cam_id=stub_cams[0].id)
    slot_by_cid = {cam.id: slot for slot, cam in slot_map.items()}
    out["multiview_slots"] = {slot: int(cam.serial) for slot, cam in slot_map.items() if cam.serial is not None}
    for rec in cam_records:
        rec["slot"] = slot_by_cid.get(rec["id"])
    out["cameras"] = cam_records

    # Pairwise baselines & horizontal angular coverage around capture center.
    if n >= 2:
        dists: List[float] = []
        for i in range(n):
            for j in range(i + 1, n):
                dists.append(float(np.linalg.norm(positions[i] - positions[j])))
        out["min_baseline_m"] = round(min(dists), 3)
        out["max_baseline_m"] = round(max(dists), 3)
        if out["min_baseline_m"] < 0.10:
            out["warnings"].append(
                "two cameras are only %.3f m apart (< 0.10 m); check for collapsed or uncalibrated poses"
                % out["min_baseline_m"]
            )

        azs = sorted(rec["azimuth_deg"] for rec in cam_records)
        gaps = [azs[i + 1] - azs[i] for i in range(n - 1)]
        gaps.append(360.0 - azs[-1] + azs[0])
        max_gap = round(float(max(gaps)), 1)
        out["max_angular_gap_deg"] = max_gap
        if n >= 3:
            out["ring_coverage_ok"] = bool(max_gap <= 125.0)
            if max_gap > 125.0:
                out["warnings"].append(
                    "largest horizontal blind spot is %.1f deg (> 125 deg); spread cameras more evenly around the subject"
                    % max_gap
                )
        else:
            out["ring_coverage_ok"] = False
            if converged and max_gap > 220.0:
                out["warnings"].append(
                    "2 cameras are clustered on one side (blind spot %.1f deg); wider spacing improves 3D coverage"
                    % max_gap
                )
    else:
        out["max_angular_gap_deg"] = 360.0
        out["warnings"].append("calibration file only contains 1 camera; multi-camera rigs need >= 2")

    # Cross-check serials when live cameras are connected.
    calib_set = {serial for serial, _, _ in entries}
    live_list = [int(s) for s in (connected_serials or []) if int(s) != 0]
    if live_list:
        live_set = set(live_list)
        missing = sorted(calib_set - live_set)
        uncalib = sorted(live_set - calib_set)
        out["missing_serials"] = missing
        out["uncalibrated_serials"] = uncalib
        if missing:
            out["warnings"].append("calibrated camera(s) not connected: %s" % ", ".join(str(s) for s in missing))
        if uncalib:
            out["warnings"].append("connected camera(s) missing from calibration file: %s"
                                   % ", ".join(str(s) for s in uncalib))

    collapsed = out["min_baseline_m"] is not None and out["min_baseline_m"] < 0.10
    out["ok"] = bool(n >= 1 and not collapsed and not out["missing_serials"] and not out["uncalibrated_serials"])
    return out


def _probe_comfy(server_url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "server": server_url,
        "reachable": False,
        "backends": {},
        "sv3d_ready": False,
        "recommended_backend": None,
    }
    client = ComfyClient(server_url, timeout=3.0, poll_s=0.2)
    try:
        stats = client.system_stats()
    except ComfyError as exc:
        out["error"] = str(exc)
        return out

    out["reachable"] = True
    out["comfyui_version"] = (stats.get("system") or {}).get("comfyui_version")
    for b in ("lama", "sd15", "flux-fill"):
        out["backends"][b] = _backend_ready(
            client, b, None, DEFAULT_FLUX_CLIP1, DEFAULT_FLUX_CLIP2, DEFAULT_FLUX_VAE
        )
    try:
        client.check_nodes(sv3d_workflow("probe.png"))
        sv3d_ok = False
        for name in ("sv3d_u.safetensors", "sv3d_p.safetensors"):
            try:
                client.check_model("ImageOnlyCheckpointLoader", "ckpt_name", name)
                sv3d_ok = True
                break
            except ComfyError:
                pass
        out["sv3d_ready"] = sv3d_ok
    except ComfyError:
        out["sv3d_ready"] = False

    devs = stats.get("devices") or []
    vram_gb = max((float(d.get("vram_total") or 0) for d in devs if isinstance(d, dict)), default=0.0) / float(1024 ** 3)
    order = ("flux-fill", "lama", "sd15") if vram_gb >= 20.0 else ("lama", "sd15", "flux-fill")
    for b in order:
        if out["backends"].get(b):
            out["recommended_backend"] = b
            break
    return out


def _probe_ffmpeg() -> Dict[str, Any]:
    exe = shutil.which("ffmpeg")
    if not exe:
        return {"available": False, "path": None, "version": None}
    version = None
    try:
        proc = subprocess.run([exe, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=4, text=True, errors="replace")
        if proc.returncode == 0 and proc.stdout:
            version = proc.stdout.splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return {"available": True, "path": exe, "version": version}


def _probe_unreal() -> Dict[str, Any]:
    candidates: List[str] = []
    ue_root = os.environ.get("UE_ROOT")
    if ue_root:
        candidates.append(str(Path(ue_root) / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"))
        candidates.append(str(Path(ue_root) / "Engine" / "Binaries" / "Linux" / "UnrealEditor-Cmd"))
    if sys.platform == "win32":
        for pat in (
            str(Path.home() / "Epic Games" / "UE_5.*" / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"),
            r"C:\Program Files\Epic Games\UE_5.*\Engine\Binaries\Win64\UnrealEditor-Cmd.exe",
            r"D:\Epic Games\UE_5.*\Engine\Binaries\Win64\UnrealEditor-Cmd.exe",
        ):
            candidates.extend(sorted(glob.glob(pat), reverse=True))
    found = [p for p in candidates if os.path.isfile(p)]
    return {"available": bool(found), "editors": found}


def collect_report(
    server_url: str = DEFAULT_URL,
    probe_gpu=None,
    probe_zed=None,
    probe_comfy=None,
    probe_ffmpeg=None,
    probe_unreal=None,
    calib_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Run all environment checks and build a structured diagnostic report."""
    py = _check_python()
    gpus = (probe_gpu or _probe_nvidia_smi)()
    zed = (probe_zed or _probe_zed)()
    comfy = (probe_comfy or _probe_comfy)(server_url)
    ff = (probe_ffmpeg or _probe_ffmpeg)()
    ue = (probe_unreal or _probe_unreal)()

    live_serials = [int(c["serial"]) for c in (zed.get("cameras") or []) if c.get("serial")]
    calib = inspect_zed360_calib(calib_path, connected_serials=live_serials) if calib_path else None

    max_vram_gb = max((g.get("vram_total_gb", 0.0) for g in (gpus or [])), default=0.0)
    if max_vram_gb >= 20.0:
        gpu_tier = "workstation_high_vram"
        rec_backend = "flux-fill" if comfy.get("backends", {}).get("flux-fill") else (
            comfy.get("recommended_backend") or "flux-fill"
        )
    elif max_vram_gb > 0:
        gpu_tier = "standard_vram"
        rec_backend = comfy.get("recommended_backend") or "lama"
    else:
        gpu_tier = "cpu_or_unknown"
        rec_backend = comfy.get("recommended_backend") or "lama"

    n_live = len(zed.get("cameras") or [])
    is_multicam = n_live >= 2 or (calib is not None and int(calib.get("camera_count") or 0) >= 2)
    raw_calib = str(calib_path) if calib_path else "zed360.json"
    calib_arg = ('"%s"' % raw_calib) if (" " in raw_calib) else raw_calib
    take_path = "captures/ring01" if is_multicam else "captures/demo"

    recommendations: List[str] = []
    if zed.get("pyzed_installed") and n_live >= 2:
        if zed.get("usb2_fallback") is True:
            recommendations.append(
                "ZED %d-cam capture (USB 2.0 mode): python -m bt capture --out %s "
                "--serials all --calib %s --seconds 3 --resolution VGA --fps 15 "
                "--exposure 45 --whitebalance 5200 --matte world:1.5 --body BODY_38 --body-cameras all "
                "--max-skew-ms 40 --stream-save" % (n_live, take_path, calib_arg)
            )
        else:
            recommendations.append(
                "ZED %d-cam capture: python -m bt capture --out %s "
                "--serials all --calib %s --seconds 3 --resolution HD720 --fps 60 "
                "--exposure 45 --whitebalance 5200 --matte world:1.5 --body BODY_38 --body-cameras all "
                "--max-skew-ms 25 --stream-save" % (n_live, take_path, calib_arg)
            )
    elif zed.get("pyzed_installed") and n_live == 1:
        if zed.get("usb2_fallback") is True:
            recommendations.append(
                "ZED capture (USB 2.0 mode): python -m bt capture --out captures/take01 "
                "--seconds 3 --resolution VGA --fps 15 --matte auto-fixed --stream-save"
            )
        else:
            recommendations.append(
                "ZED capture: python -m bt capture --out captures/take01 "
                "--seconds 3 --resolution HD720 --fps 60 --body BODY_38 --matte auto-fixed --stream-save"
            )
    else:
        recommendations.append("Synthetic take (no camera needed): python -m bt mock --out captures/demo")

    if is_multicam:
        recommendations.append(
            "4DGS / Unreal export (multi-cam overlap dedup): "
            "python -m bt export-gs --take %s --dedup-overlap" % take_path
        )
    recommendations.append(
        "ComfyUI inpaint (%s): python -m bt comfy inpaint --take %s --backend auto --views 9"
        % (rec_backend, take_path)
    )
    if ff.get("available"):
        recommendations.append(
            "Bullet-time MP4 video: python -m bt export-video --take %s --out %s/bullet_time.mp4"
            % (take_path, take_path)
        )
    else:
        recommendations.append(
            "Bullet-time GIF video (Pillow, no ffmpeg): python -m bt export-video --take %s --out %s/bullet_time.gif"
            % (take_path, take_path)
        )

    return {
        "os": "%s %s" % (platform.system(), platform.release()),
        "python": py,
        "gpus": gpus or [],
        "gpu_tier": gpu_tier,
        "zed": zed,
        "calibration": calib,
        "comfy": comfy,
        "ffmpeg": ff,
        "unreal": ue,
        "recommended_inpaint_backend": rec_backend,
        "recommendations": recommendations,
    }


def format_report(rep: Dict[str, Any]) -> str:
    lines: List[str] = []
    py = rep["python"]
    pkgs = ", ".join("%s=%s" % (k, v or "MISSING") for k, v in py["packages"].items())
    lines.append("== zed-bullet-time doctor ==")
    lines.append("OS       : %s" % rep["os"])
    lines.append("Python   : %s (%s) [%s]" % (py["version"], py["executable"], pkgs))

    gpus = rep.get("gpus") or []
    if gpus:
        for i, g in enumerate(gpus):
            lines.append("GPU %d    : %s (%.1f GB VRAM, %d MB free, driver %s)"
                         % (i, g["name"], g["vram_total_gb"], g["vram_free_mb"], g["driver"]))
    else:
        lines.append("GPU      : not detected via nvidia-smi")

    z = rep["zed"]
    if z.get("pyzed_installed"):
        cams = z.get("cameras") or []
        usb_tag = ""
        if z.get("usb2_fallback") is True:
            usb_tag = " [USB 2.0 FALLBACK -> VGA@15]"
        elif z.get("usb2_fallback") is False:
            usb_tag = " [USB 3.x OK]"
        lines.append("ZED SDK  : %s, %d camera(s)%s" % (z.get("sdk_version"), len(cams), usb_tag))
        for c in cams:
            extra = ""
            if c.get("usb_link"):
                extra += " link=%s" % c["usb_link"]
            if c.get("controller"):
                extra += " host=%s" % c["controller"]
            lines.append("  cam    : %s serial=%s state=%s%s" % (c["model"], c["serial"], c["state"], extra))
    else:
        lines.append("ZED SDK  : pyzed not available in this interpreter")
    for w in z.get("warnings") or []:
        lines.append("  WARN   : %s" % w)
    if z.get("hint"):
        lines.append("  hint   : %s" % z["hint"])

    cal = rep.get("calibration")
    if cal is not None:
        if cal.get("error"):
            lines.append("Calib    : ERROR (%s) -- %s" % (cal["path"], cal["error"]))
        else:
            status = "OK" if cal.get("ok") else "CHECK WARNINGS"
            cov = "360-ring OK" if cal.get("ring_coverage_ok") else "partial/uneven"
            gap = cal.get("max_angular_gap_deg")
            bmin, bmax = cal.get("min_baseline_m"), cal.get("max_baseline_m")
            base_str = ("baseline %.2f..%.2f m, " % (bmin, bmax)) if (bmin is not None and bmax is not None) else ""
            gap_str = ("max gap %.1f deg (%s)" % (gap, cov)) if gap is not None else cov
            lines.append("Calib    : %s -- %d camera(s), %s%s"
                         % (status, cal["camera_count"], base_str, gap_str))
            for cam in cal.get("cameras") or []:
                slot_s = (" slot=%s" % cam["slot"]) if cam.get("slot") else ""
                lines.append("  pose   : serial=%s az=%.1f deg r=%.2f m%s"
                             % (cam["serial"], cam["azimuth_deg"], cam["radius_m"], slot_s))
            for w in cal.get("warnings") or []:
                lines.append("  WARN   : %s" % w)

    c = rep["comfy"]
    if c.get("reachable"):
        ready = [k for k, v in (c.get("backends") or {}).items() if v]
        missing = [k for k, v in (c.get("backends") or {}).items() if not v]
        ver = c.get("comfyui_version") or "unknown"
        lines.append("ComfyUI  : ONLINE %s (v%s)" % (c["server"], ver))
        lines.append("  ready  : %s%s" % (", ".join(ready) if ready else "(none)",
                                          " | sv3d" if c.get("sv3d_ready") else ""))
        if missing:
            lines.append("  missing: %s" % ", ".join(missing))
    else:
        lines.append("ComfyUI  : OFFLINE at %s (start with: python main.py --listen)" % c["server"])

    ff = rep["ffmpeg"]
    lines.append("FFmpeg   : %s" % (ff["version"] or ff["path"] if ff.get("available") else "not found (GIF export still works via Pillow)"))

    ue = rep["unreal"]
    if ue.get("available"):
        lines.append("Unreal   : %s" % ue["editors"][0])
    else:
        lines.append("Unreal   : not detected (set UE_ROOT if installed in a custom path)")

    lines.append("")
    lines.append("Recommended commands for this PC:")
    for r in rep.get("recommendations") or []:
        lines.append("  * " + r)
    return "\n".join(lines)


def register(subparsers) -> None:
    p = subparsers.add_parser("doctor", help="check Python, GPU, ZED USB link, calibration, ComfyUI, UE5, and FFmpeg")
    p.add_argument("--server", default=os.environ.get("COMFYUI_URL", DEFAULT_URL),
                   help="ComfyUI URL to probe (default %(default)s)")
    p.add_argument("--calib", default=None,
                   help="ZED360 calibration JSON to validate serials, baselines, and 360-deg coverage")
    p.add_argument("--json", dest="as_json", action="store_true", help="output machine-readable JSON")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    rep = collect_report(server_url=args.server, calib_path=args.calib)
    if args.as_json:
        print(json.dumps(rep, indent=2))
    else:
        print(format_report(rep))
    calib = rep.get("calibration")
    calib_ok = True if calib is None else bool(calib.get("ok"))
    return 0 if (rep["python"]["ok"] and calib_ok) else 1
