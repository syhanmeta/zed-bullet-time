"""Durable event catalogue. Only completed sender processes increment plays."""
import json
from pathlib import Path
import sqlite3
import time
import shutil
import uuid
from contextlib import contextmanager


class Library:
    def __init__(self,root):
        self.folder = Path(root).resolve()/"Highlights"
        self.folder.mkdir(parents=True,exist_ok=True)
        self.db = self.folder/"library.sqlite"
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS clips(
              id TEXT PRIMARY KEY,path TEXT UNIQUE COLLATE NOCASE,created REAL,
              title TEXT,event TEXT,game TEXT,mode TEXT,source TEXT,frame INTEGER,
              favorite INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS plays(
              token TEXT PRIMARY KEY,clip TEXT REFERENCES clips(id),protocol TEXT,ended REAL);
            CREATE INDEX IF NOT EXISTS by_clip ON plays(clip);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def register(self,path):
        path = Path(path).resolve()
        if path.suffix.lower()!=".mp4" or not path.is_file() or not path.stat().st_size:
            raise ValueError("재생할 MP4가 없습니다.")
        if path.parent==self.folder:
            with self.connect() as db:
                existing = db.execute('SELECT id FROM clips WHERE id=?',(path.stem,)).fetchone()
                if existing:
                    return existing[0]
        meta = {}
        if path.name.lower()=="highlight.mp4":
            try:
                data = json.loads((path.parent/"highlight.json").read_text(encoding="utf-8-sig"))
                if isinstance(data,dict):
                    meta = data
            except (ValueError,OSError):
                pass
        director = meta.get("director")
        kind = str(director.get("kind","manual")) if isinstance(director,dict) else "manual"
        source = str(meta.get("source") or "")
        frame = meta.get("frame")
        if type(frame)!=int or not 0<=frame<10**9:
            frame = None
        title = (Path(source).name+" · "+kind) if source else path.stem
        if meta.get("mode")=="rehearsal" and isinstance(director,dict):
            title = "%s · %s · %ss"%(meta.get("video","MP4"),kind,director.get("time","?"))
        if isinstance(director,dict) and "importance" in director:
            title += " · 중요 %s / 구도 %s"%(director["importance"],director.get("framing","–"))
            if "depth_valid_pct" in director:
                title += " / 깊이 %s%%"%director["depth_valid_pct"]
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO clips
                (id,path,created,title,event,game,mode,source,frame) VALUES(?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex,str(path),path.stat().st_mtime,title,kind,
                 time.strftime("%Y-%m-%d"),str(meta.get("mode","mp4")),source,frame))
            return db.execute("SELECT id FROM clips WHERE path=?",(str(path),)).fetchone()[0]

    def update(self,key,title,game,event,favorite):
        if not title.strip() or not game.strip():
            raise ValueError("경기와 제목을 입력하세요.")
        with self.connect() as db:
            db.execute("UPDATE clips SET title=?,game=?,event=?,favorite=? WHERE id=?",
                       (title.strip(),game.strip(),event.strip(),int(favorite),key))

    def archive_path(self,key):
        return self.folder/(key+".mp4")

    def archive(self,key):
        target = self.archive_path(key)
        if target.is_file():
            return target
        with self.connect() as db:
            source = Path(db.execute("SELECT path FROM clips WHERE id=?",(key,)).fetchone()[0])
        temp = target.with_suffix("."+uuid.uuid4().hex+".part")
        try:
            shutil.copyfile(source,temp)
            if not temp.stat().st_size or temp.stat().st_size!=source.stat().st_size:
                raise OSError("불완전한 MP4 복사")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        return target

    def playable(self,row):
        path = self.archive_path(row["id"])
        return path if path.is_file() else Path(row["path"])

    def finish(self,key,token,protocol,code):
        if code!=0:
            return
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO plays VALUES(?,?,?,?)",
                       (token,key,protocol,time.time()))

    def rows(self,query="",state="all"):
        with self.connect() as db:
            rows = db.execute("""SELECT c.*,count(p.token) plays,max(p.ended) aired
                FROM clips c LEFT JOIN plays p ON c.id=p.clip GROUP BY c.id
                ORDER BY c.created DESC,c.id""").fetchall()
        return [dict(r) for r in rows if
                (state=="all" or state=="favorite" and r["favorite"] or
                 state=="aired" and r["plays"] or state=="ready" and not r["plays"])
                and query.strip().casefold() in " ".join(str(r[k]) for k in
                    ("title","event","game","mode","id")).casefold()]

    def recover(self):
        # Only app-generated highlight folders, never scan the whole disk.
        root = self.folder.parent
        count = 0
        for pattern in ("*/Director_*/Highlight.mp4","*/*/Director_*/Highlight.mp4"):
            for path in root.glob(pattern):
                if path.is_file() and path.stat().st_size:
                    self.register(path)
                    count += 1
        return count
