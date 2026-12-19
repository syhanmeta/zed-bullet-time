"""Offline CR-N300 setup checks. Only copy numeric results into the report."""
import math
from types import SimpleNamespace
from threading import Event
from urllib.parse import urlsplit

from .canon import angles,validate
from .canon_tracking import Driver


def example():
    return dict(source="rtsp://192.0.2.1/example",host="192.0.2.1",delay=0,tolerance=40,
                x=0,y=0,z=-6,yaw=180,preset_on=7,preset_off=8)


def rehearse(config,point):
    cfg = validate(config)
    target = tuple(float(v) for v in point)
    if len(target)!=3 or not all(math.isfinite(v) and abs(v)<=1000 for v in target):
        raise ValueError("대상 좌표를 확인하세요.")
    result = []
    def check(state,title,detail):
        result.append((state,title,detail))
    check("ok","영상 입력","RTSP 형식 확인" if cfg["source"].lower().startswith("rtsp://") else "파일 재생")
    if cfg.get("host"):
        same = urlsplit(cfg["source"]).hostname==cfg["host"]
        check("ok" if same else "warn","제어 주소","영상과 XC 주소 일치" if same else "영상과 XC가 같은 카메라인지 확인")
    else:
        check("warn","제어 주소","XC 주소 없음 · 영상만 사용")
    check("info","FreeD",f'UDP {cfg["freed_port"]} · {cfg["freed_delay"]:g} ms' if cfg["freed_port"] else "사용 안 함")
    aim = angles(cfg,target)
    check("ok" if aim else "warn","대상 예상각",
          "팬 %+.2f°   틸트 %+.2f°"%aim if aim else "너무 가깝거나 각도 범위를 벗어남")
    if not cfg["preset_on"]:
        check("warn","내장 추적","시작·종료 프리셋 미설정 · 인계 모의 실행 생략")
        return result
    check("info","프리셋",f'시작 {cfg["preset_on"]}  /  종료 {cfg["preset_off"]} · 기기 연결은 별도 확인')
    if not aim:
        return result

    # The simulation never builds a Hybrid (no feed, sockets or worker).
    # The driver has no real camera address, and both outputs go to memory.
    calls = []
    rig = SimpleNamespace(cfg=dict(host="offline",preset_on=cfg["preset_on"],preset_off=cfg["preset_off"]),
                          stop=Event(),mode="fixed",armed=False,missing=None,preview=None,aim=None)
    driver = Driver(rig,move=lambda _,pos:calls.append("stop" if pos is None else "move"),
                    recall=lambda _,params:calls.append(params["p"]))
    def step(t,command=None,seen=True,preview=True):
        rig.heartbeat = t
        rig.preview = (t,True) if preview else None
        rig.aim = (t,aim) if seen else None
        rig.missing = None if seen else t
        driver.tick(t,command)
    step(0,"ptz hybrid")
    step(.1,seen=False)
    step(.4,seen=False)
    step(.7)
    ok = calls==["move","stop","move"]
    check("ok" if ok else "fail","짧은 소실","ZED 재추적 · 프리셋 미호출" if ok else "재추적 실패")
    for i in range(7):
        step(1+i*.2,seen=False)
    ok = calls[3:]==["stop",cfg["preset_on"]] and rig.mode=="canon"
    check("ok" if ok else "fail","1초 이상 소실","이동 정지 → 시작 요청 1회" if ok else "인계 실패")
    step(2.4,preview=False)
    step(2.6,"ptz manual 5 0")
    ok = calls[5:]==[cfg["preset_off"]] and rig.mode=="verify"
    check("ok" if ok else "fail","후면 신호 단절","종료 요청 · 수동 이동 잠금" if ok else "종료 잠금 실패")
    step(2.8,"ptz confirm")
    check("ok" if rig.mode=="fixed" else "fail","OFF 확인 후","구도 고정" if rig.mode=="fixed" else "복귀 실패")
    return result
