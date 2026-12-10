# -*- coding: utf-8 -*-
"""本地操作审计：JSONL 追加写，文件不进入 Git。"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

from platform_config import project_root

_LOCK = threading.RLock()
_FILE = project_root() / "runs" / "audit.jsonl"
_SENSITIVE = {"password", "new_password", "curl_text", "content_base64", "token", "api_token"}


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in _SENSITIVE}
    if isinstance(value, list):
        return [_clean(x) for x in value[:20]]
    text = str(value)
    return text[:300]


def append(method, path, actor, status, body=None, result=None):
    entry = {
        "time": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "actor": (actor or {}).get("username") or (actor or {}).get("name") or "anonymous",
        "role": (actor or {}).get("role") or "anonymous",
        "method": str(method or ""),
        "path": str(path or ""),
        "status": int(status or 0),
        "detail": _clean(body or {}),
        "result": _clean(result or {}),
    }
    with _LOCK:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        with _FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read(limit=200):
    limit = max(1, min(int(limit or 200), 1000))
    with _LOCK:
        if not _FILE.is_file():
            return []
        lines = _FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return list(reversed(out))
