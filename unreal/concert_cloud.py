"""Orbit live point cloud for UE 5.8 Editor, with the LiDAR Point Cloud plugin."""
import builtins
from collections import deque
import ipaddress
import json
import struct
import sys
from pathlib import Path
import runpy
import math
import threading
import time
from urllib import parse,request

import unreal


stage = runpy.run_path(str(Path(__file__).with_name("concert_stage.py")))


sound = runpy.run_path(str(Path(__file__).with_name("concert_audio.py")))


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class LiveCloud:
    def __init__(self,url,view="raw",radius=1.4,spatial=False):
        if (view not in ("raw","orbit") and view not in stage["VIEWS"]) or not .4<=radius<=4:
            raise ValueError("Invalid stage view or radius")
        self.view,self.radius = view,radius
        self.scenery = self.background = self.original = None
        target = parse.urlsplit(url)
        if target.scheme!="http" or not ipaddress.ip_address(target.hostname).is_private:
            raise ValueError("Expected a local Orbit Studio room")
        self.url = url.rstrip("/")+"/live/"
        self.stop = threading.Event()
        self.queue = deque(maxlen=16 if spatial else 1)
        self.listener = None
        self.frames = 0
        self.meta = {}
        self.actor = None
        self.cloud = unreal.LidarPointCloud()
        self.cloud.set_optimized_for_dynamic_data(True)
        if spatial:
            self.listener = sound["Listener"](request.build_opener(request.ProxyHandler({}),NoRedirect()),
                                               url.rstrip("/")+"/")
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

    def aim(self,view):
        self.view = view
        if view=="orbit":
            self.angle = 0.0
            view = "front"
        self.place(stage["VIEWS"][view])

    def place(self,position):
        eye = unreal.Vector(*position)
        editor = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        if self.original is None:
            self.original = editor.get_level_viewport_camera_info()
        target = unreal.Vector(0,0,120)
        eye = unreal.Vector(eye.x,eye.y,eye.z+120)
        editor.set_level_viewport_camera_info(eye,unreal.MathLibrary.find_look_at_rotation(eye,target))

    def decorate(self,subsystem):
        self.scenery = subsystem.spawn_actor_from_class(unreal.LidarPointCloudActor,
                        unreal.Vector(0,0,120),unreal.Rotator(),transient=True)
        self.scenery.set_actor_label("Orbit LED Arena")
        self.background = unreal.LidarPointCloud()
        self.background.set_data(self.convert(stage["venue"]()))
        comp = self.scenery.get_component_by_class(unreal.LidarPointCloudComponent)
        comp.set_point_cloud(self.background)
        comp.set_editor_property("point_size",1.0)
        self.aim(self.view)

    @staticmethod
    def convert(rows):
        points = []
        for x,y,z,r,g,b in rows:
            p = unreal.LidarPointCloudPoint()
            p.location = unreal.Vector3f(x,y,z)
            p.color = unreal.Color(r=r,g=g,b=b,a=255)
            points.append(p)
        return points

    def tick(self,dt):
        try:
            if self.actor and not unreal.SystemLibrary.is_valid(self.actor):
                self.close()
                return
            if self.view=="orbit" and self.actor:
                self.angle += math.tau*min(dt,.25)/12
                self.place((340*math.sin(self.angle),340*math.cos(self.angle),22))
            if self.listener:
                if self.listener.error:
                    unreal.log_warning("Orbit audio: "+self.listener.error)
                    self.listener.close()
                    self.listener = None
                else:
                    pos,rot = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_level_viewport_camera_info()
                    yaw = math.radians(rot.yaw)
                    center = next(iter(self.meta.get("tracks",{}).values()),[0,0,0])
                    self.listener.level = sound["gains"]((pos.x,pos.y,pos.z),(-math.sin(yaw),math.cos(yaw),0),
                        (center[0]*100,center[2]*100,120+center[1]*100))
            if not self.queue:
                if time.monotonic()-self.last>4:
                    unreal.log_warning("Orbit live input stopped")
                    self.close()
                elif self.actor and time.monotonic()-self.last>1:
                    self.actor.set_is_temporarily_hidden_in_editor(True)
                return
            if self.listener and self.listener.origin is not None:
                due = time.monotonic()-self.listener.origin-self.listener.delay
                if self.queue[0][0]["t"]>due:
                    return
                meta,raw = self.queue.popleft()
                while self.queue and self.queue[0][0]["t"]<=due:
                    meta,raw = self.queue.popleft()
            else:
                meta,raw = self.queue.pop()
                while self.queue and self.queue[0][0]["seq"]<=meta["seq"]:
                    self.queue.popleft()
            if self.actor is None:
                subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
                self.actor = subsystem.spawn_actor_from_class(unreal.LidarPointCloudActor,
                             unreal.Vector(0,0,120),unreal.Rotator(),transient=True)
                self.actor.set_actor_label("Orbit Live Stage")
                comp = self.actor.get_component_by_class(unreal.LidarPointCloudComponent)
                comp.set_point_cloud(self.cloud)
                comp.set_editor_property("point_size",2.5 if self.view=="raw" else 1.85)
                if self.view!="raw":
                    self.decorate(subsystem)
            self.actor.set_is_temporarily_hidden_in_editor(not raw)
            self.last = time.monotonic()
            if not raw:
                return
            # Bound work per editor tick and keep only the latest received frame.
            if self.view=="raw":
                step = max(1,math.ceil(len(raw)/60000))
                rows = ((x*.1,z*.1,y*.1,r,g,b) for x,y,z,r,g,b in
                        (struct.unpack_from("<hhhBBB",raw,i) for i in range(0,len(raw),10*step)))
            else:
                rows = list(stage["performers"](raw,self.radius))
                if not rows:
                    self.actor.set_is_temporarily_hidden_in_editor(True)
                    return
                rows = rows[::math.ceil(len(rows)/12000)]
            points = self.convert(rows)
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
        if self.listener:
            self.listener.close()
        unreal.unregister_slate_post_tick_callback(self.handle)
        for actor in (self.actor,self.scenery):
            if actor and unreal.SystemLibrary.is_valid(actor):
                unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actor(actor)
        if self.original:
            unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).set_level_viewport_camera_info(*self.original)
        self.scenery = self.background = None
        self.actor = self.cloud = None


if getattr(builtins,"orbit_cloud",None) and not builtins.orbit_cloud.stop.is_set():
    builtins.orbit_cloud.close()
    unreal.log("Orbit cloud disconnected")
elif len(sys.argv)>1:
    builtins.orbit_cloud = LiveCloud(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else "raw",
                                     float(sys.argv[3]) if len(sys.argv)>3 else 1.4,
                                     len(sys.argv)>4 and sys.argv[4]=="spatial")
else:
    unreal.log_warning("Use the UE command from Orbit Studio's live concert panel")
