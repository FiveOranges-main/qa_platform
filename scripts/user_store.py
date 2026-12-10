# -*- coding: utf-8 -*-
"""本地用户存储：PBKDF2 密码哈希，用户数据不进入 Git。"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import threading
from pathlib import Path

from platform_config import project_root

ROLES = ("admin", "tester", "viewer")
_NAME = re.compile(r"^[A-Za-z0-9_.-]{2,40}$")
_LOCK = threading.RLock()
_FILE = project_root() / "config" / "users.json"
_ITERATIONS = 120_000


def _empty():
    return {"version": 1, "users": {}}


def _load():
    if not _FILE.is_file():
        return _empty()
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
            return _empty()
        return data
    except (OSError, ValueError):
        return _empty()


def _save(data):
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _FILE)


def _hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", str(password).encode("utf-8"),
        bytes.fromhex(salt), _ITERATIONS).hex()


def has_users():
    with _LOCK:
        return bool(_load()["users"])


def list_users():
    with _LOCK:
        data = _load()
    return [{"username": name, "role": item.get("role"),
             "created_at": item.get("created_at", "")}
            for name, item in sorted(data["users"].items())]


def get_user(username):
    with _LOCK:
        return _load()["users"].get(str(username or ""))


def create_user(username, password, role="tester"):
    username = str(username or "").strip()
    if not _NAME.match(username):
        raise ValueError("用户名只能包含字母、数字、点、下划线和连字符，长度 2-40")
    if role not in ROLES:
        raise ValueError("角色必须是 admin / tester / viewer")
    password = str(password or "")
    if len(password) < 8:
        raise ValueError("密码至少 8 位")
    salt = secrets.token_hex(16)
    with _LOCK:
        data = _load()
        if username in data["users"]:
            raise ValueError("用户已存在: %s" % username)
        first_admin = not data["users"]
        final_role = "admin" if first_admin else role
        data["users"][username] = {
            "role": final_role,
            "salt": salt,
            "hash": _hash(password, salt),
            "created_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save(data)
    return {"username": username, "role": final_role}


def verify_user(username, password):
    item = get_user(username)
    if not item:
        return None
    try:
        if secrets.compare_digest(item.get("hash", ""), _hash(password, item.get("salt", ""))):
            return {"username": username, "role": item.get("role", "viewer")}
    except (ValueError, TypeError):
        return None
    return None


def set_role(username, role):
    if role not in ROLES:
        raise ValueError("角色必须是 admin / tester / viewer")
    with _LOCK:
        data = _load()
        item = data["users"].get(str(username or ""))
        if not item:
            raise KeyError(username)
        if item.get("role") == "admin" and role != "admin":
            active_admins = [x for x in data["users"].values() if x.get("role") == "admin"]
            if len(active_admins) <= 1:
                raise ValueError("至少要保留一个管理员")
        item["role"] = role
        _save(data)
    return {"username": username, "role": role}


def set_password(username, password):
    password = str(password or "")
    if len(password) < 8:
        raise ValueError("密码至少 8 位")
    with _LOCK:
        data = _load()
        item = data["users"].get(str(username or ""))
        if not item:
            raise KeyError(username)
        salt = secrets.token_hex(16)
        item["salt"] = salt
        item["hash"] = _hash(password, salt)
        _save(data)
    return {"username": username, "updated": True}


def delete_user(username):
    with _LOCK:
        data = _load()
        item = data["users"].get(str(username or ""))
        if not item:
            raise KeyError(username)
        if item.get("role") == "admin":
            active_admins = [x for x in data["users"].values() if x.get("role") == "admin"]
            if len(active_admins) <= 1:
                raise ValueError("至少要保留一个管理员")
        del data["users"][str(username)]
        _save(data)
    return {"username": username, "deleted": True}


def bootstrap_from_env():
    """首次启动可用 QA_ADMIN_USER / QA_ADMIN_PASSWORD 创建管理员。"""
    username = os.environ.get("QA_ADMIN_USER", "").strip()
    password = os.environ.get("QA_ADMIN_PASSWORD", "")
    if not username or not password or has_users():
        return None
    return create_user(username, password, "admin")
