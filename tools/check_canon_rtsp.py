"""Local RTSP integration fixture. Generates a small H.264 stream with FFmpeg."""
import re
import socket
import struct
import subprocess
import threading
import time

from bt.canon import Hybrid


def send(conn,stream):
    with conn,conn.makefile("rb") as source:
        while True:
            line = source.readline()
            if not line:
                return
            method = line.split()[0]
            headers = {}
            while True:
                line = source.readline().strip()
                if not line:
                    break
                key,value = line.split(b":",1)
                headers[key.lower()] = value.strip()
            reply = b"RTSP/1.0 200 OK\r\nCSeq: "+headers[b"cseq"]+b"\r\n"
            body = b""
            if method==b"OPTIONS":
                reply += b"Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
            if method==b"DESCRIBE":
                reply += b"Content-Type: application/sdp\r\n"
                body = (b"v=0\r\no=- 0 1 IN IP4 127.0.0.1\r\ns=Test\r\nt=0 0\r\n"
                        b"m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=control:track1\r\n")
            if method in (b"SETUP",b"PLAY"):
                reply += b"Session: 12345\r\n"
            if method==b"SETUP":
                reply += b"Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"
            conn.sendall(reply+b"Content-Length: %d\r\n\r\n"%len(body)+body)
            if method==b"PLAY":
                break
        seq,ts = 0,0
        for _ in range(15):
            for nal in stream:
                typ = nal[0]&31
                packet = struct.pack(">BBHII",128,224 if typ in (1,5) else 96,seq,ts,99)+nal
                conn.sendall(b"$\x00"+struct.pack(">H",len(packet))+packet)
                seq += 1
                if typ in (1,5):
                    ts += 6000
                    time.sleep(1/15)


def main():
    stream = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
           "testsrc2=size=160x90:rate=15","-t","1","-c:v","libx264","-threads","1",
           "-tune","zerolatency","-f","h264","-"])
    units = [n for n in re.split(b"\x00\x00\x00?\x01",stream) if n]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        sock.listen()
        def serve():
            try:
                send(sock.accept()[0],units)
            except OSError:
                pass
        threading.Thread(target=serve,daemon=True).start()
        source = "rtsp://127.0.0.1:%d/rear"%sock.getsockname()[1]
        camera = Hybrid(dict(source=source,x=0,y=0,z=-6,yaw=180,delay=0,tolerance=40),2)
        try:
            for _ in range(100):
                if len(camera.snapshot())>=12:
                    break
                time.sleep(.1)
            print("RTSP loopback",camera.state,len(camera.snapshot()))
            assert camera.metadata()["image"] and len(camera.snapshot())>=12
        finally:
            camera.close()


if __name__=="__main__":
    main()
