# -*- coding: utf-8 -*-
"""本地凭证库。

Cookie / CSRF 会保存到 runs/.credentials.json（已加入 .gitignore），
服务重启后自动恢复，供子进程注入环境变量；不会写入任务 curl.txt、SQLite 或日志。
本地文件仅做 base64 编码，不是强加密，请勿把仓库目录共享给不可信用户。
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import threading
from pathlib import Path

from curl_credentials import mask_summary

_LOCK = threading.RLock()
_STORE = {}
_CRED_FILE = Path(__file__).resolve().parent.parent / "runs" / ".credentials.json"


def _file_key(env_name, credential_id):
    return str(env_name or "QA_COOKIE").upper() + "::" + str(credential_id or "default")


def _load():
    if not _CRED_FILE.is_file():
        return
    try:
        raw = json.loads(_CRED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for file_key, encoded in raw.items():
        try:
            record = json.loads(base64.b64decode(encoded).decode("utf-8"))
        except Exception:
            continue
        if "::" not in file_key:
            continue
        env, cid = file_key.split("::", 1)
        _STORE[(env, cid)] = record


def _save():
    payload = {}
    for (env, cid), record in _STORE.items():
        encoded = base64.b64encode(json.dumps(record, ensure_ascii=False).encode("utf-8")).decode("ascii")
        payload[_file_key(env, cid)] = encoded
    _CRED_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CRED_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(_CRED_FILE, 0o600)
    except OSError:
        pass


def _key(env_name, credential_id):
    return (str(env_name or "QA_COOKIE").upper(), str(credential_id or "default"))


def put(env_name, credential_id, parsed):
    """保存解析后的凭证，返回脱敏摘要。"""
    cookie = str(parsed.get("cookie") or "")
    if not cookie:
        raise ValueError("cURL 中未解析到 Cookie")
    key = _key(env_name, credential_id)
    record = {
        "cookie": cookie,
        "cookies": dict(parsed.get("cookies") or {}),
        "csrf": str(parsed.get("csrf") or ""),
        "assistant_ref": parsed.get("assistant_ref", ""),
        "base_url": parsed.get("base_url", ""),
        "created_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _LOCK:
        _STORE[key] = record
        _save()
    summary = mask_summary(parsed)
    summary.update({
        "credential_id": key[1],
        "env": key[0],
        "stored_in": "local file",
        "created_at": record["created_at"],
    })
    return summary


def get(env_name, credential_id):
    with _LOCK:
        return dict(_STORE.get(_key(env_name, credential_id)) or {})


def env_for(env_name, credential_id):
    """返回可合并进子进程 os.environ 的字典。"""
    rec = get(env_name, credential_id)
    if not rec:
        return {}
    env = str(env_name or "QA_COOKIE").upper()
    out = {env: rec["cookie"]}
    if rec.get("csrf"):
        if env == "K3_COOKIE":
            out["K3_CSRF"] = rec["csrf"]
        elif env == "QA_COOKIE":
            out["QA_CSRF"] = rec["csrf"]
        else:
            out[env + "_CSRF"] = rec["csrf"]
    return out


def list_credentials():
    with _LOCK:
        return [
            {
                "env": key[0],
                "credential_id": key[1],
                "cookie_names": sorted(rec.get("cookies", {}).keys()),
                "cookie_count": len(rec.get("cookies", {})),
                "csrf_found": bool(rec.get("csrf")),
                "created_at": rec.get("created_at", ""),
            }
            for key, rec in sorted(_STORE.items())
        ]


def delete(env_name, credential_id):
    with _LOCK:
        existed = _STORE.pop(_key(env_name, credential_id), None) is not None
        if existed:
            _save()
        return existed


def clear():
    with _LOCK:
        _STORE.clear()
        _save()


_load()
