import json

from PIL import Image

from bt import rehearsal
from bt.__main__ import main
from bt.director import Analyst
from bt.jersey import Jerseys,palette


def test_color_separation():
    assert palette([[100]*3]*12) is None
    assert palette([[10]*3]*11+[[250]*3]) is None
    assert palette([[200,10,10],[10,10,200]]*6) is not None


def test_color_does_not_override_clear_motion():
    teams = Jerseys()
    analyst = Analyst(motion=True)
    boxes = [[x,.2,x+.08,.6,.99] for x in (.3,.42)]
    for n in range(3):
        labels = ("B","A") if n==2 else ("A","B")
        teams.labels = {id(b):label for b,label in zip(boxes,labels)}
        tracks,_,_ = analyst.update(n,n*.1,boxes,[],teams)
        teams.record(tracks,analyst.tracks)
        assert [i for i,_ in tracks]==[1,2]


def test_crossing():
    teams = Jerseys()
    analyst = Analyst(motion=True)
    def update(n,x,y):
        a,b = [[z,.2,z+.08,.6,.99] for z in (x,y)]
        teams.labels = {id(a):"A",id(b):"B"}
        tracks,_,_ = analyst.update(n,n*.1,[a,b],[],teams)
        teams.record(tracks,analyst.tracks)
        return [i for i,_ in tracks]
    assert update(1,.4,.44)==[1,2]
    assert teams.team(1) is None
    assert update(2,.4,.44)==[1,2]
    assert update(3,.426,.414)==[1,2]
    teams.record([],{})
    assert not teams.votes


def test_rehearse_teams(tmp_path,monkeypatch):
    src,out = tmp_path/"test.mp4",tmp_path/"result"
    src.touch()
    def detect(*args):
        assert args[-2:]==(False,True)
        img = Image.new("RGB",(100,100),"black")
        img.paste("white",(50,0,100,100))
        for _ in range(10):
            poses = [dict(left_shoulder=[x-.05,.3,4],right_shoulder=[x+.05,.3,4],
                          left_hip=[x-.05,.5,4],right_hip=[x+.05,.5,4]) for x in (.2,.8)]
            yield dict(image=img,players=[[.1,.2,.3,.7,.9],[.7,.2,.9,.7,.9]],balls=[],
                       court=dict(poses=poses,ball=None,hoop=None,predicted=None))
    monkeypatch.setattr(rehearsal,"detect",detect)
    args = ["rehearse","--teams","--video",str(src),"--out",str(out)]
    assert main(["rehearse","--reid","--court","--pose"]+args[2:])==2
    assert main(args)==2 and not out.exists()
    assert main(args+["--court","--pose"])==0
    rows = [json.loads(line) for line in (out/"tracks.jsonl").read_text().splitlines()]
    assert [p["team"] for p in rows[0]["players"]]==[None,None]
    assert [p["team"] for p in rows[-1]["players"]]==["A","B"]
    assert json.loads((out/"report.json").read_text())["teams"]["observations"]["A"]==2
    saved = (out/"tracks.jsonl").read_bytes()
    assert main(args+["--court","--pose","--reid"])==2
    assert (out/"tracks.jsonl").read_bytes()==saved


def test_obscured_and_conflicting_colors_do_not_rewrite_peak():
    teams = Jerseys()
    analyst = Analyst(motion=True)
    box = [.3,.2,.4,.7,.95]
    for n,label in enumerate(["A"]*4+[None,"B"]):
        teams.labels = {id(box):label}
        tracks,_,_ = analyst.update(n,n*.1,[box],[],teams)
        teams.record(tracks,analyst.tracks)
    assert teams.team(1)=="A"
    assert teams.at(1,3)=="A"
    assert teams.at(1,4) is teams.at(1,5) is None
    assert teams.report()["observations"]=={"A":3,"unknown":3}
    for n in range(6,1800):
        teams.labels = {}
        tracks,_,_ = analyst.update(n,n*.1,[box],[],teams)
        teams.record(tracks,analyst.tracks)
    assert len(teams.history[1])==40 and teams.at(1,3) is None
    assert teams.team(1) is None
    teams.record([],{})
    assert not teams.history


def test_team_consistency_uses_annotated_ids():
    from tools.qa_player_ids import compare
    def stream(ids):
        for n,(ident,label) in enumerate(zip(ids,["A",None,"A","B"]),1):
            yield json.dumps(dict(sample=n,players=[
                dict(id=ident,box=[0,0,.3,.6],team=label)]))
    result = compare(stream([1,1,2,2]),stream([9]*4))
    assert result["id_switches"]==1
    assert result["team_classified"]==3
    assert result["team_majority_agreement"]==2
    assert result["team_mixed_ids"]==result["team_classified_ids"]==1


def test_team_dialog(tmp_path,monkeypatch):
    import io
    from types import SimpleNamespace
    from pathlib import Path
    import pytest
    tk = pytest.importorskip("tkinter")
    from bt import highlight_ui as ui, director_worker
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no Tk display")
    root.withdraw()
    try:
        image = io.BytesIO()
        Image.new("RGB",(100,100)).save(image,"PNG")
        monkeypatch.setattr(ui.filedialog,"askopenfilename",lambda **kw:"game.mp4")
        monkeypatch.setattr(ui.subprocess,"check_output",lambda *a,**kw:image.getvalue())
        monkeypatch.setattr(director_worker,"court_weights",lambda:Path(__file__))
        calls,logs = [],[]
        app = SimpleNamespace(proc=None,live_proc=None,append=logs.append,
                              start=lambda *args:calls.append(args))
        panel = SimpleNamespace(app=app,lib=SimpleNamespace(folder=tmp_path),win=root,
                                refresh=lambda:None,note=tk.Label(root))
        ui.Panel.rehearse(panel)
        dialog = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        buttons = {b["text"]:b for w in dialog.winfo_children() for b in w.winfo_children()
                   if isinstance(b,(tk.Button,tk.Checkbutton))}
        team = buttons["유니폼 팀 구분 (실험)"]
        pose = buttons["관절 · 이동 추적"]
        team.invoke()
        assert root.getboolean(root.getvar(pose["variable"]))
        pose.invoke()
        assert not root.getboolean(root.getvar(team["variable"]))
        recover = buttons["선수 누락 복구 (실험)"]
        recover.invoke()
        assert root.getboolean(root.getvar(pose["variable"]))
        assert not root.getboolean(root.getvar(team["variable"]))
        pose.invoke()
        assert not root.getboolean(root.getvar(recover["variable"]))
        recover.invoke()
        reid = buttons["가림 후 ID 복원 (실험)"]
        reid.invoke()
        assert root.getboolean(root.getvar(team["variable"]))
        team.invoke()
        assert not root.getboolean(root.getvar(reid["variable"]))
        reid.invoke()
        buttons["분석 후 후보 클립 등록"].invoke()
        args,complete = calls[0]
        assert {"--teams","--court","--pose","--reid","--recover-players"}<=set(args)
        out = Path(args[args.index("--out")+1])
        out.mkdir(parents=True)
        (out/"report.json").write_text('{"teams":{"observations":{"B":3},"reconnections":2},"recovered_players":4}')
        complete()
        assert "복구 4건" in logs[-3]
        assert "A팀 0 · B팀 3 · 미분류 0" in logs[-2]
        assert "재연결 2건" in logs[-1]
    finally:
        root.destroy()


def test_reconnect_gates_and_expiry():
    def simulate(gap,colors,period=.1,enabled=True):
        teams = Jerseys(reid=enabled)
        analyst = Analyst(motion=True,sample_period=period)

        def step(n,t,values):
            boxes = [[.3,.2,.4,.6,.99] for _ in values]
            teams.labels = {id(b):label for b,(label,c) in zip(boxes,values)}
            teams.current = {id(b):[c]*3 for b,(_,c) in zip(boxes,values)}
            tracks,_,event = analyst.update(n,t,boxes,[],teams)
            teams.record(tracks,analyst.tracks)
            assert event is None
            return [k for k,b in tracks]

        for n in range(6):
            assert step(n,n*period,[("A",20)])==[1]
        step(6,6*period,[])
        ids = step(7,5*period+gap,colors)
        if 1 in ids:
            assert len(analyst.tracks[1])==1
            assert teams.report()["reconnections"]==1
        if gap>1.5:
            assert 1 not in teams.appearance
        return ids

    assert simulate(.7,[("A",25)])==[1]
    assert simulate(1.5,[("A",25)],period=.5)==[1]
    assert simulate(1.51,[("A",25)])==[2]
    assert simulate(.7,[("A",25)],enabled=False)==[2]
    assert simulate(.7,[("B",25)])==[2]
    assert simulate(.7,[(None,25)])==[2]
    assert simulate(.7,[("A",95)])==[2]
    assert simulate(.7,[("A",25),("A",26)])==[2,3]


def test_recent_track_preferred_when_positions_are_close():
    from bt.director import motion_matches
    old = [.3,.2,.4,.6,.9]
    recent = [.31,.2,.41,.6,.9]
    tracks = {1:[(0.,1,old)],2:[(.36,10,recent)]}
    teams = Jerseys(reid=True)
    teams.labels = {}
    assert motion_matches([old],tracks,.4,teams)=={0:2}
    teams.reid = False
    assert motion_matches([old],tracks,.4,teams)=={0:1}
