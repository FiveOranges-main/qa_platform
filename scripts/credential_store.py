# -*- coding: utf-8 -*-
"""进程内临时凭证库。

Cookie / CSRF 只存在于当前服务进程内存，供子进程注入环境变量；
不写文件、不写 SQLite、不写日志。服务重启后需要重新粘贴 cURL。
"""
from __future__ import annotations

import datetime as dt
import threading

from curl_credentials import mask_summary

_LOCK = threading.RLock()
_STORE = {}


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
    summary = mask_summary(parsed)
    summary.update({
        "credential_id": key[1],
        "env": key[0],
        "stored_in": "memory",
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
        return _STORE.pop(_key(env_name, credential_id), None) is not None


def clear():
    with _LOCK:
        _STORE.clear()
