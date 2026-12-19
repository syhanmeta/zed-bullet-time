"""Orbit live point cloud for UE 5.8 Editor, with the LiDAR Point Cloud plugin."""
import builtins
from collections import deque
import ipaddress
import json
import struct
import sys
import threading
import time
from urllib import parse,request

import unreal


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class LiveCloud:
    def __init__(self,url):
        target = parse.urlsplit(url)
        if target.scheme!="http" or not ipaddress.ip_address(target.hostname).is_private:
            raise ValueError("Expected a local Orbit Studio room")
        self.url = url.rstrip("/")+"/live/"
        self.stop = threading.Event()
        self.queue = deque(maxlen=1)
        self.frames = 0
        self.meta = {}
        self.actor = None
        self.cloud = unreal.LidarPointCloud()
        self.cloud.set_optimized_for_dynamic_data(True)
        self.last = time.monotonic()
        self.handle = unreal.register_slate_post_tick_callback(self.tick)
        threading.Thread(target=self.reader,daemon=True).start()

    def reader(self):
        client = request.build_opener(request.ProxyHandler({}),NoRedirect())
        seq = 0
        while not self.stop.is_set():
            try:
                with client.open(self.url+str(seq),timeout=2) as response:
                    raw = response.read(2_000_001)
                if not raw:
                    continue
                n, = struct.unpack_from("!I",raw)
                if n>32768 or len(raw)>2_000_000 or (len(raw)-4-n)%10:
                    raise ValueError("Invalid frame")
                meta = json.loads(raw[4:4+n])
                seq = int(meta["seq"])
                self.queue.append((meta,raw[4+n:]))
            except (OSError,ValueError,KeyError,struct.error):
                self.stop.wait(.3)

    def tick(self,dt):
        try:
            if not self.queue:
                if time.monotonic()-self.last>4:
                    unreal.log_warning("Orbit live input stopped")
                    self.close()
                elif self.actor and time.monotonic()-self.last>1:
                    self.actor.set_is_temporarily_hidden_in_editor(True)
                return
            meta,raw = self.queue.pop()
            if self.actor is None:
                subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
                self.actor = subsystem.spawn_actor_from_class(unreal.LidarPointCloudActor,
                             unreal.Vector(0,0,120),unreal.Rotator(),transient=True)
                self.actor.set_actor_label("Orbit Live Stage")
                comp = self.actor.get_component_by_class(unreal.LidarPointCloudComponent)
                comp.set_point_cloud(self.cloud)
                comp.set_editor_property("point_size",2.5)
            self.actor.set_is_temporarily_hidden_in_editor(not raw)
            self.last = time.monotonic()
            if not raw:
                return
            # Bound work per editor tick and keep only the latest received frame.
            step = max(1,(len(raw)//10+5999)//6000)
            points = []
            for i in range(0,len(raw),10*step):
                x,y,z,r,g,b = struct.unpack_from("<hhhBBB",raw,i)
                p = unreal.LidarPointCloudPoint()
                p.location = unreal.Vector3f(x*.1,z*.1,y*.1)
                p.color = unreal.Color(r=r,g=g,b=b,a=255)
                points.append(p)
            self.cloud.set_data(points)
            self.meta = meta
            self.frames += 1
            if self.frames==1:
                unreal.log("Orbit cloud received %d points"%self.cloud.get_num_points())
        except Exception as exc:
            unreal.log_error("Orbit cloud: "+repr(exc))
            self.close()

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        unreal.unregister_slate_post_tick_callback(self.handle)
        if self.actor and unreal.SystemLibrary.is_valid(self.actor):
            unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actor(self.actor)
        self.actor = self.cloud = None


if getattr(builtins,"orbit_cloud",None) and not builtins.orbit_cloud.stop.is_set():
    builtins.orbit_cloud.close()
    unreal.log("Orbit cloud disconnected")
elif len(sys.argv)>1:
    builtins.orbit_cloud = LiveCloud(sys.argv[1])
else:
    unreal.log_warning("Use the UE command from Orbit Studio's live concert panel")
