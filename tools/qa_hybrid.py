"""Hardware-free end-to-end check with real H.264/RTSP, FreeD UDP and FFmpeg."""
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.check_canon_rtsp import send
from bt import mock_capture
from bt.canon import Hybrid,save_pair
from bt.freed import Receiver
from bt.live_quality import QualityWindow
from bt.take_review import scan
from bt.__main__ import main as run


def telemetry(port,stop):
    raw = bytearray(29)
    raw[:2] = bytes([209,7])
    raw[20:23] = (850).to_bytes(3,"big")
    raw[28] = (64-sum(raw))%256
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        while not stop.wait(.015):
            sock.sendto(raw,("127.0.0.1",port))


def collect(folder):
    video = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
        "testsrc2=size=160x90:rate=15","-t","1","-c:v","libx264","-threads","1",
        "-tune","zerolatency","-f","h264","-"])
    units = [n for n in re.split(b"\\x00\\x00\\x00?\\x01",video) if n]
    with socket.socket() as server:
        server.bind(("127.0.0.1",0))
        server.listen()
        def serve():
            try:
                send(server.accept()[0],units)
            except OSError:
                pass
        threading.Thread(target=serve,daemon=True).start()
        source = "rtsp://127.0.0.1:%d/rear"%server.getsockname()[1]
        camera = Hybrid(dict(source=source,x=0,y=0,z=-6,yaw=180,delay=0,tolerance=40),5)
        stop = threading.Event()
        try:
            camera.freed = Receiver("127.0.0.1",0,bind="127.0.0.1")
            port = camera.freed.sock.getsockname()[1]
            camera.cfg["freed_port"] = port
            threading.Thread(target=telemetry,args=(port,stop),daemon=True).start()
            deadline = time.monotonic()+12
            while len(camera.snapshot())<15:
                if time.monotonic()>deadline:
                    raise RuntimeError("RTSP input timeout. Check FFmpeg and BT_DIRECTOR_PYTHON.")
                time.sleep(.05)
            q = QualityWindow(camera)
            start = time.monotonic()
            ticks = []
            for i in range(61):
                stamp = start+i/30
                time.sleep(max(0,stamp-time.monotonic()))
                if 15<=i<20:
                    continue
                ticks.append(SimpleNamespace(received=stamp))
                q.submit(len(ticks),stamp)
                q.measure(time.monotonic())
            time.sleep(.45)
            quality = q.measure(time.monotonic())
            rear,poses = camera.snapshot(),camera.freed.snapshot()
        finally:
            stop.set()
            camera.close()
    take = mock_capture.generate(folder/"take",frames=len(ticks),fps=30,width=192,height=108)
    report = save_pair(take.root,ticks,25,rear,camera.cfg,poses)
    good = sum(r.usable(True,True) for r in scan(take,report))
    print("recorded",report["matched"],"paired,",good,"usable with FreeD,",report["reused"],"reused")
    assert good>=50 and report["reused"]>=20 and quality["long_intervals"]==1,quality
    return quality


def main(folder):
    folder.mkdir(parents=True,exist_ok=False)
    quality = collect(folder)
    out = folder/"export"
    assert run(["highlight","--take",str(folder/"take"),"--mode","hybrid",
                "--freeze","25","--out",str(out)])==0
    timing = json.loads((out/"timing.json").read_text())
    path = str(out/"Highlight.mp4")
    probe = json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-count_frames","-show_entries","stream=width,height,nb_read_frames,avg_frame_rate",
        "-of","json",path]))["streams"][0]
    assert int(probe["nb_read_frames"])==timing["output_frames"]
    assert (probe["width"],probe["height"],probe["avg_frame_rate"])==(1280,720,"30/1")
    gaps = [c for c in timing["cuts"] if c["kind"]=="gap"]
    assert len(gaps)==5
    pixels = subprocess.check_output(["ffmpeg","-v","error","-i",path,"-vf","scale=1:1",
                                      "-f","rawvideo","-pix_fmt","rgb24","-"])
    for gap in gaps:
        i = 3*gap["start"]
        assert max(pixels[i:i+3])<50
    result = dict(quality=quality,video=probe,source_gaps=len(gaps),output_gaps=timing["gap_frames"])
    (folder/"result.json").write_text(json.dumps(result,indent=2))
    print(result)


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve())
