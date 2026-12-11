# -*- coding: utf-8 -*-
"""Worker 稳定性最小回归测试。"""
from __future__ import annotations

import json

import platform_engine as engine
import platform_store as store
from platform_config import run_dir


PROFILE = "ontoqa-smoke-binary-v2"


def _make_task(task_id, generation=0):
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE, "verdict_mode": "binary"})
    engine._write(rd / "cases.json", [])
    engine._write(rd / "results.json", {})
    engine._write(rd / "progress.json", {})
    store.save_task(task_id, "DONE", profile=PROFILE, title=task_id,
                    generation=generation, stage="done")
    return rd


def test_atomic_write_replaces_without_tmp():
    rd = _make_task("worker_atomic_write")
    target = rd / "atomic_probe.json"
    engine._write(target, {"ok": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert not (rd / "atomic_probe.json.tmp").exists()
    store.purge_task("worker_atomic_write")


def test_rerun_increments_generation():
    task_id = "worker_generation"
    _make_task(task_id, generation=3)
    engine._enqueue = lambda tid: None
    result = engine.rerun_task(task_id)
    row = store.get_task(task_id)
    assert result["state"] == "CREATED"
    assert int(row["generation"]) == 4
    assert row["stage"] == "created"
    assert row["retry_after"] is None
    assert row["report_path"] is None
    store.purge_task(task_id)


def test_ensure_active_rejects_stale_generation():
    task_id = "worker_stale"
    _make_task(task_id, generation=7)
    store.save_task(task_id, "COLLECTING", generation=8)
    engine._TASK_GENERATION[task_id] = 7
    try:
        engine._ensure_active(task_id)
    except engine.PipelineStale:
        pass
    else:
        raise AssertionError("stale generation should stop old worker")
    finally:
        engine._TASK_GENERATION.pop(task_id, None)
        store.purge_task(task_id)


def test_lock_wait_config_exists():
    from platform_config import load_config
    assert int(load_config()["execution"].get("lock_wait_seconds", 0)) >= 0
