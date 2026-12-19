"""Estimate constant encoder offsets at a surveyed, level PTZ mount."""
import math
from statistics import median

from .canon import angles


def wrap(degrees):
    return (degrees+180)%360-180


def fit(mount,rows):
    """Three reference targets plus one independent checkpoint. No I/O."""
    if len(rows)!=4 or any(len(row)!=5 for row in rows):
        raise ValueError("기준점 3개와 검증점 1개를 입력하세요.")
    try:
        cfg = {k:float(mount[k]) for k in ("x","y","z","yaw","tilt_bias")}
        samples = [tuple(map(float,row)) for row in rows]
    except (TypeError,ValueError,KeyError,OverflowError) as exc:
        raise ValueError("설치값과 네 지점의 좌표·실측각을 숫자로 입력하세요.") from exc
    if (not all(math.isfinite(v) and abs(v)<=1000 for v in cfg.values()) or
            abs(cfg["yaw"])>360 or abs(cfg["tilt_bias"])>10):
        raise ValueError("설치 위치와 팬·틸트 기준값을 확인하세요.")
    errors = []
    for i,row in enumerate(samples):
        point,pan,tilt = row[:3],row[3],row[4]
        if not all(math.isfinite(v) and abs(v)<=1000 for v in row) or not (-168<=pan<=168 and -29<=tilt<=89):
            raise ValueError(f"{i+1}번의 좌표 또는 실측각이 범위를 벗어났습니다.")
        if any(math.dist(point,other[:3])<.1 for other in samples[:i]):
            raise ValueError("지점이 겹칩니다. 검증점도 다른 위치를 사용하세요.")
        pred = angles(cfg,point)
        if pred is None:
            raise ValueError(f"{i+1}번의 예상각이 이동 범위를 벗어납니다. 설치값을 확인하세요.")
        errors.append((wrap(pan-pred[0]),tilt-pred[1]))
    pans = [s[3] for s in samples[:3]]
    if max(pans)-min(pans)<10:
        raise ValueError("기준점 3개의 팬 범위를 10° 이상으로 넓히세요.")
    dp,dt = (median(v) for v in zip(*errors[:3]))
    if max(abs(dp),abs(dt),abs(cfg["tilt_bias"]+dt))>10.00001:
        raise ValueError("보정량이 10°를 초과합니다. 축 방향과 설치값을 확인하세요.")
    new = dict(cfg,yaw=round(wrap(cfg["yaw"]-dp),3),tilt_bias=round(cfg["tilt_bias"]+dt,3))
    residuals = []
    for i,row in enumerate(samples):
        pred = angles(new,row[:3])
        if pred is None:
            raise ValueError(f"보정 후 {i+1}번이 이동 한계에 걸립니다.")
        residuals.append((wrap(row[3]-pred[0]),row[4]-pred[1]))
    def rms(pairs):
        return math.sqrt(sum(p*p+t*t for p,t in pairs)/len(pairs))
    before,after = rms(errors),rms(residuals)
    worst = max(math.hypot(*e) for e in residuals)
    check = math.hypot(*residuals[-1])
    if worst>1.00001:
        reason = "잔여 오차 1° 초과 · 좌표, 수평 및 실측값을 확인하세요."
    elif check>math.hypot(*errors[-1])+.01:
        reason = "검증점 오차 증가 · 기준점을 다시 측정하세요."
    elif after>=before-1e-6:
        reason = "추가 개선 없음 · 기존 설정 유지"
    else:
        reason = ""
    return dict(yaw=new["yaw"],tilt_bias=new["tilt_bias"],before=before,after=after,
                errors=errors,residuals=residuals,reason=reason)
