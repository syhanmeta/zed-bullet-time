"""Tests for bt.doctor (environment and hardware diagnostic CLI)."""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_comfy_server import FakeComfy  # noqa: E402

from bt.__main__ import main as cli_main  # noqa: E402
from bt.doctor import (collect_report, format_report, inspect_zed360_calib,  # noqa: E402
                       parse_pnputil_usb_topology)
from bt.geometry import CV_TO_GL, look_at  # noqa: E402


def _rot_to_rodrigues(R):
    tr = float(np.clip((np.trace(R) - 1.0) / 2.0, -1.0, 1.0))
    th = math.acos(tr)
    if th < 1e-8:
        return [0.0, 0.0, 0.0]
    if abs(th - math.pi) < 1e-5:
        axis = np.sqrt(np.maximum(0.0, (np.diag(R) + 1.0) * 0.5))
        if R[0, 1] < 0:
            axis[1] = -axis[1]
        if R[0, 2] < 0:
            axis[2] = -axis[2]
        axis = axis / (np.linalg.norm(axis) + 1e-12)
        return (axis * th).tolist()
    axis = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (2.0 * math.sin(th))
    return (axis * th).tolist()


def _write_zed360(path, serial_to_pos_rh_yup, look_target=None):
    """Write a ZED360 JSON (stored in IMAGE convention: y,z flipped vs RH-Y-up)."""
    data = {}
    for serial, pos in serial_to_pos_rh_yup.items():
        if look_target is not None:
            m_img = CV_TO_GL @ look_at(np.asarray(pos, dtype=np.float64), np.asarray(look_target, dtype=np.float64))
            rv = _rot_to_rodrigues(m_img[:3, :3])
            tr = m_img[:3, 3].tolist()
        else:
            rv = [0.0, 0.0, 0.0]
            tr = [float(pos[0]), -float(pos[1]), -float(pos[2])]
        data[str(serial)] = {"world": {"rotation": rv, "translation": tr}}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def test_doctor_standard_8gb_usb2_fallback():
    with FakeComfy() as fake:
        rep = collect_report(
            server_url=fake.url,
            probe_gpu=lambda: [{"name": "NVIDIA GeForce RTX 3070", "vram_total_mb": 8192,
                                "vram_free_mb": 7400, "vram_total_gb": 8.0, "driver": "621.40"}],
            probe_zed=lambda: {
                "pyzed_installed": True,
                "sdk_version": "5.6.1",
                "cameras": [{"serial": 37719865, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB"}],
                "usb2_fallback": True,
                "hint": "USB 2.0 fallback detected",
            },
            probe_ffmpeg=lambda: {"available": True, "path": "ffmpeg", "version": "ffmpeg version 9.1"},
            probe_unreal=lambda: {"available": True, "editors": [r"C:\Epic\UE_5.8\UnrealEditor-Cmd.exe"]},
        )
    assert rep["python"]["ok"] is True
    assert rep["gpu_tier"] == "standard_vram"
    assert rep["recommended_inpaint_backend"] == "lama"
    assert rep["comfy"]["reachable"] is True
    assert rep["comfy"]["backends"]["lama"] is True
    assert any("--resolution VGA --fps 15" in r for r in rep["recommendations"])
    text = format_report(rep)
    assert "RTX 3070" in text and "USB 2.0 FALLBACK" in text and "ONLINE" in text


def test_doctor_workstation_48gb_prefers_flux_fill():
    with FakeComfy() as fake:
        rep = collect_report(
            server_url=fake.url,
            probe_gpu=lambda: [{"name": "NVIDIA RTX 6000 Ada", "vram_total_mb": 49152,
                                "vram_free_mb": 47000, "vram_total_gb": 48.0, "driver": "621.40"}],
            probe_zed=lambda: {
                "pyzed_installed": True,
                "sdk_version": "5.6.1",
                "cameras": [{"serial": 111, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB"}],
                "usb2_fallback": False,
                "hint": None,
            },
            probe_ffmpeg=lambda: {"available": False, "path": None, "version": None},
            probe_unreal=lambda: {"available": False, "editors": []},
        )
    assert rep["gpu_tier"] == "workstation_high_vram"
    assert rep["recommended_inpaint_backend"] == "flux-fill"
    assert any("--resolution HD720 --fps 60" in r for r in rep["recommendations"])
    assert any(".gif" in r for r in rep["recommendations"])


def test_doctor_cli_json_and_offline_comfy(capsys, monkeypatch):
    import bt.doctor as doc
    monkeypatch.setattr(doc, "_probe_zed", lambda: {"pyzed_installed": False, "sdk_version": None,
                                                    "cameras": [], "usb2_fallback": None, "hint": "no pyzed"})
    monkeypatch.setattr(doc, "_probe_nvidia_smi", lambda: [])
    monkeypatch.setattr(doc, "_probe_ffmpeg", lambda: {"available": False, "path": None, "version": None})
    monkeypatch.setattr(doc, "_probe_unreal", lambda: {"available": False, "editors": []})
    rc = cli_main(["doctor", "--server", "http://127.0.0.1:1", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["python"]["ok"] is True
    assert payload["comfy"]["reachable"] is False


def test_parse_pnputil_usb_topology_healthy_usb3_and_mixed():
    # Healthy 4-camera USB 3.0 rig: HID (PID_F881) STILL sits behind each camera's internal
    # USB2512B hub (VID_0424&PID_2512), while UVC video (PID_F880) attaches straight to ROOT_HUB30.
    healthy_usb3 = "\n".join([
        "Instance ID:                USB\\VID_2B03&PID_F881\\10001",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_1",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0001",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_1",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F881\\10002",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_2",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0002",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_B",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_2",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_B",
        "",
        "Instance ID:                USB\\ROOT_HUB30\\CTRL_A",
        "Parent:                     PCI\\VEN_8086&DEV_7AE0\\0",
        "",
        "Instance ID:                USB\\ROOT_HUB30\\CTRL_B",
        "Parent:                     PCI\\VEN_1912&DEV_0014\\0",
    ])
    ok_topo = parse_pnputil_usb_topology(healthy_usb3)
    assert ok_topo is not None
    assert ok_topo["usb2_fallback"] is False
    assert ok_topo["usb2_hub_count"] == 0
    assert ok_topo["per_serial"][10001]["usb2_fallback"] is False
    assert ok_topo["per_serial"][10002]["usb2_fallback"] is False
    assert ok_topo["overloaded_controllers"] == []

    # Mixed 4-cam rig: 3 cams on controller A (overloaded > 2, healthy USB 3.0),
    # 1 cam (10004) on controller B where BOTH PID_F881 and PID_F880 share HUB_4 (USB 2.0 fallback!)
    mixed_out = "\n".join([
        "Instance ID:                USB\\VID_2B03&PID_F881\\10001",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_1",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0001",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_1",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F881\\10002",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_2",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0002",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_2",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F881\\10003",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_3",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0003",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_3",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_A",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F881\\10004",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_4",
        "",
        "Instance ID:                USB\\VID_2B03&PID_F880\\OV0004",
        "Parent:                     USB\\VID_0424&PID_2512\\HUB_4",
        "",
        "Instance ID:                USB\\VID_0424&PID_2512\\HUB_4",
        "Parent:                     USB\\ROOT_HUB30\\CTRL_B",
        "",
        "Instance ID:                USB\\ROOT_HUB30\\CTRL_A",
        "Parent:                     PCI\\VEN_8086&DEV_7AE0\\0",
        "",
        "Instance ID:                USB\\ROOT_HUB30\\CTRL_B",
        "Parent:                     PCI\\VEN_1912&DEV_0014\\0",
    ])
    topo = parse_pnputil_usb_topology(mixed_out)
    assert topo is not None
    assert topo["usb2_fallback"] is True
    assert topo["usb2_hub_count"] == 1
    assert topo["per_serial"][10001]["usb2_fallback"] is False
    assert topo["per_serial"][10002]["usb2_fallback"] is False
    assert topo["per_serial"][10003]["usb2_fallback"] is False
    assert topo["per_serial"][10004]["usb2_fallback"] is True
    assert topo["per_serial"][10001]["controller"] == "PCI\\VEN_8086&DEV_7AE0\\0"
    assert topo["per_serial"][10004]["controller"] == "PCI\\VEN_1912&DEV_0014\\0"
    assert len(topo["overloaded_controllers"]) == 1
    ov = topo["overloaded_controllers"][0]
    assert ov["controller"] == "PCI\\VEN_8086&DEV_7AE0\\0"
    assert ov["camera_count"] == 3
    assert ov["serials"] == [10001, 10002, 10003]

    # Localized / unrecognised output returns None so PowerShell fallback runs
    assert parse_pnputil_usb_topology("인스턴스 ID: USB\\VID_2B03\\1\n부모: USB\\ROOT\n") is None


def test_inspect_zed360_calib_4cam_ring_and_warnings(tmp_path):
    target = [0.0, 1.2, 0.0]
    # Even 4-cam 360-deg ring (radius 3.0 m at 0, 90, 180, 270 deg) looking at target
    good = _write_zed360(tmp_path / "ring4.json", {
        101: [0.0, 1.2, 3.0],
        102: [3.0, 1.2, 0.0],
        103: [0.0, 1.2, -3.0],
        104: [-3.0, 1.2, 0.0],
    }, look_target=target)
    res = inspect_zed360_calib(good, connected_serials=[101, 102, 103, 104])
    assert res["ok"] is True
    assert res["rotation_converged"] is True
    assert res["camera_count"] == 4
    assert res["ring_coverage_ok"] is True
    assert abs(res["max_angular_gap_deg"] - 90.0) < 0.2
    assert set(res["multiview_slots"].keys()) == {"front", "left", "back", "right"}
    assert set(res["multiview_slots"].values()) == {101, 102, 103, 104}
    assert res["missing_serials"] == []
    assert res["uncalibrated_serials"] == []
    assert res["warnings"] == []

    # Missing calibrated serial + uncalibrated extra serial -> ok is False
    mismatch = inspect_zed360_calib(good, connected_serials=[101, 102, 999])
    assert mismatch["ok"] is False
    assert mismatch["missing_serials"] == [103, 104]
    assert mismatch["uncalibrated_serials"] == [999]

    # All calibrated cameras present PLUS 1 uncalibrated extra connected camera -> ok MUST be False (M1)
    extra_only = inspect_zed360_calib(good, connected_serials=[101, 102, 103, 104, 999])
    assert extra_only["ok"] is False
    assert extra_only["missing_serials"] == []
    assert extra_only["uncalibrated_serials"] == [999]

    # Front-clustered 1 m square all looking at target -> ray intersection finds target, exposes ~340-deg blind spot (H2)
    sq_front = _write_zed360(tmp_path / "sq_front.json", {
        201: [0.0, 1.2, 3.5],
        202: [0.5, 1.2, 3.0],
        203: [0.0, 1.2, 2.5],
        204: [-0.5, 1.2, 3.0],
    }, look_target=target)
    res_sq = inspect_zed360_calib(sq_front)
    assert res_sq["rotation_converged"] is True
    assert res_sq["ring_coverage_ok"] is False
    assert res_sq["max_angular_gap_deg"] > 300.0
    assert any("blind spot" in w for w in res_sq["warnings"])

    # 4 cameras on a 210-deg arc (-105, -35, +35, +105 deg) -> true 150-deg blind spot (H2)
    arc210 = _write_zed360(tmp_path / "arc210.json", {
        211 + i: [3.0 * math.sin(math.radians(a)), 1.2, 3.0 * math.cos(math.radians(a))]
        for i, a in enumerate((-105.0, -35.0, 35.0, 105.0))
    }, look_target=target)
    res_arc = inspect_zed360_calib(arc210)
    assert res_arc["ring_coverage_ok"] is False
    assert abs(res_arc["max_angular_gap_deg"] - 150.0) < 0.5

    # 2 cameras narrowly spaced on one side looking at target -> triggers 2-cam blind-spot warning (H2)
    narrow2 = _write_zed360(tmp_path / "narrow2.json", {
        221: [-0.25, 1.2, 3.0],
        222: [0.25, 1.2, 3.0],
    }, look_target=target)
    res_n2 = inspect_zed360_calib(narrow2)
    assert res_n2["rotation_converged"] is True
    assert res_n2["max_angular_gap_deg"] > 340.0
    assert any("2 cameras are clustered" in w for w in res_n2["warnings"])

    # Collapsed poses (< 0.10 m apart)
    collapsed = _write_zed360(tmp_path / "collapsed.json", {
        301: [0.0, 1.0, 0.0],
        302: [0.02, 1.0, 0.0],
    })
    res_col = inspect_zed360_calib(collapsed)
    assert res_col["ok"] is False
    assert any("< 0.10 m" in w for w in res_col["warnings"])

    # Missing file and invalid JSON
    assert inspect_zed360_calib(tmp_path / "missing.json")["ok"] is False
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    assert inspect_zed360_calib(bad_json)["ok"] is False


def test_doctor_4cam_calib_report_and_cli(tmp_path, capsys, monkeypatch):
    import bt.doctor as doc

    calib_file = _write_zed360(tmp_path / "zed360.json", {
        101: [0.0, 1.2, 3.0],
        102: [3.0, 1.2, 0.0],
        103: [0.0, 1.2, -3.0],
        104: [-3.0, 1.2, 0.0],
    })
    fake_zed = {
        "pyzed_installed": True,
        "sdk_version": "5.6.1",
        "cameras": [
            {"serial": 101, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB",
             "usb_link": "USB 3.x", "controller": "PCI\\CTRL_0"},
            {"serial": 102, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB",
             "usb_link": "USB 3.x", "controller": "PCI\\CTRL_0"},
            {"serial": 103, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB",
             "usb_link": "USB 3.x", "controller": "PCI\\CTRL_1"},
            {"serial": 104, "model": "ZED 2i", "state": "AVAILABLE", "input_type": "USB",
             "usb_link": "USB 3.x", "controller": "PCI\\CTRL_1"},
        ],
        "usb2_fallback": False,
        "warnings": [],
        "hint": None,
    }
    with FakeComfy() as fake:
        rep = collect_report(
            server_url=fake.url,
            calib_path=str(calib_file),
            probe_gpu=lambda: [{"name": "NVIDIA RTX 6000 Ada", "vram_total_mb": 49152,
                                "vram_free_mb": 47000, "vram_total_gb": 48.0, "driver": "621.40"}],
            probe_zed=lambda: fake_zed,
            probe_ffmpeg=lambda: {"available": True, "path": "ffmpeg", "version": "ffmpeg 9.1"},
            probe_unreal=lambda: {"available": True, "editors": ["UnrealEditor-Cmd.exe"]},
        )
    assert rep["calibration"]["ok"] is True
    assert any("--serials all" in r and "--body-cameras all" in r and "--matte world:1.5" in r
               for r in rep["recommendations"])
    assert any("--dedup-overlap" in r for r in rep["recommendations"])
    txt = format_report(rep)
    assert "Calib    : OK -- 4 camera(s)" in txt
    assert "slot=front" in txt and "link=USB 3.x" in txt

    # CLI with valid --calib -> exit 0; with missing --calib -> exit 1
    monkeypatch.setattr(doc, "_probe_zed", lambda: fake_zed)
    monkeypatch.setattr(doc, "_probe_nvidia_smi", lambda: [])
    monkeypatch.setattr(doc, "_probe_ffmpeg", lambda: {"available": False, "path": None, "version": None})
    monkeypatch.setattr(doc, "_probe_unreal", lambda: {"available": False, "editors": []})
    rc_ok = cli_main(["doctor", "--server", "http://127.0.0.1:1", "--calib", str(calib_file), "--json"])
    assert rc_ok == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["calibration"]["ok"] is True

    rc_bad = cli_main(["doctor", "--server", "http://127.0.0.1:1", "--calib", str(tmp_path / "nope.json"), "--json"])
    assert rc_bad == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["calibration"]["ok"] is False
