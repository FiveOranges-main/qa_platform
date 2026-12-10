# -*- coding: utf-8 -*-
"""本地用户与操作审计最小回归测试。"""
from __future__ import annotations

import pytest

import audit_store
import user_store
import manage_users


def test_first_user_is_admin_and_password_is_hashed(tmp_path, monkeypatch):
    monkeypatch.setattr(user_store, "_FILE", tmp_path / "users.json")
    username = "first_admin_test"
    try:
        result = user_store.create_user(username, "admin-pass-123", "viewer")
        assert result["role"] == "admin"
        item = user_store.get_user(username)
        assert item["hash"] != "admin-pass-123"
        assert user_store.verify_user(username, "admin-pass-123")["role"] == "admin"
        assert user_store.verify_user(username, "wrong-pass") is None
    finally:
        try:
            user_store.delete_user(username)
        except (KeyError, ValueError):
            pass


def test_role_changes_are_validated(tmp_path, monkeypatch):
    monkeypatch.setattr(user_store, "_FILE", tmp_path / "users.json")
    username = "role_user_test"
    try:
        user_store.create_user("second_admin_test", "admin-pass-456", "admin")
        user_store.create_user(username, "tester-pass-123", "tester")
        assert user_store.set_role(username, "viewer")["role"] == "viewer"
        with pytest.raises(ValueError, match="角色"):
            user_store.set_role(username, "owner")
        with pytest.raises(ValueError, match="8 位"):
            user_store.set_password(username, "short")
    finally:
        try:
            user_store.delete_user(username)
        except (KeyError, ValueError):
            pass


def test_audit_sanitizes_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(audit_store, "_FILE", tmp_path / "audit.jsonl")
    entry = audit_store.append(
        "POST", "/api/login", {"username": "alice", "role": "admin"}, 200,
        {"username": "alice", "password": "secret-pass", "curl_text": "Cookie: x=y"},
        {"token": "session-secret", "user": {"username": "alice"}},
    )
    assert entry["actor"] == "alice"
    blob = str(entry)
    assert "secret-pass" not in blob
    assert "Cookie: x=y" not in blob
    assert "session-secret" not in blob


def test_manage_users_module_importable():
    assert callable(manage_users.main)


def test_audit_read_returns_latest_first(tmp_path, monkeypatch):
    monkeypatch.setattr(audit_store, "_FILE", tmp_path / "audit.jsonl")
    audit_store.append("POST", "/api/tasks", {"username": "alice", "role": "admin"}, 201, {}, {})
    rows = audit_store.read(10)
    assert rows
    assert rows[0]["path"] == "/api/tasks"
