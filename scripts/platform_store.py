# -*- coding: utf-8 -*-
"""SQLite 任务状态、事件、账号锁与基线持久化。"""
from __future__ import annotations

import datetime as dt
import json
import os
import signal
import sqlite3
import threading
import time
from pathlib import Path

from platform_config import load_config, run_dir

_LOCK = threading.RLock()


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def db_path():
    p = Path(load_config()["paths"]["db"])
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def connect():
    conn = sqlite3.connect(str(db_path()), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _LOCK, connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(
          task_id TEXT PRIMARY KEY,
          state TEXT NOT NULL,
          profile TEXT,
          mode TEXT,
          target TEXT,
          account TEXT,
          created_at TEXT,
          updated_at TEXT,
          error TEXT,
          payload TEXT,
          retry_after REAL,
          watchdog_retries INTEGER DEFAULT 0,
          report_path TEXT,
          request_id TEXT,
          title TEXT,
          owner TEXT DEFAULT 'local',
          stage TEXT DEFAULT '',
          generation INTEGER DEFAULT 0,
          archived_at TEXT,
          deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          task_id TEXT NOT NULL,
          time TEXT NOT NULL,
          state TEXT,
          event TEXT,
          detail TEXT
        );
        CREATE TABLE IF NOT EXISTS account_locks(
          account TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          acquired_at TEXT NOT NULL,
          expires_at REAL,
          heartbeat_at TEXT
        );
        CREATE TABLE IF NOT EXISTS processes(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          task_id TEXT NOT NULL,
          script TEXT NOT NULL,
          pid INTEGER NOT NULL,
          started_at TEXT NOT NULL,
          ended_at TEXT,
          status TEXT DEFAULT 'running',
          returncode INTEGER
        );
        CREATE TABLE IF NOT EXISTS baselines(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          task_id TEXT NOT NULL,
          qid TEXT NOT NULL,
          payload TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS report_publications(
          publication_id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          owner TEXT,
          publisher TEXT,
          title TEXT,
          profile TEXT,
          pass_rate TEXT,
          case_count INTEGER DEFAULT 0,
          report_path TEXT,
          include_answers INTEGER DEFAULT 0,
          published_at TEXT,
          revoked_at TEXT
        );
        CREATE TABLE IF NOT EXISTS model_runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          task_id TEXT NOT NULL,
          model_name TEXT,
          model_version TEXT,
          temperature INTEGER,
          created_at TEXT NOT NULL
        );
        """)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(account_locks)")}
        for col, decl in (("expires_at", "REAL"), ("heartbeat_at", "TEXT")):
            if col not in cols:
                conn.execute("ALTER TABLE account_locks ADD COLUMN %s %s" % (col, decl))
        task_cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        for col, decl in (("request_id", "TEXT"), ("title", "TEXT"),
                          ("archived_at", "TEXT"), ("deleted_at", "TEXT")):
            if col not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN %s %s" % (col, decl))
        if "owner" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN owner TEXT DEFAULT 'local'")
            conn.execute("UPDATE tasks SET owner='local' WHERE owner IS NULL OR owner=''")
        if "stage" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN stage TEXT")
            conn.execute("UPDATE tasks SET stage=state WHERE stage IS NULL OR stage=''")
        if "generation" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN generation INTEGER DEFAULT 0")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_request_id "
                     "ON tasks(request_id) WHERE request_id IS NOT NULL")
        conn.execute("DELETE FROM account_locks WHERE expires_at IS NOT NULL AND expires_at < ?",
                     (time.time(),))
        conn.execute("UPDATE processes SET status='interrupted', ended_at=? WHERE status='running'",
                     (now(),))


def _row(row):
    if row is None:
        return None
    d = dict(row)
    if d.get("payload"):
        try:
            d["payload"] = json.loads(d["payload"])
        except ValueError:
            pass
    return d


def save_task(task_id, state, profile=None, mode=None, target=None, account=None,
              error=None, payload=None, retry_after=None, watchdog_retries=None,
              report_path=None, request_id=None, title=None, owner=None,
              stage=None, generation=None):
    with _LOCK, connect() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        created = row["created_at"] if row else now()
        if row is None:
            conn.execute(
                "INSERT INTO tasks(task_id,state,profile,mode,target,account,created_at,updated_at,error,payload,retry_after,watchdog_retries,report_path,request_id,title,owner,stage,generation) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, state, profile, mode, target, account, created, now(), error,
                 json.dumps(payload or {}, ensure_ascii=False), retry_after,
                 watchdog_retries or 0, report_path, request_id, title, owner or 'local',
                 stage or state, generation or 0))
        else:
            fields = {"state": state, "updated_at": now()}
            for k, v in (("profile", profile), ("mode", mode), ("target", target),
                         ("account", account), ("error", error), ("retry_after", retry_after),
                         ("report_path", report_path), ("request_id", request_id),
                         ("title", title), ("owner", owner), ("stage", stage),
                         ("generation", generation)):
                if v is not None:
                    fields[k] = v
            if payload is not None:
                fields["payload"] = json.dumps(payload, ensure_ascii=False)
            if watchdog_retries is not None:
                fields["watchdog_retries"] = watchdog_retries
            conn.execute("UPDATE tasks SET %s WHERE task_id=?" % ",".join("%s=?" % k for k in fields),
                         tuple(fields.values()) + (task_id,))


def find_by_request_id(request_id):
    if not request_id:
        return None
    with _LOCK, connect() as conn:
        return _row(conn.execute("SELECT * FROM tasks WHERE request_id=?", (request_id,)).fetchone())


def update_task_fields(task_id, fields):
    allowed = {"state", "archived_at", "deleted_at", "error", "updated_at", "title",
               "retry_after", "report_path", "owner", "stage", "generation"}
    data = {k: v for k, v in (fields or {}).items() if k in allowed}
    if not data:
        return
    data["updated_at"] = now()
    with _LOCK, connect() as conn:
        conn.execute("UPDATE tasks SET %s WHERE task_id=?" % ",".join("%s=?" % k for k in data),
                     tuple(data.values()) + (task_id,))


def save_report_publication(publication):
    data = dict(publication or {})
    with _LOCK, connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO report_publications("
            "publication_id,task_id,owner,publisher,title,profile,pass_rate,case_count,"
            "report_path,include_answers,published_at,revoked_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (data.get("publication_id"), data.get("task_id"), data.get("owner"),
             data.get("publisher"), data.get("title"), data.get("profile"),
             data.get("pass_rate"), int(data.get("case_count") or 0),
             data.get("report_path"), int(bool(data.get("include_answers"))),
             data.get("published_at") or now(), data.get("revoked_at")))


def list_report_publications(task_id=None, include_revoked=False):
    sql = "SELECT * FROM report_publications"
    clauses, params = [], []
    if task_id:
        clauses.append("task_id=?")
        params.append(task_id)
    if not include_revoked:
        clauses.append("revoked_at IS NULL")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY published_at DESC"
    with _LOCK, connect() as conn:
        return [_row(r) for r in conn.execute(sql, params)]


def get_report_publication(publication_id):
    with _LOCK, connect() as conn:
        return _row(conn.execute(
            "SELECT * FROM report_publications WHERE publication_id=?", (publication_id,)).fetchone())


def revoke_report_publication(publication_id):
    with _LOCK, connect() as conn:
        conn.execute("UPDATE report_publications SET revoked_at=? WHERE publication_id=?",
                     (now(), publication_id))


def purge_task(task_id):
    with _LOCK, connect() as conn:
        for table in ("tasks", "events", "account_locks", "processes", "baselines",
                      "model_runs", "report_publications"):
            conn.execute("DELETE FROM %s WHERE task_id=?" % table, (task_id,))


def get_task(task_id):
    with _LOCK, connect() as conn:
        return _row(conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone())


def list_tasks(owner=None):
    with _LOCK, connect() as conn:
        if owner is None:
            rows = conn.execute("SELECT * FROM tasks ORDER BY created_at DESC")
        else:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE owner=? ORDER BY created_at DESC", (owner,))
        return [_row(r) for r in rows]


def event(task_id, state, name, detail=""):
    stamp = now()
    text = json.dumps(detail, ensure_ascii=False) if not isinstance(detail, str) else detail
    with _LOCK, connect() as conn:
        conn.execute("INSERT INTO events(task_id,time,state,event,detail) VALUES(?,?,?,?,?)",
                     (task_id, stamp, state, name, text[:4000]))
    try:
        path = run_dir(task_id) / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": stamp, "state": state, "event": name, "detail": detail},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def events(task_id, limit=200):
    with _LOCK, connect() as conn:
        rows = conn.execute(
            "SELECT time,state,event,detail FROM events WHERE task_id=? ORDER BY id DESC LIMIT ?",
            (task_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def acquire_lock(account, task_id, ttl_seconds=300):
    if not account:
        return True, "无账号锁"
    expires = time.time() + ttl_seconds
    with _LOCK, connect() as conn:
        conn.execute("DELETE FROM account_locks WHERE expires_at IS NOT NULL AND expires_at < ?",
                     (time.time(),))
        row = conn.execute("SELECT task_id FROM account_locks WHERE account=?", (account,)).fetchone()
        if row and row["task_id"] != task_id:
            return False, "账号 %s 正被任务 %s 占用" % (account, row["task_id"])
        conn.execute(
            "INSERT OR REPLACE INTO account_locks(account,task_id,acquired_at,expires_at,heartbeat_at) "
            "VALUES(?,?,?,?,?)", (account, task_id, now(), expires, now()))
    return True, "已获取账号锁（%ss 租约）" % ttl_seconds


def refresh_lock(task_id, ttl_seconds=300):
    with _LOCK, connect() as conn:
        conn.execute("UPDATE account_locks SET expires_at=?, heartbeat_at=? WHERE task_id=?",
                     (time.time() + ttl_seconds, now(), task_id))


def cleanup_expired_locks():
    with _LOCK, connect() as conn:
        conn.execute("DELETE FROM account_locks WHERE expires_at IS NOT NULL AND expires_at < ?",
                     (time.time(),))


def release_lock(task_id):
    with _LOCK, connect() as conn:
        conn.execute("DELETE FROM account_locks WHERE task_id=?", (task_id,))


def is_cancelled(task_id):
    row = get_task(task_id)
    return bool(row and row["state"] == "CANCELLED")


def add_process(task_id, script, pid):
    with _LOCK, connect() as conn:
        conn.execute("INSERT INTO processes(task_id,script,pid,started_at,status) VALUES(?,?,?,?,'running')",
                     (task_id, str(script), int(pid), now()))


def finish_process(pid, returncode, status="done"):
    with _LOCK, connect() as conn:
        conn.execute("UPDATE processes SET ended_at=?,status=?,returncode=? WHERE pid=? AND status='running'",
                     (now(), status, returncode, int(pid)))


def active_processes(task_id):
    with _LOCK, connect() as conn:
        rows = conn.execute("SELECT id,script,pid,started_at FROM processes WHERE task_id=? AND status='running'",
                            (task_id,)).fetchall()
    return [dict(r) for r in rows]


def terminate_processes(task_id):
    stopped = []
    for p in active_processes(task_id):
        pid = int(p["pid"])
        try:
            os.kill(pid, signal.SIGTERM)
            stopped.append(pid)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        finish_process(pid, None, "cancelled")
    return stopped


def save_baseline(task_id, qid, payload):
    with _LOCK, connect() as conn:
        conn.execute("INSERT INTO baselines(task_id,qid,payload,created_at) VALUES(?,?,?,?)",
                     (task_id, qid, json.dumps(payload, ensure_ascii=False), now()))


def latest_baseline(profile, target, exclude_task):
    with _LOCK, connect() as conn:
        rows = conn.execute(
            "SELECT b.task_id,b.qid,b.payload FROM baselines b JOIN tasks t ON t.task_id=b.task_id "
            "WHERE t.profile=? AND (t.target=? OR ?='') AND b.task_id<>? "
            "ORDER BY b.id DESC", (profile, target or "", target or "", exclude_task)).fetchall()
    out = {}
    for r in rows:
        if r["qid"] not in out:
            out[r["qid"]] = json.loads(r["payload"])
    return out


def save_model_run(task_id, meta):
    with _LOCK, connect() as conn:
        conn.execute("INSERT INTO model_runs(task_id,model_name,model_version,temperature,created_at) VALUES(?,?,?,?,?)",
                     (task_id, meta.get("name", ""), meta.get("version", ""), meta.get("temperature", 0), now()))


init_db()
