"""Reproducible local replay of a game file through the live detector."""
import base64
from contextlib import nullcontext
import io
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np
from PIL import Image

from .director import Analyst, PRESETS
from .director_worker import worker

FF = ["ffmpeg","-nostdin","-v","error","-protocol_whitelist","file,pipe"]


def evaluate(events, labels, tolerance=.75):
    """Ordered one-to-one matching within each class, in seconds."""
    remaining = sorted(labels,key=lambda e:e["time"])
    errors = []
    for event in sorted(events,key=lambda e:e["time"]):
        for j,label in enumerate(remaining):
            delta = event["time"]-label["time"]
            if event["kind"]==label["kind"] and abs(delta)<=tolerance:
                errors.append(abs(delta))
                remaining.pop(j)
                break
    hits = len(errors)
    return dict(tp=hits,fp=len(events)-hits,fn=len(remaining),
                precision=hits/len(events) if events else None,
                recall=hits/len(labels) if labels else None,
                mean_abs_seconds=sum(errors)/hits if hits else None)


def audio_levels(video):
    """Half-second RMS dBFS. Never open a microphone."""
    levels = []
    with subprocess.Popen(FF+["-i",str(video),"-map","0:a:0","-ac","1","-ar","8000",
                              "-f","s16le","pipe:1"],stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        while True:
            samples = proc.stdout.read(8000)
            if not samples:
                break
            x = np.frombuffer(samples,dtype="<i2").astype(float)/32768
            levels.append(round(10*math.log10(max(1e-10,np.mean(x*x))),1))
        return levels if proc.wait()==0 else []


def enrich(event, levels):
    board = event.get("scoreboard",{})
    if all(board.get(k) for k in ("home","away","clock")):
        minutes,seconds = map(int,board["clock"].split(":"))
        if 60*minutes+seconds<=60 and abs(int(board["home"])-int(board["away"]))<=3:
            event["close_game_bonus"] = 5
            event["importance"] = min(100,event["importance"]+5)
    i = int(event["time"]*2)
    before,after = levels[max(0,i-10):i],levels[i:i+4]
    if len(before)>=4 and after:
        rise = round(max(after)-float(np.median(before)),1)
        event["audio_rise_db"] = rise
        if rise>=6 and max(after)>-45:
            event["importance"] = min(100,event["importance"]+5)


def detect(video, hz, board=None, court=False, rim=None, pose=False, roles=False, include_image=False,
           recover=False):
    from .court import Confirmation
    if court:
        from .director_worker import court_weights
        weights = court_weights()
        if not weights.is_file():
            raise ValueError("Set BT_COURT_WEIGHTS to a local CourtNet file: "+str(weights))
    confirm = Confirmation()
    args = FF+["-i",str(video),"-an","-vf",f"fps={hz}:start_time=0,scale=640:-2",
               "-f","image2pipe","-vcodec","ppm","pipe:1"]
    flags = ["--court","--pose"] if pose else ["--court"] if court else []
    if recover:
        flags.append("--recover-players")
    if roles:
        from .director_worker import role_weights
        if not role_weights().is_file():
            raise ValueError("Set BT_ROLE_WEIGHTS to the local roles.npz classifier")
        flags.append("--roles")
    with worker("director_vision.py",*flags,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as model:
        try:
            with subprocess.Popen(args,stdout=subprocess.PIPE) as proc:
                try:
                    sample = 0
                    while proc.stdout.readline()==b"P6\n":
                        w,h = map(int,proc.stdout.readline().split())
                        if proc.stdout.readline().strip()!=b"255":
                            raise ValueError("invalid PPM")
                        image = Image.frombytes("RGB",(w,h),proc.stdout.read(w*h*3))
                        if board:
                            board.observe(image,sample/hz)
                        sample += 1
                        data = io.BytesIO()
                        image.save(data,"JPEG",quality=85)
                        model.stdin.write(base64.b64encode(data.getvalue())+b"\n")
                        model.stdin.flush()
                        line = model.stdout.readline()
                        if not line:
                            raise RuntimeError("local detector stopped, check cached detector and court weights")
                        row = json.loads(line)
                        result = confirm.filter((sample-1)/hz,row,rim) if court else row
                        if include_image:
                            result["image"] = image
                        yield result
                    if proc.wait():
                        raise ValueError("FFmpeg could not decode video")
                finally:
                    if proc.poll() is None:
                        proc.terminate()
        finally:
            model.stdin.close()


def export_clip(video,folder,event):
    folder.mkdir()
    t = event["time"]
    start = max(0,t-3)
    subprocess.run(FF+["-ss",str(start),"-i",str(video),"-t",str(t+1-start),
                       "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","aac",
                       str(folder/"highlight.mp4")],check=True)
    meta = dict(director=event,mode="rehearsal",video=video.name,offset=t-start)
    (folder/"highlight.json").write_text(json.dumps(meta,indent=2),encoding="utf8")


def run(args):
    if not args.video.is_file():
        raise ValueError("select a local game file")
    if args.rim:
        x,y,w = args.rim
        if not (0<w<=.5 and w/2<=x<=1-w/2 and 0<=y<=1):
            raise ValueError("rim expects normalized center x y and width")
    labels = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else None
    if getattr(args,"zone",None) is not None:
        from .court_zone import polygon
        polygon(args.zone)
        if not args.court:
            raise ValueError("--zone requires --court")
    if args.dynamic_court and (not args.court or args.zone is not None):
        raise ValueError("--dynamic-court requires --court and cannot use a fixed --zone")
    if args.recover_players and not (args.pose and args.court):
        raise ValueError("--recover-players requires --court --pose")
    if args.reid and not args.teams:
        raise ValueError("--reid requires --teams")
    if args.teams and not (args.pose and args.court):
        raise ValueError("--teams requires --court --pose")
    if args.sideline and not (args.pose and args.court):
        raise ValueError("--sideline requires --court --pose")
    if args.roles and not args.court:
        raise ValueError("--roles requires --court")
    if args.pose and not args.court:
        raise ValueError("--pose requires --court")
    if args.court and args.sport!="basketball":
        raise ValueError("--court requires basketball")
    board = None
    if args.scoreboard:
        from .scoreboard import Scoreboard
        board = Scoreboard(args.scoreboard)
    if args.out.exists():
        raise ValueError("select a new output folder")
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(args.out.parent),prefix=".qa-") as temp:
        stage = Path(temp)/"result"
        stage.mkdir()
        report = analyze(args,board,labels,stage)
        if args.out.exists():
            raise ValueError("output folder already exists")
        stage.rename(args.out)
    print("Analyzed %d samples, %d candidates: %s"%(report["samples"],len(report["events"]),args.out))


def analyze(args,board,labels,stage):
    from .court_zone import inside,polygon
    zone = polygon(args.zone) if getattr(args,"zone",None) else None
    from .sideline import Sideline
    sideline = Sideline() if args.sideline else None
    excluded = referee_count = sideline_count = 0
    analyst = Analyst(args.sport,args.rim,motion=args.pose,sample_period=1/args.hz)
    started = time.monotonic()
    levels = audio_levels(args.video) if args.audio else []
    events = []
    count = people = balls = 0
    hoops = predicted = 0
    pending = []
    from .court import restore_gaps
    options = [args.video,args.hz,board,args.court,args.rim,args.pose]
    boundary = None
    if args.dynamic_court:
        from .court_line import BoundaryTracker,far_line
        boundary = BoundaryTracker()
    include_image = args.teams or args.dynamic_court
    jerseys = None
    if args.teams:
        from .jersey import Jerseys
        jerseys = Jerseys(reid=args.reid)
    if include_image:
        options.extend([args.roles,True])
    elif args.roles:
        options.append(True)
    recovery = None
    if args.recover_players:
        from .player_recovery import PlayerRecovery
        recovery = PlayerRecovery()
        options[6:] = [args.roles,include_image,True]
    with ((stage/"tracks.jsonl").open("x",encoding="utf8") if args.court else nullcontext()) as stream:
        for count,row in enumerate(detect(*options),1):
            now = (count-1)/args.hz
            obs = row.pop("court",None)
            if recovery:
                for b in row["players"]:
                    if len(b)!=5 or not all(math.isfinite(x) for x in b) or not (
                            0<=b[0]<b[2]<=1 and 0<=b[1]<b[3]<=1 and 0<=b[4]<=1):
                        raise ValueError("invalid recovery candidate")
            if args.roles:
                scores = obs.pop("referee_scores",None) if obs else None
                if not isinstance(scores,list) or len(scores)!=len(row["players"]) or any(
                        s is not None and (type(s) not in (int,float) or not 0<=s<=1) for s in scores):
                    raise ValueError("invalid referee scores")
                role_by_box = {id(b):s for b,s in zip(row["players"],scores)}
            if args.pose and (not obs or "poses" not in obs):
                raise ValueError("missing pose measurements")
            if obs:
                obs["players"] = []
                poses = obs.pop("poses",[])
                if args.pose and len(poses)!=len(row["players"]):
                    raise ValueError("pose and player counts differ")
                by_box = {}
                for box,points in zip(row["players"],poses):
                    if not isinstance(points,dict) or any(
                            not isinstance(p,list) or len(p)!=3 or
                            not all(math.isfinite(v) for v in p) or
                            not (0<=p[0]<=1 and 0<=p[1]<=1 and p[2]>=2)
                            for p in points.values()):
                        raise ValueError("invalid pose measurement")
                    by_box[id(box)] = points
            frame_zone = zone
            if boundary:
                line = far_line(row["image"])
                state,coords = boundary.update(line)
                frame_zone = polygon(coords) if coords else None
                obs["boundary"] = dict(state=state,line=line,zone=frame_zone)
                if not jerseys:
                    row.pop("image")
            if frame_zone:
                total = len(row["players"])
                row["players"] = [b for b in row["players"] if inside(frame_zone,b)]
                dropped = total-len(row["players"])
                excluded += dropped
                if obs:
                    obs["outside_zone"] = dropped
            if args.roles:
                refs = [dict(box=b,score=role_by_box[id(b)]) for b in row["players"]
                        if (role_by_box[id(b)] or 0)>=.9]
                row["players"] = [b for b in row["players"] if (role_by_box[id(b)] or 0)<.9]
                obs["referees"] = refs
                referee_count += len(refs)
            if sideline:
                row["players"],obs["sideline"] = sideline.split(
                    now,row["players"],by_box,.80 if recovery else 0)
                sideline_count += len(obs["sideline"])
            if recovery:
                obs["_weak"] = []
                for b in row["players"]:
                    if .40<=b[4]<.80:
                        candidate = dict(box=b,joints={},keypoints=by_box[id(b)])
                        if jerseys:
                            candidate["team"] = None
                        if args.roles:
                            candidate["referee_score"] = role_by_box[id(b)]
                        obs["_weak"].append(candidate)
                row["players"] = [b for b in row["players"] if b[4]>=.80]
            if jerseys:
                jerseys.observe(row.pop("image"),row["players"],by_box)
                row["jerseys"] = jerseys
            tracks,_,event = analyst.update(count,now,**row)
            if jerseys:
                jerseys.record(tracks,analyst.tracks)
                if event:
                    event["team"] = jerseys.at(event["player"],event["seq"])
            if obs:
                for ident,box in tracks:
                    joints = {name:p for name,p in obs.get("joints",{}).items()
                              if box[0]<=p[0]<=box[2] and box[1]<=p[1]<=box[3]
                              and sum(b[0]<=p[0]<=b[2] and b[1]<=p[1]<=b[3]
                                      for _,b in tracks)==1}
                    obs["players"].append(dict(id=ident,box=box,joints=joints,
                                               keypoints=by_box.get(id(box),{})))
                    if jerseys:
                        obs["players"][-1]["team"] = jerseys.at(ident,count)
                    if args.roles:
                        obs["players"][-1]["referee_score"] = role_by_box[id(box)]
                predicted += bool(obs["predicted"])
                hoops += bool(obs["hoop"])
                pending.append(dict(sample=count,time=now,**obs))
                if obs["ball"] is not None:
                    restore_gaps(pending)
                delay = recovery.window if recovery else (.2 if obs["ball"] is None else 0)
                while len(pending)>1 and now-pending[0]["time"]>delay+1e-9:
                    item = pending.pop(0)
                    if recovery:
                        recovery.finish(item,pending)
                    stream.write(json.dumps(item)+"\n")
            people += bool(row["players"])
            balls += bool(row["balls"])
            if event:
                event["decision_seconds"] = round(now-event["time"],3)
                if board:
                    event["scoreboard"] = board.at(event["time"])
                enrich(event,levels)
                events.append(event)
            if count%(args.hz*30)==0:
                print("Analyzed %d s, %d candidates"%(count//args.hz,len(events)),flush=True)
        while pending:
            item = pending.pop(0)
            if recovery:
                recovery.finish(item,pending)
            stream.write(json.dumps(item)+"\n")
    if not count:
        raise ValueError("no decodable video samples")
    report = dict(source_name=args.video.name,source_bytes=args.video.stat().st_size,
                  sideline=args.sideline,sideline_detections=sideline_count,
                  roles=args.roles,referee_detections=referee_count,zone=zone,outside_zone=excluded,court=args.court,pose=args.pose,samples=count,hz=args.hz,sport=args.sport,rim=args.rim,
                  samples_with_players=people,samples_with_ball=balls,
                  samples_with_hoop=hoops,samples_predicted=predicted,
                  analysis_seconds=round(time.monotonic()-started,3),audio=bool(levels),events=events)
    if boundary:
        report["dynamic_court"] = boundary.counts
    if recovery:
        report["recovered_players"] = recovery.recovered
        report["samples_with_players"] += recovery.extra_samples
    if jerseys:
        report["teams"] = jerseys.report()
    if labels is not None:
        report["metrics"] = evaluate(events,labels)
    if args.clips:
        for i,event in enumerate(events):
            export_clip(args.video,stage/("%04d"%i),event)
    (stage/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    return report


def main(args):
    try:
        run(args)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,TypeError,KeyError) as exc:
        print("Rehearsal failed:",exc)
        return 2
    return 0


def register(sub):
    p = sub.add_parser("rehearse",help="Analyze a local sports recording")
    p.add_argument("--video",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--sport",choices=PRESETS,default="basketball")
    p.add_argument("--rim",type=float,nargs=3)
    p.add_argument("--hz",type=int,choices=range(2,31),default=10)
    p.add_argument("--scoreboard",type=Path)
    p.add_argument("--labels",type=Path)
    p.add_argument("--court",action="store_true",help="Experimental basketball crops and ball and hoop detection")
    p.add_argument("--dynamic-court",action="store_true",help="Track the far wood court edge with --court")
    p.add_argument("--zone",type=float,nargs=8,metavar="N",help="Four normalized court corners in perimeter order")
    p.add_argument("--teams",action="store_true",help="Group jersey colours with --court --pose")
    p.add_argument("--reid",action="store_true",help="Reconnect briefly occluded players with --teams")
    p.add_argument("--recover-players",action="store_true",help="Fill short pose gaps with lower-score detections")
    p.add_argument("--sideline",action="store_true",help="Suppress likely spectators with --court --pose")
    p.add_argument("--roles",action="store_true",help="Exclude high-confidence referees with --court")
    p.add_argument("--pose",action="store_true",help="Use cached Keypoint R-CNN with --court")
    p.add_argument("--clips",action="store_true")
    p.add_argument("--audio",action="store_true")
    p.set_defaults(func=main)
