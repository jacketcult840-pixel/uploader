"""SQLite state is shared only within this installation. Per-user jobs."""

import sqlite3, json, os, hashlib
from pathlib import Path

BASE = Path(os.getenv("UPLOADER_DATA", ".state"))
BASE.mkdir(mode=0o700, parents=True, exist_ok=True)


def query(sql, values=()):
    con = sqlite3.connect(BASE / "jobs.sqlite", timeout=15)
    try:
        with con:
            return con.execute(sql, values).fetchall()
    finally:
        con.close()


query(
    "CREATE TABLE IF NOT EXISTS data (bucket TEXT,k TEXT,v TEXT,PRIMARY KEY(bucket,k))"
)
query(
    "CREATE TABLE IF NOT EXISTS events (ts TEXT,actor TEXT,store TEXT,source TEXT,event TEXT,detail TEXT)"
)


def get(bucket, key, fallback=None):
    rows = query("SELECT v FROM data WHERE bucket=? AND k=?", (bucket, key))
    return json.loads(rows[0][0]) if rows else fallback


def put(bucket, key, value):
    query(
        "INSERT OR REPLACE INTO data VALUES(?,?,?)",
        (bucket, key, json.dumps(value, ensure_ascii=False)),
    )


def items(bucket):
    return [
        (k, json.loads(v))
        for k, v in query(
            "SELECT k,v FROM data WHERE bucket=? ORDER BY rowid DESC", (bucket,)
        )
    ]


def event(user, store, url, status, detail=""):
    query(
        "INSERT INTO events VALUES(datetime('now'),?,?,?,?,?)",
        (user, store, url, status, str(detail)[:450]),
    )


def digest(t):
    return hashlib.sha256(t.encode()).hexdigest()


def save_item(user, job):
    for photo in job.get("photos", []):
        if "bytes" in photo:
            b = photo.pop("bytes")
            path = BASE / photo["hash"]
            if not path.exists():
                path.write_bytes(b)
    put("queue:" + user, job["key"], job)


def content(photo):
    return photo["bytes"] if "bytes" in photo else (BASE / photo["hash"]).read_bytes()
