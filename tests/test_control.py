"""Exercise actual GUI callbacks, CLI subprocesses and the loopback preview."""
from pathlib import Path
from fake_comfy_server import FakeComfy
import tempfile
import time
import urllib.request

import pytest

from bt.control import Console, ROOT


def test_operator_demo_preview_and_movie(monkeypatch, tk_cleanup):
    tk = pytest.importorskip("tkinter")
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    window.withdraw()
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    with tempfile.TemporaryDirectory() as tmp:
        app = Console(window, Path(tmp))
        try:
            def wait_job():
                end = time.monotonic() + 60
                while app.proc and time.monotonic() < end:
                    window.update()
                    time.sleep(.02)
                assert app.proc is None and app.status.get() == "완료", app.log.get("1.0","end")
            app.seconds.set("1")
            app.capture("mock")
            wait_job()
            take = Path(tmp) / app.take.get()
            assert (take / "take.json").is_file()
            ui = app.ui
            assert ui.current == 15 and len(ui.thumbs) == 10
            ui.seek(7)
            ui.mark()
            ui.seek(12)
            assert ui.current == 12 and app.freeze.get() == "7"
            ui.play()
            ui.pause()
            assert ui.play_timer is None
            app.process("web")
            wait_job()
            assert urllib.request.urlopen(opened[0], timeout=3).status == 200
            with FakeComfy(polls_before_done=0) as server:
                monkeypatch.setenv("COMFYUI_URL",server.url)
                app.process("ai")
                wait_job()
                assert (take / "bullet/inpaint/index.json").is_file()
            app.ai.set(True)
            if __import__("shutil").which("ffmpeg"):
                app.process("video")
                wait_job()
                assert next(take.glob("replay_*.mp4")).stat().st_size > 1000
            app.process("ue")
            wait_job()
            assert (take / "unreal/manifest.json").is_file()
        finally:
            app.close()

def test_live_events_while_processing(tmp_path, monkeypatch, tk_cleanup):
    import os
    import json
    from test_capture_zed import write_calib
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    root.withdraw()
    devices = [111,222,333,444]
    (tmp_path / "sitecustomize.py").write_text(
        "import pyzed.sl as sl\nsl.DEVICES = [111,222,333,444]\n", encoding="utf8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(map(str, [
        tmp_path, ROOT/"tests/fake_pyzed", ROOT, ROOT/".deps"])))
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    app = Console(root,tmp_path)
    def until(condition):
        end = time.monotonic()+25
        while not condition() and time.monotonic()<end:
            root.update()
            time.sleep(.025)
        assert condition(), app.log.get("1.0","end")[-900:]
    try:
        app.seconds.set("1")
        app.rig.set(True)
        app.calib.set(str(write_calib(tmp_path/"rig.json", devices)))
        app.capture("replay")
        until(lambda: app.monitor and len(app.monitor.cells)==4)
        until(lambda: "30 / 30" in app.monitor.header["text"] and
              all(" 30." in info["text"] or " 29." in info["text"] for _,info in app.monitor.cells))
        app.save_button.invoke()
        until(lambda: app.proc is not None)
        assert app.live_proc.poll() is None
        app.monitor.save.invoke()
        until(lambda: len(opened)==2)
        assert app.live_proc.poll() is None
        assert all("play=1" in url for url in opened)
        assert urllib.request.urlopen(opened[0], timeout=3).status == 200
        for f in tmp_path.glob("replay_*/*/take.json"):
            meta=json.loads(f.read_text())["extra"]["capture"]
            assert len(meta["camera_timestamps_ms"][0])==4
            assert len(meta["camera_timestamps_ms"])-meta["event_frame"] == 31
    finally:
        if app.replay:
            app.signal("q\n")
        until(lambda: not app.proc and not app.live_proc)
        app.close()
