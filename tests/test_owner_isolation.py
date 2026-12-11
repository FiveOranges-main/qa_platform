# -*- coding: utf-8 -*-
"""任务 owner 与多人数据隔离最小回归测试。"""
from __future__ import annotations

import credential_store
import platform_engine as engine
import platform_store as store
from platform_config import run_dir


PROFILE = "ontoqa-smoke-binary-v2"


def _make_task(task_id, owner):
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE, "verdict_mode": "binary", "title": task_id})
    engine._write(rd / "cases.json", [])
    engine._write(rd / "results.json", {})
    engine._write(rd / "progress.json", {})
    store.save_task(task_id, "DONE", profile=PROFILE, title=task_id, owner=owner)
    return rd


def test_owner_is_stored_and_listed():
    _make_task("owner_a_task", "alice")
    _make_task("owner_b_task", "bob")
    alice_ids = {r["task_id"] for r in store.list_tasks(owner="alice")}
    bob_ids = {r["task_id"] for r in store.list_tasks(owner="bob")}
    assert "owner_a_task" in alice_ids and "owner_b_task" not in alice_ids
    assert "owner_b_task" in bob_ids and "owner_a_task" not in bob_ids
    assert any(v.get("owner") == "alice" for v in engine.list_views(
        {"username": "alice", "role": "tester", "source": "session"}))
    for tid in ("owner_a_task", "owner_b_task"):
        store.purge_task(tid)


def test_can_access_task_enforces_owner_and_role():
    row = {"owner": "alice"}
    assert engine.can_access_task(row, {"username": "alice", "role": "tester", "source": "session"})
    assert not engine.can_access_task(row, {"username": "bob", "role": "tester", "source": "session"})
    assert not engine.can_access_task(row, {"username": "bob", "role": "viewer", "source": "session"}, write=True)
    assert engine.can_access_task(row, {"username": "admin", "role": "admin", "source": "session"})
    assert engine.can_access_task(row, {"username": "api-token", "role": "admin",
                                        "source": "api_token"})


def test_get_task_view_rejects_foreign_owner():
    _make_task("owner_private_task", "alice")
    try:
        engine.get_task_view("owner_private_task",
                             {"username": "bob", "role": "tester", "source": "session"})
    except KeyError:
        pass
    else:
        raise AssertionError("foreign owner should not read task view")
    data = engine.get_task_view("owner_private_task",
                                {"username": "admin", "role": "admin", "source": "session"})
    assert data["task"]["owner"] == "alice"
    store.purge_task("owner_private_task")


def test_credential_ids_are_namespaced_by_owner():
    assert credential_store.scoped_id("local", "abc") == "abc"
    assert credential_store.scoped_id("alice", "abc") == "alice::abc"
    assert credential_store.scoped_id("bob", "abc") == "bob::abc"
