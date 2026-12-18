"""Environment and hardware diagnostic CLI: ``python -m bt doctor [--server URL] [--json]``.

Inspects the local PC (Python packages, NVIDIA GPU VRAM, ZED SDK + connected ZED cameras +
USB 2.0 fallback detection, ComfyUI server & ready backends, Unreal Engine, FFmpeg) and
prints concrete, ready-to-run commands matched to this machine's capabilities.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .comfy_client import DEFAULT_URL, ComfyClient, ComfyError
from .comfy_stage import _backend_ready
from .comfy_workflows import (DEFAULT_FLUX_CLIP1, DEFAULT_FLUX_CLIP2, DEFAULT_FLUX_UNET,
                              DEFAULT_FLUX_VAE, DEFAULT_LAMA_MODEL, DEFAULT_SD15_CKPT, sv3d_workflow)

# Stereolabs ZED 2i USB vendor ID and internal USB 2.0 fallback hub ID (SMSC USB2512B).
ZED_USB_VID = "VID_2B03"
ZED_USB2_FALLBACK_HUB = "VID_0424&PID_2512"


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
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, text=True,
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


def _probe_windows_zed_usb2() -> Optional[bool]:
    """Return True if a connected ZED camera appears behind Stereolabs' USB 2.0 fallback hub."""
    if sys.platform != "win32":
        return None
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return None
    cmd = (
        "$hub = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
        "Where-Object { $_.InstanceId -like '*VID_0424&PID_2512*' }; "
        "$zed = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
        "Where-Object { $_.InstanceId -like '*VID_2B03*' }; "
        "if (-not $zed) { Write-Output 'NONE' } "
        "elseif ($hub) { Write-Output 'USB2' } "
        "else { Write-Output 'USB3' }"
    )
    try:
        proc = subprocess.run(
            [ps, "-NoProfile", "-Command", cmd],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=6, text=True,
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


def _probe_zed() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "pyzed_installed": False,
        "sdk_version": None,
        "cameras": [],
        "usb2_fallback": None,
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
        usb2 = _probe_windows_zed_usb2()
        info["usb2_fallback"] = usb2
        if usb2 is True:
            info["hint"] = (
                "ZED camera is negotiating USB 2.0 (VID_0424&PID_2512 fallback hub): "
                "HD720/HD1080 will fail with CAMERA_FAILED_TO_SETUP. "
                "Use --resolution VGA --fps 15 (or --usb2-fallback), or swap to a USB 3.0 data cable."
            )
    else:
        info["hint"] = "No ZED camera detected. Connect a ZED 2i to a USB 3.x port, or test with: python -m bt mock --out captures/demo"
    return info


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
                              timeout=4, text=True)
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
    probe_gpu=_probe_nvidia_smi,
    probe_zed=_probe_zed,
    probe_comfy=_probe_comfy,
    probe_ffmpeg=_probe_ffmpeg,
    probe_unreal=_probe_unreal,
) -> Dict[str, Any]:
    """Run all environment checks and build a structured diagnostic report."""
    py = _check_python()
    gpus = probe_gpu()
    zed = probe_zed()
    comfy = probe_comfy(server_url)
    ff = probe_ffmpeg()
    ue = probe_unreal()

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

    recommendations: List[str] = []
    if zed.get("pyzed_installed") and zed.get("cameras"):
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

    recommendations.append(
        "ComfyUI inpaint (%s): python -m bt comfy inpaint --take captures/demo --backend auto --views 9"
        % rec_backend
    )
    if ff.get("available"):
        recommendations.append(
            "Bullet-time MP4 video: python -m bt export-video --take captures/demo --out captures/demo/bullet_time.mp4"
        )
    else:
        recommendations.append(
            "Bullet-time GIF video (Pillow, no ffmpeg): python -m bt export-video --take captures/demo --out captures/demo/bullet_time.gif"
        )

    return {
        "os": "%s %s" % (platform.system(), platform.release()),
        "python": py,
        "gpus": gpus or [],
        "gpu_tier": gpu_tier,
        "zed": zed,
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
            lines.append("  cam    : %s serial=%s state=%s" % (c["model"], c["serial"], c["state"]))
    else:
        lines.append("ZED SDK  : pyzed not available in this interpreter")
    if z.get("hint"):
        lines.append("  hint   : %s" % z["hint"])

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
    p = subparsers.add_parser("doctor", help="check Python, GPU, ZED USB link, ComfyUI, UE5, and FFmpeg")
    p.add_argument("--server", default=os.environ.get("COMFYUI_URL", DEFAULT_URL),
                   help="ComfyUI URL to probe (default %(default)s)")
    p.add_argument("--json", dest="as_json", action="store_true", help="output machine-readable JSON")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    rep = collect_report(server_url=args.server)
    if args.as_json:
        print(json.dumps(rep, indent=2))
    else:
        print(format_report(rep))
    return 0 if rep["python"]["ok"] else 1
