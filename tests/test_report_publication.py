# -*- coding: utf-8 -*-
"""报告发布快照最小回归测试。"""
from __future__ import annotations

from pathlib import Path

import platform_engine as engine
import platform_store as store
from platform_config import run_dir

PROFILE = "ontoqa-smoke-binary-v2"


def _make_done_task(task_id, owner="alice"):
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE, "verdict_mode": "binary"})
    engine._write(rd / "cases.json", [{"qid": "Q1", "prompt": "题", "expected": "要点"}])
    engine._write(rd / "results.json", {"Q1": {"verdict": "通过"}})
    engine._write(rd / "progress.json", {"Q1": {"answer": "回答"}})
    (rd / "report.html").write_text("<html><body>original report</body></html>", encoding="utf-8")
    store.save_task(task_id, "DONE", profile=PROFILE, title=task_id, owner=owner, stage="done")
    return rd


def test_publish_creates_snapshot_and_listing():
    task_id = "publish_task"
    rd = _make_done_task(task_id)
    actor = {"username": "alice", "role": "tester", "source": "session"}
    pub = engine.publish_report(task_id, actor, {"include_answers": True})
    snapshot = Path(pub["report_path"])
    assert snapshot.exists() and snapshot.is_relative_to(rd)
    assert snapshot.read_text(encoding="utf-8").startswith("<html>")
    assert pub["publisher"] == "alice" and pub["owner"] == "alice"
    assert any(x["publication_id"] == pub["publication_id"]
               for x in engine.list_report_views())
    store.purge_task(task_id)


def test_revoke_hides_publication_from_listing():
    task_id = "revoke_task"
    _make_done_task(task_id)
    actor = {"username": "alice", "role": "tester", "source": "session"}
    pub = engine.publish_report(task_id, actor, {"include_answers": False})
    assert any(x["publication_id"] == pub["publication_id"]
               for x in engine.list_report_views())
    engine.revoke_report(pub["publication_id"], actor)
    assert not any(x["publication_id"] == pub["publication_id"]
                   for x in engine.list_report_views())
    store.purge_task(task_id)


def test_publish_requires_done_task():
    task_id = "publish_not_done"
    rd = run_dir(task_id)
    store.purge_task(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "report.html").write_text("<html></html>", encoding="utf-8")
    store.save_task(task_id, "CREATED", profile=PROFILE, owner="alice")
    try:
        engine.publish_report(task_id,
                              {"username": "alice", "role": "tester", "source": "session"}, {})
    except ValueError:
        pass
    else:
        raise AssertionError("non-DONE task should not be publishable")
    store.purge_task(task_id)
