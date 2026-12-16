# -*- coding: utf-8 -*-
"""持久化登录会话最小回归测试。"""
from __future__ import annotations

import json

import session_store


def _reset(tmp_path, monkeypatch):
    monkeypatch.setattr(session_store, "_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(session_store, "_STORE", {})
    monkeypatch.setattr(session_store, "_LOADED", False)


def test_issue_get_and_persist(tmp_path, monkeypatch):
    _reset(tmp_path, monkeypatch)
    token = session_store.issue("alice", "admin")
    assert session_store.get(token)["username"] == "alice"

    raw = session_store._FILE.read_text(encoding="utf-8")
    assert token not in raw
    assert "alice" in raw
    assert "password" not in raw

    monkeypatch.setattr(session_store, "_STORE", {})
    monkeypatch.setattr(session_store, "_LOADED", False)
    assert session_store.get(token)["username"] == "alice"


def test_one_user_keeps_latest_session(tmp_path, monkeypatch):
    _reset(tmp_path, monkeypatch)
    old = session_store.issue("alice", "admin")
    new = session_store.issue("alice", "admin")
    assert session_store.get(old) is None
    assert session_store.get(new)["username"] == "alice"


def test_delete_session(tmp_path, monkeypatch):
    _reset(tmp_path, monkeypatch)
    token = session_store.issue("alice", "admin")
    session_store.delete(token)
    assert session_store.get(token) is None


def test_expired_session_is_removed(tmp_path, monkeypatch):
    _reset(tmp_path, monkeypatch)
    token = session_store.issue("alice", "admin")
    data = json.loads(session_store._FILE.read_text(encoding="utf-8"))
    key = session_store._hash(token)
    data[key]["expires"] = 1
    session_store._FILE.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(session_store, "_STORE", {})
    monkeypatch.setattr(session_store, "_LOADED", False)
    assert session_store.get(token) is None
