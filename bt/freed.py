"""FreeD D1 telemetry for one explicitly configured camera."""
from collections import deque
import socket
import threading
import time


def decode(packet):
    if len(packet)!=29 or packet[0]!=0xd1 or sum(packet)%256!=0x40:
        raise ValueError("invalid FreeD D1 packet")
    def signed(i):
        return int.from_bytes(packet[i:i+3],"big",signed=True)
    return dict(camera_id=packet[1],pan=signed(2)/32768,tilt=signed(5)/32768,
                roll=signed(8)/32768,xyz_raw=[signed(i) for i in (11,14,17)],
                zoom=int.from_bytes(packet[20:23],"big"),focus=int.from_bytes(packet[23:26],"big"))


class Receiver:
    def __init__(self,source,port,bind=""):
        self.source = source
        self.samples = deque(maxlen=18000)
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            self.sock.bind((bind,port))
            self.sock.settimeout(.2)
        except OSError:
            self.sock.close()
            raise
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.receive,daemon=True)
        self.thread.start()

    def receive(self):
        while not self.stop.is_set():
            try:
                data,peer = self.sock.recvfrom(256)
                stamp = time.monotonic()
                if peer[0]!=self.source:
                    continue
                packet = decode(data)
            except (socket.timeout,ValueError):
                continue
            except OSError:
                return
            with self.lock:
                self.samples.append((stamp,packet))

    def latest(self):
        with self.lock:
            if self.samples and time.monotonic()-self.samples[-1][0]<.5:
                return self.samples[-1][1]

    def snapshot(self):
        with self.lock:
            return list(self.samples)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=.5)
        self.sock.close()
