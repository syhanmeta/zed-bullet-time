"""Check the production state machine with an isolated transport."""
from types import SimpleNamespace
import threading
import pytest

from bt import canon
from bt.canon_preflight import example,rehearse
from bt.canon_tracking import Driver


def test_simulation_has_no_camera_access_or_secrets(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail("offline check tried to send camera commands")
    for name in ("xc","canon_move","Hybrid","worker"):
        monkeypatch.setattr(canon,name,forbidden)
    cfg = dict(example(),source="rtsp://alice:secret@192.0.2.1/video",password="sensitive")
    before = cfg.copy()
    result = rehearse(cfg,(1,.5,-3))
    assert cfg==before and len(result)==9
    assert all(r[0] in ("ok","info") for r in result)
    assert all(secret not in str(result) for secret in ("alice","secret","192.0","sensitive"))
    assert "-18.43" in str(result) and "+8.98" in str(result)


def test_missing_presets_and_unreachable():
    assert rehearse(dict(example(),preset_on="",preset_off=""),(0,0,-3))[-1][0]=="warn"
    result = rehearse(example(),(0,0,-6))
    assert result[3][0]=="warn" and len(result)==5
    assert rehearse(dict(example(),host="192.0.2.2"),(0,0,-3))[1][0]=="warn"
    for cfg in (dict(example(),preset_on=8),dict(example(),source="rtsp://localhost:bad/cam")):
        with pytest.raises(ValueError):
            rehearse(cfg,(0,0,-3))
    with pytest.raises(ValueError):
        rehearse(example(),(0,float("nan"),-3))


@pytest.mark.parametrize("reason",["depth","old","recovered","hold"])
def test_only_sustained_target_loss_hands_off(reason):
    calls = []
    h = SimpleNamespace(cfg=example(),mode="fixed",stop=threading.Event(),preview=(10,True),
                        heartbeat=10,aim=(10,(8,1)),missing=None,armed=False)
    d = Driver(h,move=lambda _,p:calls.append(p),recall=lambda *_:pytest.fail("unexpected preset"))
    d.tick(10,"ptz hybrid")
    h.aim = None
    for i in range(1,10):
        now = 10+i*.2
        h.heartbeat = now
        h.preview = (now,True)
        if reason=="old":
            h.missing = 10.1
        if reason=="hold":
            canon.Hybrid.command(h,"ptz hold")
        if reason=="recovered":
            if i<4:
                h.missing = now
            else:
                h.aim,h.missing = (now,(9,2)),None
        d.tick(now)
    assert calls[:2]==[(8,1),None]
    assert len(calls)==(3 if reason=="recovered" else 2)


def test_preflight_gui_keeps_draft_and_clipboard_private(monkeypatch,tk_cleanup):
    tk = pytest.importorskip("tkinter")
    from bt.canon_ui import settings
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("headless")
    root.withdraw()
    copied = []
    monkeypatch.setattr(tk.Toplevel,"clipboard_clear",lambda w:None)
    monkeypatch.setattr(tk.Toplevel,"clipboard_append",lambda w,x:copied.append(x))
    def click(parent,title):
        children = parent.winfo_children()
        for child in children:
            if isinstance(child,tk.Button) and child["text"]==title:
                child.invoke()
                return True
            if click(child,title):
                return True
        return False
    try:
        cfg = dict(example(),source="rtsp://user:secret@192.0.2.1/live")
        app = SimpleNamespace(root=root,live_proc=None,canon_config=cfg,canon_saved=None)
        settings(app)
        parent=root.grab_current()
        assert click(parent,"오프라인 점검")
        win=root.grab_current()
        root.update()
        assert win.winfo_reqheight()<700
        assert click(win,"결과 복사")
        assert "현재 입력값" in copied[-1] and "secret" not in copied[-1]
        assert click(win,"예시 실행") and click(win,"결과 복사")
        assert "예시 설정" in copied[-1]
        assert click(win,"닫기")
        assert root.grab_current()==parent and app.canon_config is cfg
    finally:
        root.destroy()
