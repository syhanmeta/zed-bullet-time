"""Index closed training sessions. Only explicit confirmations can supply labels."""
from bisect import bisect_left,bisect_right
import json


def read_session(folder):
    frames,events = {},{}
    end = None
    with (folder/"samples.jsonl").open(encoding="utf8") as f:
        session = json.loads(next(f,"{}"))
        if session.get("type")!="session" or session.get("version")!=1:
            raise ValueError("invalid training session")
        for line in f:
            row = json.loads(line)
            if end:
                raise ValueError("records after session end")
            if row["type"]=="frame":
                seq = row["seq"]
                if seq in frames or row["file"]!="%010d.jpg"%seq or not (folder/row["file"]).is_file():
                    raise ValueError("duplicate or missing frame")
                frames[seq] = row
            elif row["type"]=="note":
                event = row["event"]
                key = (event["seq"],event["time"],row["sport"],event["kind"])
                item = events.setdefault(key,dict(event=event,sport=row["sport"],review="unreviewed",
                                                  requests=[],candidate=False))
                action = row["action"]
                if action in ("confirmed","rejected"):
                    item["review"] = action
                elif action=="candidate":
                    item["candidate"] = True
                elif action in ("manual","auto_request","operator_request"):
                    item["requests"].append(action)
            elif row["type"]=="end":
                end = row
    if not end or end["saved"]!=len(frames):
        raise ValueError("incomplete session, stop capture and check the writer status")
    ordered = sorted(frames.values(),key=lambda r:r["clock"])
    times = [r["clock"] for r in ordered]
    return session,frames,events,end,ordered,times


def export(folder,output,confirmed_only=False):
    session,frames,events,end,ordered,times = read_session(folder)
    count = 0
    with output.open("x",encoding="utf8") as stream:
        for item in events.values():
            event = item["event"]
            t,w = event["time"],session["window_seconds"]
            window = ordered[bisect_left(times,t-w):bisect_right(times,t+w)]
            peak = frames.get(event["seq"])
            valid = (item["candidate"] and item["review"]=="confirmed"
                     and peak is not None and peak["clock"]==t)
            if confirmed_only and not valid:
                continue
            item.update(session=folder.name,label=event["kind"] if valid else None,
                        dropped=end["dropped"],frames=[dict(seq=r["seq"],file=r["file"],
                        offset_s=round(r["clock"]-t,6)) for r in window])
            stream.write(json.dumps(item,ensure_ascii=False)+"\n")
            count += 1
    return count
