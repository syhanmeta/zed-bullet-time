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


def test_install_integrity_and_existing_folder(tmp_path):
    import os
    import subprocess
    import zipfile
    from setup.pack_p8 import digest
    if os.name != "nt":
        return
    archive = tmp_path/"Orbit-P8-01-Core.zip"
    with zipfile.ZipFile(archive,"w") as z:
        z.writestr("OrbitP8/check.txt","original")
    template = Path("setup/install_p8.in").read_text()
    cmd = tmp_path/"Install-Orbit-P8.cmd"
    cmd.write_text(template.replace("@HASHES@","'%s'='%s'"%(archive.name,digest(archive))))
    def install():
        return subprocess.run([str(cmd),str(tmp_path)],env=dict(os.environ,P8_BATCH="1")).returncode
    original = archive.read_bytes()
    archive.write_bytes(b"broken")
    assert install()!=0 and not (tmp_path/"OrbitP8").exists()
    archive.write_bytes(original)
    assert install()==0
    marker = tmp_path/"OrbitP8/check.txt"
    marker.write_text("keep")
    assert install()!=0 and marker.read_text()=="keep"
