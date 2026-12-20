"""Inspect saved takes without editing the recording or changing its event marker."""
import queue
import time
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk, ImageOps

from .studio import WHITE, DARK, INK, LIME, MUTED, label, frame, button
from .take_review import LABELS, metadata, scan, read_rear, nearest, export, separation_ms

MINT = "#59d9ae"
ROSE = "#f47e99"
GOLD = "#ffbe79"


class Review:
    def __init__(self,studio):
        self.studio = studio
        self.take = take = studio.clip
        studio.pause()
        self.info = info = metadata(take)
        self.dual = info is not None
        self.current = self.origin = studio.current
        self.rows = self.timer = None
        self.win = win = tk.Toplevel(studio.app.root,bg=DARK)
        win.title("Orbit Studio   /   테이크 검사")
        win.transient(studio.app.root)
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.grab_set()
        header = frame(win,WHITE,padx=14,pady=10)
        header.pack(fill="x")
        label(header,"테이크 검사",14,True,LIME).pack(side="left")
        title = "전후면" if self.dual else f"ZED {len(take.cameras)}대"
        if take.source=="mock" or (info or {}).get("source")=="simulation":
            title += "   /   모의 입력"
        label(header,title,10,True,GOLD).pack(side="right")
        self.status = label(win,"원본 영상과 깊이 파일 확인 중…",10,True,INK)
        self.status.pack(fill="x",padx=14,pady=8)
        self.images = []
        row = frame(win)
        row.pack(padx=10)
        for name in ("CAM 01", "CR-N300" if self.dual else "CAM 01  /  유효 깊이"):
            box = frame(row)
            box.pack(side="left",padx=4)
            label(box,name,9,color=MUTED).pack(anchor="w")
            c = tk.Canvas(box,bg="#111923",width=384,height=216,highlightthickness=0)
            c.pack()
            self.images.append(c)
        self.summary = label(win,"",11,True,LIME)
        self.summary.pack(fill="x",padx=14,pady=6)
        self.strip = tk.Canvas(win,bg="#121a25",width=776,height=48,highlightthickness=0,cursor="hand2")
        self.strip.pack(padx=14)
        self.strip.bind("<Button-1>",self.scrub)
        self.strip.bind("<B1-Motion>",self.scrub)
        label(win,"위  ZED 원본·깊이     아래  후면 매칭     /     초록 정상    노랑 후면 재사용    분홍 누락·오류",
              9,color=MUTED).pack(fill="x",padx=14,pady=(4,8))
        controls = frame(win)
        controls.pack(fill="x",padx=14)
        for text,action in [("◀",lambda:self.seek(self.current-1)),("▶",lambda:self.seek(self.current+1)),
                            ("처음 위치",lambda:self.seek(self.origin)),("다음 오류",self.next_issue)]:
            button(controls,text,action,WHITE,INK,9,5).pack(side="left",padx=2)
        self.pose = tk.BooleanVar(win,False)
        if self.dual:
            tk.Checkbutton(controls,text="FreeD 필요",variable=self.pose,command=self.refresh,
                           bg=DARK,fg=INK,selectcolor=WHITE,activebackground=DARK,
                           activeforeground=INK).pack(side="left",padx=8)
        self.near = button(controls,"가까운 정상 프레임",self.jump,WHITE,GOLD,10,5)
        self.near.pack(side="right")
        self.note = label(win,"",9,color=MUTED)
        self.note.pack(fill="x",padx=14,pady=8)
        self.play_timer = self.bridge = self.ue_timer = None
        row = frame(win)
        row.pack(fill="x",padx=14,pady=(0,6))
        self.play = button(row,"▶ 재생",self.toggle_play,WHITE,INK,9,5)
        self.play.pack(side="left")
        self.send = button(row,"UE로 보내기",self.toggle_ue,WHITE,LIME,9,5)
        self.send.pack(side="left",padx=5)
        button(row,"수신 명령 복사",self.copy_command,WHITE,INK,9,5).pack(side="left")
        self.ue_state = label(row,"저장 영상 · 로컬 미리보기",9,color=MUTED)
        self.ue_state.pack(side="right")
        win.bind("<Destroy>",lambda e:self.cleanup() if e.widget==win else None)
        footer = frame(win,WHITE,padx=12,pady=9)
        footer.pack(fill="x")
        self.csv = button(footer,"검사 CSV",self.save,DARK,INK)
        self.csv.pack(side="left")
        self.pin = button(footer,"현재 프레임을 정지점으로",self.apply,LIME,DARK)
        self.pin.pack(side="right")
        button(footer,"닫기",self.close,DARK,INK).pack(side="right",padx=5)
        for item in (self.pin,self.csv,self.near,self.play,self.send):
            item.configure(state="disabled")
        win.bind("<Left>",lambda e:self.seek(self.current-1))
        win.bind("<Right>",lambda e:self.seek(self.current+1))
        win.bind("<Escape>",lambda e:self.close())
        self.seek(self.current)
        self.cancel = cancel = threading.Event()
        self.mail = mail = queue.Queue()
        def work():
            try:
                result = scan(take,info,cancel,lambda n:mail.put(n) if n%10==0 else None)
                mail.put(result)
            except Exception:
                mail.put(None)
        self.worker = threading.Thread(target=work,daemon=True)
        self.worker.start()
        self.timer = win.after(40,self.poll)

    def poll(self):
        self.timer = None
        while True:
            try:
                msg = self.mail.get_nowait()
            except queue.Empty:
                self.timer = self.win.after(75,self.poll)
                return
            if type(msg) is int:
                self.status.configure(text=f"원본 확인 중   {msg} / {self.take.frame_count}")
                continue
            if not msg:
                self.status.configure(text="파일을 읽을 수 없습니다. 테이크 경로와 메타데이터를 확인하세요.")
                return
            self.rows = msg
            self.times = [r.elapsed_ms for r in msg]
            self.play.configure(state="normal")
            self.send.configure(state="normal")
            self.csv.configure(state="normal")
            self.refresh()
            return

    def valid(self,row):
        return row.usable(self.dual,self.pose.get())

    def refresh(self):
        if not self.rows:
            return
        n = sum(self.valid(row) for row in self.rows)
        extra = ""
        if self.dual:
            extra = "    /    후면 재사용 %d장    ·    FreeD 있음 %d장"%(
                sum(r.reused for r in self.rows),sum(r.freed for r in self.rows))
        self.status.configure(text=f"조건 충족 {n} / {len(self.rows)} 프레임"+extra)
        self.seek(self.current)

    def scrub(self,event):
        self.seek(int(self.take.frame_count*event.x/max(1,self.strip.winfo_width())))

    def next_issue(self):
        if not self.rows:
            return
        for offset in range(1,len(self.rows)+1):
            i = (self.current+offset)%len(self.rows)
            if not self.valid(self.rows[i]):
                self.seek(i)
                return
        self.note.configure(text="현재 조건에 맞지 않는 프레임이 없습니다.")

    def jump(self):
        if self.rows and self.candidate is not None:
            self.seek(self.candidate)

    def toggle_play(self):
        if self.play_timer is not None:
            self.stop_play()
            return
        self.start = self.current if self.current<len(self.rows)-1 else 0
        self.started = time.monotonic()
        self.play.configure(text="Ⅱ 정지")
        self.advance()

    def advance(self):
        from .ue_review import playback_index
        self.play_timer = None
        i = playback_index(self.times,self.start,time.monotonic()-self.started)
        if i!=self.current:
            self.seek(i,playing=True)
        if i==len(self.rows)-1:
            self.stop_play()
        else:
            self.play_timer = self.win.after(12,self.advance)

    def stop_play(self):
        if self.play_timer is not None:
            self.win.after_cancel(self.play_timer)
            self.play_timer = None
        self.play.configure(text="▶ 재생")

    def profiles(self):
        return getattr(self.studio.app,"ue_lens_paths",()) if self.dual else ()

    def copy_command(self):
        path = Path(__file__).resolve().parents[1]/"unreal/orbit_live.py"
        self.win.clipboard_clear()
        self.win.clipboard_append('py "'+path.as_posix()+'"'+(" --camera" if self.profiles() else ""))
        self.note.configure(text="UE 출력 로그 콘솔에서 실행하세요. 다시 실행하면 연결을 종료합니다.")

    def toggle_ue(self):
        if self.bridge:
            self.stop_ue()
            self.send.configure(text="UE로 보내기")
            self.ue_state.configure(text="송신 종료")
            return
        from .ue_review import Replay
        from .ue_lens import Projection,load_profiles
        try:
            lens = Projection(load_profiles(self.profiles())) if self.profiles() else None
        except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError):
            self.ue_state.configure(text="설정에서 렌즈 JSON을 다시 선택하세요.")
            return
        try:
            self.bridge = Replay(self.take,self.info,lens)
        except OSError:
            self.ue_state.configure(text="19858 포트 사용 중 · LIVE 송신을 확인하세요.")
            return
        self.send.configure(text="송신 종료")
        self.update_ue()

    def update_ue(self):
        self.bridge.show(self.current)
        self.ue_state.configure(text=self.bridge.status())
        self.ue_timer = self.win.after(45,self.update_ue)

    def stop_ue(self):
        if self.ue_timer is not None:
            self.win.after_cancel(self.ue_timer)
            self.ue_timer = None
        if self.bridge:
            self.bridge.close()
            self.bridge = None

    def seek(self,index,playing=False):
        if not playing and self.play_timer is not None:
            self.stop_play()
        self.current = i = max(0,min(self.take.frame_count-1,index))
        cam = self.take.cameras[0]
        for j,c in enumerate(self.images):
            c.delete("all")
            try:
                if j==1 and self.dual:
                    image,status = read_rear(self.take,self.info,i)
                    if not image:
                        c.create_text(192,108,text=LABELS[status],fill=ROSE)
                        continue
                elif j:
                    depth = self.take.read_depth_m(cam.id,i)
                    image = Image.fromarray((255*(depth>0)).astype("uint8")).convert("RGB")
                else:
                    image = Image.fromarray(self.take.read_rgb(cam.id,i))
                c.photo = ImageTk.PhotoImage(ImageOps.pad(image,(384,216),color="#111923"))
                c.create_image(192,108,image=c.photo)
            except (OSError,ValueError,Image.DecompressionBombError):
                c.create_text(192,108,text="파일 오류",fill=ROSE)
        self.summary.configure(text=f"#{i}")
        if not self.rows:
            return
        item = self.rows[i]
        pct = "—" if item.depth_pct is None else f"{item.depth_pct:.1f}%"
        details = f"#{i}    ZED {LABELS[item.front]}    ·    유효 깊이 {pct}"
        if self.dual:
            details += "    /    후면 "+LABELS[item.rear]
            if item.skew is not None:
                details += f"  {item.skew:+.2f} ms"
            if item.reused:
                details += "  재사용"
            details += "    ·    FreeD "+("있음" if item.freed else "없음")
        self.summary.configure(text=details,fg=MINT if self.valid(item) else ROSE)
        self.pin.configure(state="normal" if self.valid(item) else "disabled")
        self.candidate = nearest(self.rows,i,self.take.fps,self.dual,self.pose.get())
        self.near.configure(state="normal" if not self.valid(item) and self.candidate is not None else "disabled")
        text = "유효 깊이는 카메라 중 가장 낮은 비율입니다. 정지점은 편집 화면에만 적용됩니다."
        if not self.valid(item):
            text = ("±0.5초 범위에 사용할 수 있는 프레임이 없습니다." if self.candidate is None else
                    f"가까운 후보  #{self.candidate}    ({separation_ms(self.rows[self.candidate],item,self.take.fps):+.0f} ms)    ·    이동 후 구도를 확인하세요.")
        self.note.configure(text=text)
        self.timeline()

    def timeline(self):
        strip = self.strip
        strip.delete("all")
        n = len(self.rows)
        width = max(776,strip.winfo_width())
        # Aggregate long takes by display pixel, keeping the worst state in each interval.
        bins = min(n,width)
        for j in range(bins):
            group = self.rows[j*n//bins:(j+1)*n//bins]
            a,b = j*width/bins,(j+1)*width/bins
            ok = all(r.front=="ok" for r in group)
            strip.create_rectangle(a,4,b,22,fill=MINT if ok else ROSE,outline="")
            if self.dual:
                bad = any(r.rear!="ok" or (self.pose.get() and not r.freed) for r in group)
                color = ROSE if bad else GOLD if any(r.reused for r in group) else MINT
                strip.create_rectangle(a,26,b,44,fill=color,outline="")
        cursor = width*(self.current+.5)/n
        strip.create_line(cursor,0,cursor,48,fill="white",width=3)

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.win,initialfile="orbit-take-qa.csv",
                                            defaultextension=".csv",filetypes=[("CSV","*.csv")])
        if path:
            try:
                export(path,self.rows)
            except OSError as exc:
                messagebox.showerror("저장 실패",str(exc),parent=self.win)

    def apply(self):
        if self.studio.clip is self.take and self.rows and self.valid(self.rows[self.current]):
            if self.dual and (metadata(self.take)!=self.info or
                              read_rear(self.take,self.info,self.current)[1]!="ok"):
                messagebox.showwarning("테이크 변경","후면 데이터를 다시 검사하세요.",parent=self.win)
                return
            self.studio.seek(self.current)
            self.studio.mark()
            self.close()

    def cleanup(self):
        self.stop_ue()
        if self.play_timer is not None:
            self.win.after_cancel(self.play_timer)
            self.play_timer = None
        self.cancel.set()
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None

    def close(self):
        self.cleanup()
        self.win.destroy()
