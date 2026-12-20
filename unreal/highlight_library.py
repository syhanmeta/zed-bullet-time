"""UE 5.8 editor. Run py ".../highlight_library.py" ".../Highlights" to toggle."""
import builtins
import re
import sqlite3
import sys
import time
from pathlib import Path

import unreal as u


def asset(cls,factory,name,folder):
    path = folder+"/"+name
    lib = u.EditorAssetLibrary
    obj = lib.load_asset(path) if lib.does_asset_exist(path) else None
    if not obj:
        obj = u.AssetToolsHelpers.get_asset_tools().create_asset(name,folder,cls,factory())
    if not isinstance(obj,cls):
        raise RuntimeError("Cannot use "+path)
    return obj


def player_blueprint(dest,player,texture,playlist):
    """Create once. Never recompile an operator's edited Blueprint."""
    name = "BP_HighlightPlayer"
    path = dest+"/"+name
    lib = u.EditorAssetLibrary
    if lib.does_asset_exist(path):
        return lib.load_asset(path)
    factory = u.BlueprintFactory()
    factory.set_editor_property("parent_class",u.Actor)
    bp = u.AssetToolsHelpers.get_asset_tools().create_asset(name,dest,u.Blueprint,factory)
    editor = u.BlueprintEditorLibrary
    values = dict(OrbitPlayer=player,OrbitTexture=texture,OrbitPlaylist=playlist)
    for key,value in values.items():
        pin = editor.get_object_reference_type(value.get_class())
        if not editor.add_member_variable(bp,key,pin):
            raise RuntimeError("Cannot add "+key)
    editor.compile_blueprint(bp)
    defaults = u.get_default_object(bp.generated_class())
    for key,value in values.items():
        defaults.set_editor_property(key,value)
        if defaults.get_editor_property(key)!=value:
            raise RuntimeError("Cannot bind "+key)
    if not lib.save_loaded_asset(bp,False):
        raise RuntimeError("Player Blueprint save failed")
    return bp


class Watch:
    def __init__(self,folder):
        if not u.SystemLibrary.get_engine_version().startswith("5.8."):
            raise RuntimeError("Orbit requires UE 5.8")
        self.folder = Path(folder).resolve()
        self.db = sqlite3.connect((self.folder/"library.sqlite").as_uri()+"?mode=ro",uri=True,timeout=.05)
        self.db.row_factory = sqlite3.Row
        self.cache = {}
        self.next = 0
        self.handle = None
        self.playlist = None
        self.disabled = False
        self.lease = None

    def sync(self,limit=4):
        if self.lease is None:
            import msvcrt
            dest = Path(u.Paths.convert_relative_path_to_full(u.Paths.project_saved_dir()))
            lease = (dest/"OrbitHighlights.lock").open("a+b")
            lease.seek(0)
            try:
                msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                lease.close()
                return 0
            self.lease = lease
        rows = self.db.execute("""SELECT c.id,c.title,c.game,c.event,c.mode,c.frame,
            count(p.token) AS plays,max(p.ended) AS aired FROM clips c
            JOIN plays p ON p.clip=c.id GROUP BY c.id ORDER BY min(p.ended),c.id""").fetchall()
        changed = 0
        for r in rows:
            key = r["id"]
            if not re.fullmatch("[0-9a-f]{32}",key) or self.cache.get(key)==tuple(r):
                continue
            movie = self.folder/(key+".mp4")
            if not movie.is_file():
                continue
            dest = "/Game/OrbitHighlights"
            lib = u.EditorAssetLibrary
            source = asset(u.FileMediaSource,u.FileMediaSourceFactoryNew,"HL_"+key,dest)
            source.set_file_path(movie.as_posix())
            for name in ("title","game","event","mode","frame","plays","aired"):
                lib.set_metadata_tag(source,"Orbit_"+name,str(r[name]))
            if not lib.save_loaded_asset(source,False):
                raise RuntimeError("Media save failed")
            label = asset(u.PrimaryAssetLabel,u.DataAssetFactory,"DA_Highlight_"+key,dest)
            label.set_editor_property("explicit_assets",[source])
            for name in ("title","game","event","mode","frame","plays","aired"):
                lib.set_metadata_tag(label,"Orbit_"+name,str(r[name]))
            if not lib.save_loaded_asset(label,False):
                raise RuntimeError("Data asset save failed")
            if not self.playlist:
                self.playlist = asset(u.MediaPlaylist,u.MediaPlaylistFactoryNew,"PL_Aired",dest)
                player = asset(u.MediaPlayer,u.MediaPlayerFactoryNew,"MP_Highlight",dest)
                texture = asset(u.MediaTexture,u.MediaTextureFactoryNew,"MT_Highlight",dest)
                if texture.get_media_player()!=player:
                    texture.set_editor_property("media_player",player)
                if not lib.save_loaded_asset(player,False) or not lib.save_loaded_asset(texture,False):
                    raise RuntimeError("Player or texture save failed")
                self.player,self.texture = player,texture
                self.blueprint = player_blueprint(dest,player,texture,self.playlist)
            pl = self.playlist
            if not any(pl.get(i)==source for i in range(pl.num())):
                pl.modify()
                if not pl.add(source):
                    raise RuntimeError("Playlist append failed")
            if not lib.save_loaded_asset(pl,False):
                raise RuntimeError("Playlist save failed")
            self.cache[key] = tuple(r)
            changed += 1
            if changed>=limit:
                break
        return changed

    def tick(self,dt):
        now = time.monotonic()
        if self.disabled or now<self.next:
            return
        self.next = float('inf')
        try:
            n = self.sync()
            if n:
                u.log("Orbit updated %d aired highlight(s)"%n)
        except sqlite3.OperationalError as exc:
            u.log_warning(str(exc))
        except Exception as exc:
            u.log_error("Orbit highlight sync: "+repr(exc))
            self.close()
        finally:
            self.next = time.monotonic()+2

    def close(self):
        if self.handle is not None:
            u.unregister_slate_post_tick_callback(self.handle)
            self.handle = None
        self.disabled = True
        self.db.close()
        if self.lease:
            self.lease.close()
            self.lease = None


def toggle(folder):
    old = getattr(builtins,"orbit_highlights",None)
    if old and old.handle is not None:
        old.close()
        u.log("Orbit highlight sync stopped")
        return
    watcher = Watch(folder)
    builtins.orbit_highlights = watcher
    watcher.handle = u.register_slate_post_tick_callback(watcher.tick)
    u.log("Orbit highlight sync enabled")


if __name__=="__main__":
    toggle(sys.argv[1])
