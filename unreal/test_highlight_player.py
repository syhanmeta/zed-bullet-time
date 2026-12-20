"""QA only. Start inside the isolated test editor. Exits after decoding."""
import os
import runpy
import time
import traceback
from pathlib import Path
import unreal as u

start = time.monotonic()
script = Path(__file__).with_name("highlight_library.py")
stage = 0


def check(dt):
    global stage,watch
    done = False
    try:
        if time.monotonic()-start>25:
            raise RuntimeError("Decoder timeout")
        if not stage:
            stage = 1
            watch = runpy.run_path(str(script))["Watch"](os.environ["HL_FOLDER"])
            n = watch.sync(100)
            assert n and watch.sync()==0
            assert watch.playlist.num()==n
            assert watch.texture.get_media_player()==watch.player
            defaults = u.get_default_object(watch.blueprint.generated_class())
            assert defaults.get_editor_property("OrbitPlayer")==watch.player
            assert defaults.get_editor_property("OrbitTexture")==watch.texture
            assert defaults.get_editor_property("OrbitPlaylist")==watch.playlist
            u.log("ORBIT QA blueprint defaults OK")
            assert watch.player.open_playlist_index(watch.playlist,n-1)
            stage = 2
            u.log("ORBIT QA playlist opened")
        elif stage==2:
            if watch.player.is_ready() and not watch.player.is_playing():
                watch.player.play()
            width = watch.texture.get_width()
            height = watch.texture.get_height()
            if width==1280 and height==720 and watch.player.is_playing():
                u.log("ORBIT QA decoded %dx%d on active media texture"%(width,height))
                done = True
    except Exception:
        u.log_error(traceback.format_exc())
        done = True
    if done:
        u.unregister_slate_post_tick_callback(handle)
        if "watch" in globals():
            if hasattr(watch,"player"):
                watch.player.close()
            watch.close()
        u.SystemLibrary.quit_editor()


handle = u.register_slate_post_tick_callback(check)
