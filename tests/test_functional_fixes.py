# -*- coding: utf-8 -*-
"""本轮功能修复的最小回归测试。"""
from __future__ import annotations

import pytest

from pathlib import Path

import platform_engine as engine
import platform_store as store
from platform_config import run_dir

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "ontoqa-smoke-binary-v2"


def test_frontend_filter_handler_does_not_reference_global_last_tasks():
    html = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
    qa = (ROOT / "prototype" / "assets" / "qa.js").read_text(encoding="utf-8")
    tasks = (ROOT / "prototype" / "assets" / "views" / "tasks.js").read_text(encoding="utf-8")
    assert "renderTaskCenter(LAST_TASKS)" not in html
    assert "renderTaskCenterFiltered()" in html
    assert "function renderTaskCenterFiltered()" in qa
    assert "renderTaskCenterFiltered" in qa
    assert "numVal" in tasks.splitlines()[1]


def test_frontend_refresh_detail_when_drawer_open():
    qa = (ROOT / "prototype" / "assets" / "qa.js").read_text(encoding="utf-8")
    assert "drawerOpen" in qa
    assert "refreshTaskDetail(d)" in qa
    assert "hashchange" in qa


def test_esc_keeps_zero():
    core = (ROOT / "prototype" / "assets" / "lib" / "core.js").read_text(encoding="utf-8")
    assert "s==null?'':s" in core


def _setup_confirm_task(task_id):
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE, "verdict_mode": "binary"})
    engine._write(rd / "cases.json", [{"qid": "Q1", "prompt": "问题", "expected": "要点"}])
    engine._write(rd / "cases_original.json", [])
    engine._write(rd / "cases_candidate.json", [
        {"qid": "Q1", "prompt": "问题", "approved": True, "expected": "要点"}])
    engine._write(rd / "review_queue.json", [])
    engine._write(rd / "expansion_diff.json", {"added": [], "removed": [], "modified": []})
    engine._write(rd / "results.json", {})
    payload = {
        "profile": PROFILE,
        "mode": "expand_and_run",
        "expansion": {"filter_field_confirmed": False, "require_review": True},
    }
    store.save_task(task_id, "WAIT_CONFIRM", profile=PROFILE, payload=payload)


def test_confirm_task_skips_second_expansion():
    task_id = "confirm-loop-test"
    _setup_confirm_task(task_id)
    reviewed = [{"qid": "Q1", "approved": True}]
    engine._enqueue = lambda tid: None
    result = engine.confirm_task(task_id, {
        "filter_field_confirmed": True, "reviewed_items": reviewed})
    payload = store.get_task(task_id)["payload"]
    assert result["state"] == "VALIDATING"
    assert payload["expansion"]["filter_field_confirmed"] is True
    assert payload["expansion"]["require_review"] is False
    assert payload["rerun_skip_expand"] is True
    assert payload["pending_review"] is False
    store.purge_task(task_id)


def test_update_task_fields_can_clear_runtime_fields():
    task_id = "clear-fields-test"
    store.purge_task(task_id)
    store.save_task(task_id, "FAILED", retry_after=999999, report_path="old.html")
    store.update_task_fields(task_id, {"retry_after": None, "report_path": None})
    row = store.get_task(task_id)
    assert row["retry_after"] is None
    assert row["report_path"] is None
    store.purge_task(task_id)


def test_worker_loop_survives_watchdog_exception(monkeypatch):
    import queue
    import platform_engine as engine

    calls = {"list": 0}

    def fake_get(timeout=1):
        raise queue.Empty()

    def fake_list_tasks():
        calls["list"] += 1
        if calls["list"] == 1:
            raise RuntimeError("temporary DNS failure")
        raise KeyboardInterrupt()

    monkeypatch.setattr(engine._Q, "get", fake_get)
    monkeypatch.setattr(engine.store, "list_tasks", fake_list_tasks)
    monkeypatch.setattr(engine.time, "sleep", lambda seconds: None)

    with pytest.raises(KeyboardInterrupt):
        engine._loop()
    assert calls["list"] == 2


def test_worker_status_shape():
    import platform_engine as engine
    status = engine.worker_status()
    assert set(status) == {"alive", "queued", "running"}


def test_run_collect_dispatches_personal_agent(tmp_path, monkeypatch):
    import json
    import sys
    import run_collect

    rd = tmp_path
    curl = rd / "curl.txt"
    curl.write_text("curl", encoding="utf-8")
    cases = rd / "cases.json"
    cases.write_text(json.dumps([{"qid": "Q1", "prompt": "问题"}], ensure_ascii=False), encoding="utf-8")
    out = rd / "progress.json"
    calls = []

    def fake_call(cmd, env=None):
        calls.append((cmd, env))
        return 0

    monkeypatch.setattr(run_collect.subprocess, "call", fake_call)
    monkeypatch.setattr(run_collect, "adapter_script", lambda name, group: name)

    sys.argv = [
        "run_collect.py", "--transport", "personal_agent_api",
        "--api-config-json", json.dumps({"base_url": "https://onto.example",
                                         "assistant_ref": "erp-query"}),
        "--out", str(out), "--cases", str(cases), "--run", "--assistant-ref", "erp-query"]
    try:
        run_collect.main()
    except SystemExit as e:
        assert e.code == 0
    assert calls
    assert "personal_agent.py" in calls[0][0]
    cfg = json.loads((rd / "collect_config.json").read_text(encoding="utf-8"))
    assert cfg["transport"] == "personal_agent_api"
    assert cfg["api"]["assistant_ref"] == "erp-query"
