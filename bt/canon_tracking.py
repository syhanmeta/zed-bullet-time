"""Single writer for XC position and preset commands. No network I/O at startup."""
import math
import time


def parse_ptz(s):
    if s in ("ptz on","ptz off","ptz hold","ptz lost","ptz canon","ptz hybrid","ptz confirm","ptz ping","ptz fixed","ptz native-off"):
        return s
    fields = s.split()
    if len(fields)==4 and fields[:2]==["ptz","manual"]:
        try:
            pan,tilt = map(float,fields[2:])
        except ValueError:
            return None
        if -168<=pan<=168 and -29<=tilt<=89:
            return "ptz manual %.2f %.2f"%(pan,tilt)
    return None


class Driver:
    def __init__(self,hybrid,move=None,recall=None):
        from .canon import canon_move,xc
        self.move = move or canon_move
        self.recall = recall or xc
        self.h = hybrid
        self.native = False
        self.verify = False
        self.previous = None
        self.lost = None
        self.engaged = False

    def position(self,pos):
        if pos is not None:
            self.previous = pos
        self.h.motion = None
        sent = time.monotonic()
        self.move(self.h.cfg,pos)
        if pos is not None:
            self.h.motion = (sent,round(pos[0]*100)/100,round(pos[1]*100)/100,self.h.mode)
        self.previous = pos

    def stop_position(self):
        if self.previous is not None:
            self.position(None)

    def preset(self,on):
        h = self.h
        key = "preset_on" if on else "preset_off"
        self.stop_position()
        h.armed = False
        # A timeout can occur after the camera accepted ON. Keep ownership
        # until OFF has succeeded and the operator has verified the camera.
        self.native = True
        h.mode = "request"
        self.recall(h.cfg,{"p":h.cfg[key]})
        self.native = on
        self.verify = not on
        h.mode = "canon" if on else "verify"
        h.control = "ON requested" if on else "check OFF"

    def stop_all(self):
        self.h.armed = False
        self.lost = None
        self.engaged = False
        if self.native:
            self.preset(False)
        self.stop_position()
        self.h.mode = "verify" if self.verify else "fixed"
        self.h.control = "check OFF" if self.verify else "idle"

    def tick(self,now,cmd=None):
        h = self.h
        preview = h.preview
        live = bool(preview and now-preview[0]<.5)
        configured = bool(h.cfg.get("preset_on") and h.cfg.get("preset_off"))
        if cmd in ("ptz off","ptz fixed") or h.stop.is_set() or getattr(h,'motor_stop',h.stop).is_set():
            self.stop_all()
            return
        if not h.cfg.get("host"):
            return
        if cmd=="ptz native-off" and configured:
            self.preset(False)
            return
        if self.native:
            if h.mode!="fault" and (not live or now-h.heartbeat>2):
                self.stop_all()
            return
        if self.verify:
            if cmd=="ptz confirm" and live:
                self.verify = False
                h.mode,h.control = "fixed","idle"
            return
        if h.mode=="fault":
            return
        if cmd:
            if not live:
                self.stop_all()
                h.control = "no preview"
                return
            if cmd in ("ptz hybrid","ptz canon") and not configured:
                self.stop_all()
                h.control = "no presets"
                return
            if cmd=="ptz canon":
                self.preset(True)
                return
            if cmd.startswith("ptz manual "):
                self.stop_all()
                h.mode = "manual"
                self.position(tuple(map(float,cmd.split()[2:])))
                h.control = "manual"
                return
            if cmd in ("ptz on","ptz hybrid"):
                h.armed = True
                h.mode = "hybrid" if cmd=="ptz hybrid" else "zed"
                self.lost = None
                self.engaged = False
        if h.mode=="manual":
            if not live:
                self.stop_all()
            return
        if not h.armed:
            self.stop_position()
            return
        if not live or (h.mode=="hybrid" and now-h.heartbeat>2):
            self.stop_all()
            return
        aim = h.aim
        if not aim or now-aim[0]>.45:
            self.stop_position()
            h.control = "hold"
            # Only fresh, explicit misses can hand off. Invalid depth, stale
            # inference and mechanical limits must never recall a preset.
            if h.mode=="hybrid" and self.engaged and h.missing is not None and 0<=now-h.missing<.45:
                if self.lost is None:
                    self.lost = now
                elif now-self.lost>=1:
                    self.preset(True)
            else:
                self.lost = None
            return
        self.engaged = True
        self.lost = None
        pos = aim[1]
        if self.previous:
            if abs(pos[0]-self.previous[0])>90:
                self.stop_all()
                h.control = "limit"
                return
            pos = tuple(a+max(-5,min(5,(b-a)*.55)) for a,b in zip(self.previous,pos))
            if math.dist(pos,self.previous)<.4:
                return
        self.position(pos)
        h.control = "tracking"

    def run(self):
        h = self.h
        interrupt = getattr(h,"motor_stop",h.stop)
        while True:
            closing = interrupt.wait(.15) or (interrupt is not h.stop and h.stop.is_set())
            with h.command_lock:
                cmd,h.pending = h.pending,None
                if (cmd and cmd not in ("ptz off","ptz fixed","ptz native-off")
                        and time.monotonic()-h.pending_at >= .45):
                    cmd = "ptz off"
            try:
                self.tick(time.monotonic(),"ptz off" if closing else cmd)
            except Exception:
                h.armed = False
                if h.mode=="request" and cmd not in ("ptz off","ptz fixed","ptz native-off") and not closing:
                    try:
                        self.stop_all()
                    except Exception:
                        pass
                if self.previous is not None:
                    try:
                        self.stop_position()
                    except Exception:
                        pass
                h.control = "XC error"
                h.mode = "fault"
            if closing:
                return
