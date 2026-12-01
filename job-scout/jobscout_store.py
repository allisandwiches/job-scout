"""Local storage for Job Scout: one SQLite file plus a folder for attached documents.

Both server.py (the board) and scan.py (the scanner) use this module, so new roles
found by a scan show up on the board within a few seconds.
"""
import json
import sqlite3
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

ALLOWED_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt",
    "text/markdown": ".md",
}
MAX_FILE_BYTES = 20 * 1024 * 1024


class Store:
    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.files = self.dir / "files"
        self.files.mkdir(exist_ok=True)
        self.lock = threading.Lock()
        self.con = sqlite3.connect(self.dir / "jobscout.db", check_same_thread=False, timeout=15)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS docs (collection TEXT, id TEXT, data TEXT, PRIMARY KEY (collection, id));
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS assets (id TEXT PRIMARY KEY, name TEXT, type TEXT, size INTEGER, created TEXT);
        """)
        self.con.commit()

    # ---------- revision counter: the board polls it to know when to refresh ----------
    def rev(self):
        row = self.con.execute("SELECT v FROM meta WHERE k='rev'").fetchone()
        return int(row[0]) if row else 0

    def _bump(self):
        self.con.execute("INSERT INTO meta (k, v) VALUES ('rev', '1') "
                         "ON CONFLICT(k) DO UPDATE SET v = CAST(v AS INTEGER) + 1")

    # ---------- documents ----------
    def list(self, collection):
        rows = self.con.execute("SELECT id, data FROM docs WHERE collection=?", (collection,)).fetchall()
        return [{"id": i, "data": json.loads(d)} for i, d in rows]

    def get(self, collection, doc_id):
        row = self.con.execute("SELECT data FROM docs WHERE collection=? AND id=?", (collection, doc_id)).fetchone()
        return json.loads(row[0]) if row else None

    def set(self, collection, doc_id, data):
        with self.lock:
            self.con.execute("INSERT OR REPLACE INTO docs (collection, id, data) VALUES (?, ?, ?)",
                             (collection, doc_id, json.dumps(data, ensure_ascii=False)))
            self._bump()
            self.con.commit()

    def update(self, collection, doc_id, changes):
        with self.lock:
            cur = self.get(collection, doc_id)
            if cur is None:
                return False
            cur.update(changes)
            self.con.execute("UPDATE docs SET data=? WHERE collection=? AND id=?",
                             (json.dumps(cur, ensure_ascii=False), collection, doc_id))
            self._bump()
            self.con.commit()
            return True

    def count(self, collection):
        return self.con.execute("SELECT COUNT(*) FROM docs WHERE collection=?", (collection,)).fetchone()[0]

    # ---------- jobs and scan runs ----------
    def next_job_number(self):
        return max([d["data"].get("n") or 0 for d in self.list("jobs")] + [0]) + 1

    def job_links(self):
        return {d["data"].get("link") for d in self.list("jobs") if d["data"].get("link")}

    def add_job(self, fields):
        n = fields.get("n") or self.next_job_number()
        doc = {"status": "New", "found": date.today().isoformat(), **fields, "n": n,
               "updatedAt": datetime.now().isoformat(timespec="seconds")}
        self.set("jobs", f"job-{n}", doc)
        return f"job-{n}"

    def add_run(self, fields):
        self.set("runs", f"run-{uuid.uuid4().hex[:10]}", fields)

    # ---------- attached files (resumes, cover letters) ----------
    def add_asset(self, name, mime, data):
        if mime not in ALLOWED_TYPES:
            raise ValueError("unsupported_type")
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("too_large")
        aid = uuid.uuid4().hex
        (self.files / aid).write_bytes(data)
        with self.lock:
            self.con.execute("INSERT INTO assets VALUES (?, ?, ?, ?, ?)",
                             (aid, name, mime, len(data), datetime.now().isoformat(timespec="seconds")))
            self.con.commit()
        return {"id": aid, "sizeBytes": len(data)}

    def get_asset(self, aid):
        row = self.con.execute("SELECT name, type FROM assets WHERE id=?", (aid,)).fetchone()
        path = self.files / aid
        if not row or not path.is_file():
            return None
        return {"name": row[0], "type": row[1], "path": path}

    def delete_asset(self, aid):
        with self.lock:
            self.con.execute("DELETE FROM assets WHERE id=?", (aid,))
            self.con.commit()
        p = self.files / aid
        if p.is_file():
            p.unlink()
