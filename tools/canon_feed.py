"""Isolated OpenCV RTSP decoder. Read the source via stdin, never print it."""
import struct
import sys
import time

import cv2


def main():
    src = sys.stdin.buffer.readline().decode("utf8").strip()
    live = src.lower().startswith("rtsp://")
    cap = cv2.VideoCapture(src,cv2.CAP_FFMPEG,[
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,4500,cv2.CAP_PROP_READ_TIMEOUT_MSEC,3000])
    if not cap.isOpened():
        return 2
    interval = 1/max(1.,cap.get(cv2.CAP_PROP_FPS))
    deadline = time.monotonic()
    sequence = 0
    while True:
        ok,image = cap.read()
        if not ok:
            if live:
                return 3
            if not cap.set(cv2.CAP_PROP_POS_FRAMES,0):
                return 4
            continue
        if not live:
            time.sleep(max(0.,deadline-time.monotonic()))
            deadline += interval
        stamp = time.monotonic()
        pts = cap.get(cv2.CAP_PROP_POS_MSEC)/1000 if live else sequence*interval
        sequence += 1
        h,w = image.shape[:2]
        if w>1920:
            image = cv2.resize(image,(1920,round(h*1920/w)),interpolation=cv2.INTER_AREA)
        ok,data = cv2.imencode(".jpg",image,[cv2.IMWRITE_JPEG_QUALITY,89])
        if ok:
            sys.stdout.buffer.write(struct.pack("<ddI",stamp,pts,data.size))
            sys.stdout.buffer.write(data.tobytes())
            sys.stdout.buffer.flush()


if __name__=="__main__":
    sys.exit(main())
