"""Tests for bt.doctor (environment and hardware diagnostic CLI)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_comfy_server import FakeComfy  # noqa: E402

from bt.__main__ import main as cli_main  # noqa: E402
from bt.doctor import collect_report, format_report  # noqa: E402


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
