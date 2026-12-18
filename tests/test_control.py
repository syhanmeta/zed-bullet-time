"""Exercise actual GUI callbacks, CLI subprocesses and the loopback preview."""
from pathlib import Path
from fake_comfy_server import FakeComfy
import tempfile
import time
import urllib.request

import pytest

from bt.control import Console, ROOT


def test_operator_demo_preview_and_movie(monkeypatch):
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
