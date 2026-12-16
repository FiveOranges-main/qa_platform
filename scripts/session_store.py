# -*- coding: utf-8 -*-
"""持久化登录会话：只保存 token hash、用户名、角色和过期时间。

规则：
- 同一用户只保留最新一个有效会话
- 过期会话自动清理
- 退出登录立即删除
- 文件权限 600
- 不保存密码、不保存原始 token
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

from platform_config import project_root

_LOCK = threading.RLock()
_FILE = project_root() / "runs" / "sessions.json"
_TTL = int(os.environ.get("QA_SESSION_TTL") or 12 * 3600)
_STORE: dict[str, dict] = {}
_LOADED = False


def _hash(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _now() -> float:
    return time.time()


def _load() -> None:
    global _STORE, _LOADED
    with _LOCK:
        if _LOADED and _STORE is not None:
            return
        _STORE = {}
        if _FILE.is_file():
            try:
                raw = json.loads(_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key, value in raw.items():
                        if not isinstance(value, dict):
                            continue
                        try:
                            expires = float(value.get("expires", 0))
                        except (TypeError, ValueError):
                            continue
                        if expires <= _now():
                            continue
                        username = str(value.get("username") or "")
                        if not key or not username:
                            continue
                        _STORE[str(key)] = {
                            "username": username,
                            "role": str(value.get("role") or "viewer"),
                            "expires": expires,
                        }
            except (OSError, ValueError):
                _STORE = {}
        _LOADED = True


def _save() -> None:
    with _LOCK:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_name(_FILE.name + ".tmp")
        tmp.write_text(json.dumps(_STORE, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _FILE)
        try:
            os.chmod(_FILE, 0o600)
        except OSError:
            pass


def cleanup() -> None:
    _load()
    with _LOCK:
        now = _now()
        stale = [key for key, value in _STORE.items() if float(value.get("expires", 0)) <= now]
        for key in stale:
            _STORE.pop(key, None)
        if stale:
            _save()


def issue(username: str, role: str) -> str:
    """为新登录创建 token，并替换该用户已有会话。"""
    cleanup()
    username = str(username or "")
    if not username:
        raise ValueError("username required")
    token = secrets.token_urlsafe(32)
    with _LOCK:
        for key in [k for k, v in _STORE.items() if v.get("username") == username]:
            _STORE.pop(key, None)
        _STORE[_hash(token)] = {
            "username": username,
            "role": str(role or "viewer"),
            "expires": _now() + max(60, _TTL),
        }
        _save()
    return token


def get(token: str) -> dict | None:
    cleanup()
    key = _hash(token)
    with _LOCK:
        item = _STORE.get(key)
        return dict(item) if item else None


def delete(token: str) -> None:
    cleanup()
    with _LOCK:
        if _STORE.pop(_hash(token), None) is not None:
            _save()


def revoke_user(username: str) -> None:
    cleanup()
    with _LOCK:
        keys = [k for k, v in _STORE.items() if v.get("username") == username]
        for key in keys:
            _STORE.pop(key, None)
        if keys:
            _save()
