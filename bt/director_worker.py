"""Bounded async bridge to the optional detector environment."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading

TOOLS = Path(__file__).resolve().parents[1]/"tools"


def court_weights():
    if "BT_COURT_WEIGHTS" in os.environ:
        return Path(os.environ["BT_COURT_WEIGHTS"]).resolve()
    default = TOOLS/"court_net.npz"
    local = TOOLS.parent/"captures"/"ebard"/"run1"/"court_net.npz"
    return local if not default.is_file() and local.is_file() else default


def role_weights():
    default = TOOLS.parent/"captures"/"ebard"/"roles1"/"roles.npz"
    return Path(os.environ.get("BT_ROLE_WEIGHTS",default)).resolve()


def worker(script,*args,**kwargs):
    env = dict(os.environ)
    env.pop("PYTHONPATH",None)
    if "--court" in args:
        env["BT_COURT_WEIGHTS"] = str(court_weights())
    if "--roles" in args:
        env["BT_ROLE_WEIGHTS"] = str(role_weights())
    python = env.get("BT_DIRECTOR_PYTHON","D:/ComfyUI/venv/Scripts/python.exe")
    return subprocess.Popen([python,"-u",str(TOOLS/script),*args],env=env,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),**kwargs)


class Detector:
    def __init__(self,court=False):
        self.court = court
        self.pending = queue.Queue(1)
        self.results = queue.Queue(2)
        self.events = queue.Queue(16)
        self.analyst = None
        self.closed = False
        self.proc = worker("director_vision.py",*(["--court"] if court else []),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        threading.Thread(target=self.run,daemon=True).start()

    def submit(self,packet):
        if not self.closed and not self.pending.full():
            try:
                self.pending.put_nowait((packet["seq"],packet["clock"],packet["views"][0]["image"],self.analyst))
            except queue.Full:
                pass

    def run(self):
        from .court import Confirmation
        current = None
        confirm = Confirmation()
        try:
            while not self.closed:
                work = self.pending.get()
                if work is None:
                    break
                seq,clock,image,analyst = work
                self.proc.stdin.write(image+"\n")
                self.proc.stdin.flush()
                row = json.loads(self.proc.stdout.readline())
                if self.court:
                    if current is not analyst:
                        confirm = Confirmation()
                        current = analyst
                    row = confirm.filter(clock,row,getattr(analyst,"rim",None))
                observation = row.pop("court",None)
                if analyst is not None:
                    tracks,ball,event = analyst.update(seq,clock,**row)
                    if event:
                        self.publish((clock,event),self.events)
                    row = (tracks,ball,None,observation) if observation else (tracks,ball,None)
                self.publish((seq,clock,row))
        except (OSError,ValueError):
            if not self.closed:
                self.publish(None)
        finally:
            for stream in (self.proc.stdin, self.proc.stdout):
                try:
                    stream.close()
                except OSError:
                    # Windows may flush a buffered write after terminate() broke the pipe.
                    pass
            self.proc.wait()

    def publish(self, result, target=None):
        target = self.results if target is None else target
        if target.full():
            try:
                target.get_nowait()
            except queue.Empty:
                pass
        target.put_nowait(result)

    def close(self):
        self.closed = True
        try:
            self.pending.put_nowait(None)
        except queue.Full:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
