"""Explicit one-shot playout of a selected local replay. No automatic network output."""
import sys
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0,str(Path.home()/"BulletTime/director-io"))
import cv2


def play(path, protocol):
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not 0<fps<=240:
        raise ValueError("invalid video")
    if protocol=="NDI":
        import NDIlib as ndi
        if not ndi.initialize():
            raise RuntimeError("NDI runtime unavailable")
        opts = ndi.SendCreate()
        opts.ndi_name = "Orbit Studio Replay"
        opts.clock_video = False
        sender = ndi.send_create(opts)
        if not sender:
            raise RuntimeError("NDI sender failed")
        frame = ndi.VideoFrameV2()
        rate = Fraction(fps).limit_denominator(1001)
        frame.frame_rate_N,frame.frame_rate_D = rate.numerator,rate.denominator
        frame.FourCC = ndi.FOURCC_VIDEO_TYPE_BGRA
    elif protocol=="Spout":
        import SpoutGL
        import glfw
        if not glfw.init():
            raise RuntimeError("GLFW not available")
        glfw.window_hint(glfw.VISIBLE,glfw.FALSE)
        win = glfw.create_window(32,32,"Orbit",None,None)
        if not win:
            raise RuntimeError("OpenGL context failed")
        glfw.make_context_current(win)
        sender = SpoutGL.SpoutSender()
        sender.setSenderName("Orbit Studio Replay")
    else:
        raise ValueError("unknown output")
    count = 0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    start = time.monotonic()
    try:
        while True:
            ok,bgr = cap.read()
            if not ok:
                break
            h,w = bgr.shape[:2]
            pixels = cv2.cvtColor(bgr,cv2.COLOR_BGR2BGRA)
            time.sleep(max(0,start+count/fps-time.monotonic()))
            if protocol=="NDI":
                frame.data = pixels
                frame.xres,frame.yres = w,h
                frame.line_stride_in_bytes = w*4
                ndi.send_send_video_v2(sender,frame)
            elif not sender.sendImage(pixels,w,h,0x80E1,False,0):
                raise RuntimeError("Spout send failed")
            count += 1
        if not count or (total>0 and count!=total):
            raise RuntimeError("incomplete playback")
        time.sleep(1/fps)
        print(protocol,count)
    finally:
        cap.release()
        if protocol=="NDI":
            ndi.send_destroy(sender)
            ndi.destroy()
        else:
            sender.releaseSender()
            glfw.destroy_window(win)
            glfw.terminate()


if __name__=="__main__":
    play(Path(sys.argv[2]),sys.argv[1])
