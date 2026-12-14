# -*- coding: utf-8 -*-
"""把现有 SQLite 数据迁移到 PostgreSQL。

用法：
  python scripts/migrate_sqlite_to_pg.py \
    --sqlite runs/platform.sqlite3 \
    --postgres-url "postgresql://user:pass@host:5432/db"

注意：目标库中的同名表会被清空后重写，迁移前应备份。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from platform_config import load_config

TABLES = (
    "tasks", "events", "account_locks", "processes",
    "baselines", "model_runs", "report_publications",
)
ID_TABLES = ("events", "processes", "baselines", "model_runs")


def _source_path(arg):
    if arg:
        return Path(arg)
    return Path(load_config()["paths"]["db"])


def _target_url(arg):
    return arg or os.environ.get("QA_DATABASE_URL") or (load_config().get("database") or {}).get("url", "")


def _columns(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _reset_sequence(conn, table):
    if table not in ID_TABLES:
        return
    sql = (
        "SELECT setval(pg_get_serial_sequence(%s,'id'), "
        "COALESCE((SELECT MAX(id) FROM %s), 1))" % ("%s", table))
    conn.execute(sql, (table,))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", default="", help="源 SQLite 文件，默认读取配置中的 paths.db")
    parser.add_argument("--postgres-url", default="", help="目标 PostgreSQL URL，默认读取 QA_DATABASE_URL")
    args = parser.parse_args()

    src = _source_path(args.sqlite)
    url = _target_url(args.postgres_url)
    if not src.exists():
        raise SystemExit("SQLite 文件不存在: %s" % src)
    if not url:
        raise SystemExit("缺少 PostgreSQL URL")

    try:
        import psycopg
    except ImportError:
        raise SystemExit("缺少 psycopg，请先执行 pip install -r requirements.txt")

    print("源 SQLite: %s" % src)
    print("目标 PostgreSQL: %s" % url.split("@")[-1])

    # 设置环境变量，让 platform_store 的 init_db 走 PostgreSQL schema。
    os.environ["QA_DATABASE_BACKEND"] = "postgres"
    os.environ["QA_DATABASE_URL"] = url

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import platform_store as store

    counts = {}
    with sqlite3.connect(str(src)) as sconn:
        sconn.row_factory = sqlite3.Row
        with psycopg.connect(url) as pconn:
            with pconn.cursor() as cur:
                for table in TABLES:
                    columns = _columns(sconn, table)
                    rows = sconn.execute("SELECT * FROM %s" % table).fetchall()
                    counts[table] = len(rows)
                    cur.execute("DELETE FROM %s" % table)
                    if not rows:
                        continue
                    placeholders = ",".join(["%s"] * len(columns))
                    sql = "INSERT INTO %s(%s) VALUES(%s)" % (
                        table, ",".join(columns), placeholders)
                    payload = []
                    for row in rows:
                        values = []
                        for col in columns:
                            value = row[col]
                            values.append(value)
                        payload.append(tuple(values))
                    cur.executemany(sql, payload)
                for table in ID_TABLES:
                    _reset_sequence(cur, table)

    for table, count in counts.items():
        print("%-20s %d rows" % (table, count))
    print("迁移完成。")


if __name__ == "__main__":
    main()
