"""One PCM timeline for the browser and Unreal. Positive offset delays the music."""
import functools
import io
from pathlib import Path
import subprocess
import wave

import numpy as np


def pcm(samples,rate):
    out = io.BytesIO()
    with wave.open(out,"wb") as f:
        f.setparams((1,2,rate,0,"NONE",""))
        f.writeframes((samples.clip(-1,1)*30000).astype("<i2").tobytes())
    return out.getvalue()


@functools.lru_cache(maxsize=1)
def theme():
    """Original 12-bar, 120 BPM electronic loop for the three-person demo."""
    rate = 24000
    beat = rate//2
    result = np.zeros(48*beat)
    noise = np.random.default_rng(17)
    pi = 2*np.pi
    for i in range(48):
        root = [45,41,48,43][(i//4)%4]
        major = root!=45
        notes = [0,4 if major else 3,7,14]
        freq = lambda n:440*2**((root+n-69)/12)
        t = np.arange(beat)/rate
        kick = np.sin(pi*(51*t+2.2*(1-np.exp(-55*t))))*np.exp(-15*t)
        bass = np.sin(pi*freq(0)*t)+.2*np.sin(pi*freq(12)*t)
        sound = .36*kick+.18*bass*(1-np.exp(-40*t))*np.exp(-5*t)
        for part in range(2):
            u = t-part*.25
            idx = [0,2,1,3,2,1,0,2][(i%4)*2+part]
            f = freq(12+notes[idx])
            pluck = np.sin(pi*f*u)+.28*np.sin(pi*f*2.002*u)
            sound += .12*pluck*np.where(u>0,np.exp(-13*u)*(1-np.exp(-320*u)),0)
        sound += noise.normal(size=beat)*np.exp(-36*t)*(.08 if i%2 else .026)
        sound += .034*sum(np.sin(pi*freq(k+12)*t) for k in notes)*np.sin(np.pi*t*2)
        result[i*beat:(i+1)*beat] = sound*np.minimum(1,(.5-t)*180)
    result += .2*np.roll(result,int(.375*rate))
    return pcm(result,rate)


def prepare(source,duration,offset_ms):
    source = Path(source)
    if source.suffix.lower() not in (".wav",".mp3",".m4a",".flac",".ogg") or not source.is_file():
        raise ValueError("WAV, MP3, M4A, FLAC 또는 OGG 파일을 선택하세요.")
    if not 0<duration<=600 or not -600000<=offset_ms<duration*1000:
        raise ValueError("최대 10분 공연이며 지연값은 공연 길이보다 작아야 합니다.")
    rate = 48000
    frames = round(duration*rate)
    shift = round(offset_ms*rate/1000)
    args = ["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file,pipe"]
    if shift<0:
        args += ["-ss",str(-shift/rate)]
    args += ["-i",str(source.resolve()),"-map","0:a:0","-t",str((frames-max(0,shift))/rate),
             "-ac","2","-ar",str(rate),"-f","s16le","pipe:1"]
    proc = subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode or not proc.stdout:
        raise ValueError("음원 디코딩에 실패했습니다. 파일 형식과 시작 시간을 확인하세요.")
    out = io.BytesIO()
    with wave.open(out,"wb") as f:
        f.setparams((2,2,rate,0,"NONE",""))
        f.writeframes((bytes(max(0,shift)*4)+proc.stdout)[:frames*4].ljust(frames*4,b"\0"))
    return out.getvalue()


def main(args):
    data = prepare(args.source,args.duration,args.offset)
    with args.out.open("xb") as f:
        f.write(data)
    return 0


def register(subparsers):
    p = subparsers.add_parser("concert-audio",help="Align a local music track with the concert")
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--duration",type=float,required=True)
    p.add_argument("--offset",type=int,default=0)
    p.add_argument("--out",type=Path,required=True)
    p.set_defaults(func=main)
