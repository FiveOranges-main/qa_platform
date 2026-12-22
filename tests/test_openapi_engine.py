# -*- coding: utf-8 -*-
"""开放测试平台业务层回归测试。"""
from __future__ import annotations

import openapi_engine as oe
import platform_engine as engine
import platform_store as store


def _clean(agent_id, set_ids, plan_ids, run_ids):
    for plan_id in plan_ids:
        store.delete_test_plan(plan_id)
    for set_id in set_ids:
        store.delete_test_set(set_id)
    store.delete_agent(agent_id)
    with store._LOCK, store.connect() as conn:
        for run_id in run_ids:
            store._execute(conn, "DELETE FROM test_runs WHERE run_id=?", (run_id,))


def test_plan_selection_smoke_and_regression(monkeypatch):
    agent_id, set_ids, plan_ids = "oe-agent", ["oe-set-a", "oe-set-b"], ["oe-plan-smoke", "oe-plan-reg"]
    _clean(agent_id, set_ids, plan_ids, [])
    try:
        oe.save_agent({"agent_id": agent_id, "name": "OE Agent", "assistant_ref": "erp-query"})
        for set_id, name in zip(set_ids, ["基础查询集", "订单履约集"]):
            oe.save_test_set({"set_id": set_id, "agent_id": agent_id, "name": name})
        oe.import_test_cases(set_ids[0], [
            {"qid": "A1", "prompt": "A1", "tags": ["smoke"]},
            {"qid": "A2", "prompt": "A2", "tags": []},
        ])
        oe.import_test_cases(set_ids[1], [
            {"qid": "B1", "prompt": "B1", "tags": []},
            {"qid": "B2", "prompt": "B2", "tags": []},
        ])

        oe.save_test_plan({"plan_id": plan_ids[0], "agent_id": agent_id, "name": "冒烟",
                           "type": "smoke", "set_ids": set_ids,
                           "strategy": {"type": "smoke", "per_set_count": 1, "prefer_tag": "smoke"}})
        oe.publish_test_plan(plan_ids[0])
        preview = oe.preview_plan(plan_ids[0])
        assert [x["qid"] for x in preview["selected"]] == ["A1", "B1"]

        oe.save_test_plan({"plan_id": plan_ids[1], "agent_id": agent_id, "name": "回归",
                           "type": "regression", "set_ids": set_ids,
                           "strategy": {"type": "regression"}})
        oe.publish_test_plan(plan_ids[1])
        preview = oe.preview_plan(plan_ids[1])
        assert [x["qid"] for x in preview["selected"]] == ["A1", "A2", "B1", "B2"]
    finally:
        _clean(agent_id, set_ids, plan_ids, [])


def test_run_plan_creates_run_and_snapshot(monkeypatch):
    agent_id, set_ids, plan_ids = "oe-agent-run", ["oe-set-run"], ["oe-plan-run"]
    run_ids = []
    _clean(agent_id, set_ids, plan_ids, [])
    try:
        oe.save_agent({"agent_id": agent_id, "name": "OE Agent Run",
                       "payload": {"target": {"curl_file": "/tmp/fake-curl.txt",
                                              "cookie_env": "QA_COOKIE",
                                              "assistant_ref": "erp-query"}}})
        oe.save_test_set({"set_id": set_ids[0], "agent_id": agent_id, "name": "基础查询集"})
        oe.import_test_cases(set_ids[0], [{"qid": "Q1", "prompt": "问题一", "expected": "答案"}])
        oe.save_test_plan({"plan_id": plan_ids[0], "agent_id": agent_id, "name": "运行计划",
                           "type": "smoke", "set_ids": set_ids,
                           "strategy": {"type": "smoke", "per_set_count": 1}})
        oe.publish_test_plan(plan_ids[0])

        made = {}
        enqueued = []

        def fake_create_task(payload, actor=None):
            made["payload"] = payload
            return {"task_id": "task-oe", "state": "CREATED"}

        monkeypatch.setattr(engine, "create_task", fake_create_task)
        monkeypatch.setattr(engine, "_enqueue", lambda task_id: enqueued.append(task_id))

        run = oe.run_plan(plan_ids[0], {"request_id": "req-oe-1"})
        run_ids.append(run["run_id"])
        assert run["state"] == "CREATED"
        assert len(made["payload"]["cases"]["inline"]) == 1
        assert made["payload"]["cases"]["inline"][0]["qid"] == "Q1"
        assert enqueued == ["task-oe"]

        monkeypatch.setattr(store, "get_task", lambda task_id: {
            "state": "DONE", "report_path": "/tmp/report.html", "error": ""})
        view = oe.get_run(run["run_id"])
        assert view["state"] == "DONE"
        assert view["report_url"] == "/tasks/task-oe/report"
    finally:
        _clean(agent_id, set_ids, plan_ids, run_ids)
