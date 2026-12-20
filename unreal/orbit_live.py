"""Run via 'py .../orbit_live.py' in UE 5.8 Editor. Run again to disconnect."""
import builtins
import json
import select
import socket
import struct
import threading
import time
from collections import deque

import unreal


def read_exact(sock,n):
    buf = bytearray()
    while len(buf)<n:
        part = sock.recv(n-len(buf))
        if not part:
            raise EOFError()
        buf.extend(part)
    return bytes(buf)


def receive(sock):
    magic,m,a,b = struct.unpack("!4sIII",read_exact(sock,16))
    if magic!=b"ORB1" or not 0<m<=8192 or not 0<a<=1048576 or b>1048576:
        raise ValueError("invalid Orbit preview")
    return json.loads(read_exact(sock,m)),read_exact(sock,a),read_exact(sock,b)


class Orbit:
    def __init__(self):
        self.queue = deque(maxlen=1)
        self.receipts = deque(maxlen=32)
        self.session = 0
        self.stop = threading.Event()
        self.targets = []
        self.world = None
        self.meta = {}
        self.count = 0
        self.last = 0
        self.handle = unreal.register_slate_post_tick_callback(self.tick)
        threading.Thread(target=self.reader,daemon=True).start()

    def reader(self):
        while not self.stop.is_set():
            try:
                with socket.create_connection(("127.0.0.1",19858),timeout=1) as sock:
                    sock.settimeout(4)
                    sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    self.session += 1
                    self.receipts.clear()
                    while not self.stop.is_set():
                        while self.receipts:
                            session,ack = self.receipts.popleft()
                            if session==self.session:
                                sock.sendall(ack)
                        if select.select([sock],[],[],.003)[0]:
                            meta,front,rear = receive(sock)
                            self.queue.append((self.session,time.monotonic(),meta,front,rear))
            except (OSError,EOFError,ValueError):
                self.stop.wait(.5)

    def clear(self):
        for target in self.targets:
            unreal.RenderingLibrary.clear_render_target2d(self.world,target)
        self.meta = {}
        self.last = 0

    def tick(self,dt):
        lib = unreal.RenderingLibrary
        try:
            world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
            if world is None:
                return
            if world!=self.world:
                self.world = world
                self.targets = []
                self.meta = {}
            if not self.queue:
                if self.last and time.monotonic()-self.last>.75:
                    self.clear()
                return
            session,arrived,meta,front,rear = self.queue.pop()
            if session!=self.session or time.monotonic()-arrived>.75:
                self.clear()
                return
            if not self.targets:
                self.targets = [lib.create_render_target2d(world,640,360,unreal.TextureRenderTargetFormat.RTF_RGBA8) for _ in range(2)]
            for target,data in zip(self.targets,(front,rear)):
                lib.clear_render_target2d(world,target)
                if not data:
                    continue
                texture = lib.import_buffer_as_texture2d(world,data)
                if not texture:
                    raise ValueError("JPEG import failed")
                canvas,size,ctx = lib.begin_draw_canvas_to_render_target(world,target)
                try:
                    canvas.draw_texture(texture,unreal.Vector2D(0,0),size,unreal.Vector2D(0,0),
                                        unreal.Vector2D(1,1),unreal.LinearColor(1,1,1,1),
                                        unreal.BlendMode.BLEND_OPAQUE,0,unreal.Vector2D(0,0))
                finally:
                    lib.end_draw_canvas_to_render_target(world,ctx)
            self.meta = dict(meta,matched=bool(rear))
            self.last = time.monotonic()
            self.count += 1
            if meta.get("ack_version")==1:
                flags = (1 if rear else 0) | (2 if rear and meta.get("freed") else 0)
                self.receipts.append((session,struct.pack("!4sQB",b"ORA1",meta["sequence"],flags)))
            if self.count==1:
                unreal.log("Orbit Studio received live video")
        except Exception as exc:
            unreal.log_error("Orbit Studio receiver: "+repr(exc))
            self.close()

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        unreal.unregister_slate_post_tick_callback(self.handle)
        if self.targets:
            self.clear()
        self.targets = []
        self.world = None


if getattr(builtins,"orbit_live",None) and not builtins.orbit_live.stop.is_set():
    builtins.orbit_live.close()
    unreal.log("Orbit Studio disconnected")
else:
    builtins.orbit_live = Orbit()
    unreal.log("Orbit Studio waiting on localhost 19858")
