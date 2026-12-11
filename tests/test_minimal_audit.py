# -*- coding: utf-8 -*-
"""最小操作审计最小回归测试。"""
from __future__ import annotations

import json

import audit_store
import server


def test_audit_method_and_path_order():
    entry = audit_store.append(
        "POST", "/api/tasks", {"username": "alice", "role": "tester"}, 201,
        {"title": "测试任务"}, {"task_id": "t1", "ok": True})
    assert entry["method"] == "POST"
    assert entry["path"] == "/api/tasks"
    rows = [json.loads(x) for x in audit_store._FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert any(r["method"] == "POST" and r["path"] == "/api/tasks" for r in rows)


def test_audit_get_path_selection():
    handler = server.Handler.__new__(server.Handler)
    assert handler._audit_get_path("/api/tasks/t1/cases")
    assert handler._audit_get_path("/api/tasks/t1/report")
    assert handler._audit_get_path("/reports/pub_1/report")
    assert handler._audit_get_path("/api/users")
    assert not handler._audit_get_path("/api/health")
    assert not handler._audit_get_path("/prototype/assets/qa.js")
