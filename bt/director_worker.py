"""Bounded async bridge to the optional detector environment."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
from collections import deque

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
        self.lock = threading.Lock()
        self.timings = deque(maxlen=100)
        self.replaced = 0
        self.proc = worker("director_vision.py","--live",*(["--court"] if court else []),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        threading.Thread(target=self.run,daemon=True).start()

    def submit(self,packet):
        with self.lock:
            if self.closed:
                return
            work = packet["seq"],packet["clock"],packet["views"][0]["image"],self.analyst
            if self.pending.full():
                try:
                    self.pending.get_nowait()
                    self.replaced += 1
                except queue.Empty:
                    pass
            self.pending.put_nowait(work)

    def performance(self):
        with self.lock:
            samples = list(self.timings)
            replaced = self.replaced
        if len(samples)<2:
            return 0.,0.,replaced
        elapsed = samples[-1][0]-samples[0][0]
        delays = sorted(d for _,d in samples)
        return (len(samples)-1)/max(elapsed,.001),delays[(95*len(delays)-1)//100],replaced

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
                finished = time.monotonic()
                with self.lock:
                    self.timings.append((finished,max(0.,finished-clock)*1000))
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
        with self.lock:
            self.closed = True
            try:
                self.pending.put_nowait(None)
            except queue.Full:
                pass
        if self.proc.poll() is None:
            self.proc.terminate()
