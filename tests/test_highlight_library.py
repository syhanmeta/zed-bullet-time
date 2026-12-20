import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from bt.highlight_library import Library


def movie(root):
    path = root/"game"/"take"/"Director_1"
    path.mkdir(parents=True)
    (path/"highlight.json").write_text(json.dumps(dict(frame=8,source=str(path.parent),
            mode="ue",director=dict(kind="dunk"))))
    mp4 = path/"Highlight.mp4"
    mp4.write_bytes(b"media")
    return mp4


def test_persist_search_recover(tmp_path):
    lib = Library(tmp_path)
    p = movie(tmp_path)
    assert lib.recover()==1
    key = lib.register(p)
    lib.recover()
    r, = lib.rows("DUNK","ready")
    assert r["frame"]==8 and r["mode"]=="ue"
    lib.update(key,"23번","결승 2Q","덩크",True)
    assert Library(tmp_path).rows("결승","favorite")[0]["title"]=="23번"
    assert not lib.rows("dunk")


def test_failed_send_retry_and_duplicate_callback(tmp_path):
    lib = Library(tmp_path)
    p = movie(tmp_path)
    key = lib.register(p)
    lib.finish(key,"A","NDI",1)
    assert not lib.rows(state="aired")
    local = lib.archive(key)
    p.unlink()
    assert lib.register(local)==key and lib.playable(lib.rows()[0]).read_bytes()==b"media"
    for token in ("B","B","C"):
        lib.finish(key,token,"Spout",0)
    lib.finish(key,"D","NDI",2)
    assert Library(tmp_path).rows(state="aired")[0]["plays"]==2


def test_300_events_survive_restart(tmp_path):
    lib = Library(tmp_path)
    for i in range(300):
        p = tmp_path/("clip_%03d.mp4"%i)
        p.write_bytes(b"video")
        key = lib.register(p)
        if i%3==0:
            lib.archive(key)
            lib.finish(key,str(i),"test",0)
    reopened = Library(tmp_path)
    assert len(reopened.rows())==300
    assert len(reopened.rows(state="aired"))==100
    assert len(reopened.rows(state="ready"))==200


def test_single_camera_depth_connectivity(tmp_path):
    import numpy as np
    from bt.mock_capture import generate
    from bt.highlight import measured_surface
    from bt.virtual_rig import read_source
    take = generate(tmp_path/"take",frames=2,width=192,height=108,noise=False)
    path = tmp_path/"measured.glb"
    measured_surface(take,1,path)
    m = read_source(path)
    assert np.isfinite(m["positions"]).all()
    assert len(m["indices"])>192*108
    assert json.loads(path.with_suffix(".json").read_text())["frame"]==1


def test_copy_failure_preserves_source(tmp_path,monkeypatch):
    lib = Library(tmp_path)
    p = movie(tmp_path)
    key = lib.register(p)
    def fail(src,dest):
        dest.write_bytes(b"x")
        raise OSError("disk full")
    monkeypatch.setattr("shutil.copyfile",fail)
    with pytest.raises(OSError):
        lib.archive(key)
    assert not list(lib.folder.glob("*.part")) and not lib.archive_path(key).exists()
    assert lib.playable(lib.rows()[0])==p


@pytest.mark.parametrize("code",[0,1])
def test_ui_dispatch_without_hardware(tk_cleanup,tmp_path,monkeypatch,code):
    import tkinter as tk
    from bt.control import Console
    from bt import director_worker
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    calls = []
    def fake(script,proto,path):
        calls.append((proto,Path(path)))
        return SimpleNamespace(poll=lambda:code)
    monkeypatch.setattr(director_worker,"worker",fake)
    monkeypatch.setattr("webbrowser.open",lambda *_:None)
    try:
        app = Console(root,tmp_path)
        p = movie(tmp_path)
        app.finished_clip(p)
        panel = app.open_library()
        root.update()
        assert panel.active
        panel.star.set(True)
        panel.save()
        panel.copy()
        assert "highlight_library.py" in root.clipboard_get()
        app.broadcast("NDI",p)
        app.broadcast("Spout",p)
        end = time.monotonic()+5
        while app.air and time.monotonic()<end:
            root.update()
            time.sleep(.01)
        assert app.air is None
        assert calls==[("NDI",app.highlights.archive_path(panel.active))]
        assert app.highlights.rows(state="favorite")[0]["plays"]==int(code==0)
    finally:
        root.destroy()
