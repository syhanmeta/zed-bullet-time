"""Read-only playback into the same localhost ORB1 receiver as LIVE."""
import bisect
import math
import time

from PIL import Image

from .take_review import read_rear
from .ue_live import Bridge, encode, preview


def playback_index(times,start,seconds):
    return max(start,bisect.bisect_right(times,times[start]+seconds*1000)-1)


def lens_inputs(fd):
    if not isinstance(fd,dict):
        return None
    for k,limit in (("camera_id",255),("zoom",0xffffff),("focus",0xffffff)):
        if type(fd.get(k)) is not int or not 0<=fd[k]<=limit:
            return None
    for k,limit in (("pan",170),("tilt",90),("roll",180)):
        if type(fd.get(k)) not in (float,int) or not -limit<=fd[k]<=limit:
            return None
    return {k:fd[k] for k in ("camera_id","zoom","focus","pan","tilt","roll")}


def valid_mount(mount):
    # Old recordings lack tilt_bias. Never silently assume a level encoder.
    return isinstance(mount,dict) and all(type(mount.get(k)) in (float,int)
        and -limit<=mount[k]<=limit for k,limit in
        (("x",1000),("y",1000),("z",1000),("yaw",360),("tilt_bias",10)))


def render(take,info,index,projection):
    cam = take.cameras[0]
    front = Image.fromarray(take.read_rgb(cam.id,index))
    if front.size!=(cam.width,cam.height):
        raise ValueError("RGB size mismatch")
    rear,status = read_rear(take,info,index)
    meta = dict(source="review",frame=index,ack_version=1,freed=None,skew_ms=None,
                rear_status=status,lens_state="no_rear")
    if rear is not None:
        row = info["frames"][index]
        mount = info.get("mount")
        fd = lens_inputs(row.get("freed"))
        meta.update(skew_ms=row["skew_ms"],freed=fd,lens_state="raw")
        if projection:
            if valid_mount(mount):
                rear,meta["camera"],meta["lens_state"] = projection.apply(rear,fd,mount)
            else:
                meta["lens_state"] = "no_mount"
    return meta,preview(front),preview(rear) if rear is not None else b""


class Replay(Bridge):
    def __init__(self,take,info,projection=None,port=19858):
        self.take,self.info = take,info
        self.sequence = 0
        self.first = 1
        self.requested = self.cached = self.result = None
        self.last = -math.inf
        super().__init__(port=port,projection=projection)

    def show(self,index):
        now = time.monotonic()
        if self.requested!=index:
            self.requested = index
            self.first = self.sequence+1
            self.last = -math.inf
        if self.connected and now-self.last>=.2:
            self.sequence += 1
            self.pending.append((self.sequence,now,index))
            self.last = now

    def prepare(self,index):
        if self.cached!=index:
            try:
                self.result = render(self.take,self.info,index,self.projection)
            except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,Image.DecompressionBombError):
                self.result = (dict(source="review",frame=index,ack_version=1,freed=None,
                    skew_ms=None,lens_state="file_error"),preview(Image.new("RGB",(640,360))),b"")
            self.cached = index
        return self.result

    def build_packet(self,sequence,stamp,prepared):
        meta,front,rear = prepared
        self.lens_state = meta["lens_state"]
        return encode(dict(meta,sequence=sequence,monotonic=stamp),front,rear)

    def status(self):
        if not self.connected:
            return "UE 연결 대기"
        receipt = self.receipts.status(time.monotonic())
        if receipt["state"]=="stale":
            return "UE 응답 지연"
        if receipt.get("sequence",0)<self.first:
            return "UE 표시 대기"
        if self.lens_state=="file_error":
            return "정면 파일 오류 · 검정 화면"
        text = "UE 확인  #%d · "%self.requested
        if not receipt["rear"]:
            return text+"정면만"
        if receipt["camera"]:
            return text+"전후면 + 카메라"
        return text+{"no_mount":"설치값 없음","no_pose":"자세 없음","lens_mismatch":"렌즈 불일치",
                     "pose_range":"자세 범위 확인","ready":"카메라 수신 꺼짐"}.get(self.lens_state,"전후면")
