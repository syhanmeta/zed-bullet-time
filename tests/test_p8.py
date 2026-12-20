import json
from pathlib import Path

from bt import render_fusion,doctor
from setup import p8_run


def test_ue58_project_and_editor(tmp_path,monkeypatch):
    assert json.loads(p8_run.PROJECT.read_text())["EngineAssociation"]=="5.8"
    root = tmp_path/"custom"
    monkeypatch.setenv("UE_ROOT",str(root))
    version = root/"Engine/Build/Build.version"
    version.parent.mkdir(parents=True)
    folder = root/"Engine/Binaries/Win64"
    folder.mkdir(parents=True)
    editor = folder/"UnrealEditor.exe"
    cmd = folder/"UnrealEditor-Cmd.exe"
    editor.touch()
    cmd.touch()
    version.write_text('{"MajorVersion":5,"MinorVersion":8}')
    assert render_fusion.default_editor()==editor
    assert str(cmd) in doctor._probe_unreal()["editors"]
    version.write_text('{"MajorVersion":5,"MinorVersion":7}')
    assert render_fusion.default_editor()!=editor
    assert str(cmd) not in doctor._probe_unreal()["editors"]


def test_comfy_offline_only(monkeypatch):
    monkeypatch.setattr(p8_run,"configure",lambda:None)
    calls = []
    monkeypatch.setattr(p8_run,"run",lambda *args,**kwargs:calls.append(args))
    p8_run.main("5")
    assert "--offline" in calls[0] and "127.0.0.1" in calls[0]
