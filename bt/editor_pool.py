"""Single producer, dedicated local Unreal session. Never attach to a user's editor."""
import json
import os
from pathlib import Path
import subprocess
import time
import uuid


def dispatch(folder, out, command, env):
    pool = Path(folder).resolve()
    pool.mkdir(exist_ok=True,parents=True)
    ready = pool/"ready"
    proc = None
    if not ready.exists() or time.time()-ready.stat().st_mtime > 8:
        pool = pool/uuid.uuid4().hex
        pool.mkdir()
        link = Path(folder)/"session"
        link.write_text(pool.name,encoding="ascii")
        ready = pool/"ready"
        env["BT_POOL_DIR"] = str(pool)
        proc = subprocess.Popen(command,env=env,stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL)
    ticket = uuid.uuid4().hex
    deadline = time.monotonic()+1800
    submitted = False
    while time.monotonic()<deadline:
        done = pool/(ticket+".done")
        if done.exists():
            status = json.loads(done.read_text(encoding="utf8"))
            if status.get("error"):
                raise RuntimeError(status["error"])
            return
        if proc and proc.poll() is not None:
            raise RuntimeError("UE exited before completion")
        if not submitted and ready.exists():
            temp = pool/(ticket+".tmp")
            temp.write_text(str(out.resolve()),encoding="utf8")
            temp.rename(pool/(ticket+".job"))
            submitted = True
        if submitted and (pool/"stopped").exists():
            raise RuntimeError("UE session has ended")
        time.sleep(.25)
    raise RuntimeError("UE session timed out")


def submit(folder, out, command, env):
    base = Path(folder)
    link = base/"session"
    if link.exists():
        name = link.read_text(encoding="ascii")
        if len(name)==32 and name.isalnum():
            ready = base/name/"ready"
            if ready.exists() and time.time()-ready.stat().st_mtime < 8:
                return dispatch(base/name,out,command,env)
    return dispatch(base,out,command,env)
