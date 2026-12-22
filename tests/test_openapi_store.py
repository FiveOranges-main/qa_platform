# -*- coding: utf-8 -*-
"""开放测试平台数据模型回归测试。"""
from __future__ import annotations

import platform_store as store


def _cleanup(agent_id, set_id, plan_id, run_id):
    store.delete_test_plan(plan_id)
    store.delete_test_set(set_id)
    store.delete_agent(agent_id)
    with store._LOCK, store.connect() as conn:
        store._execute(conn, "DELETE FROM test_runs WHERE run_id=?", (run_id,))


def test_openapi_store_crud():
    agent_id, set_id, plan_id, run_id = "t-agent", "t-set", "t-plan", "t-run"
    _cleanup(agent_id, set_id, plan_id, run_id)
    try:
        store.save_agent(agent_id, "测试 Agent", "erp-query", payload={"target": "local"})
        assert store.get_agent(agent_id)["name"] == "测试 Agent"
        assert len(store.list_agents()) >= 1

        store.save_test_set(set_id, agent_id, "基础查询集", "基础功能")
        assert store.get_test_set(set_id)["agent_id"] == agent_id
        assert len(store.list_test_sets(agent_id)) == 1

        case = {"qid": "Q1", "prompt": "测试问题", "expected": "答案"}
        store.save_test_case(set_id, agent_id, "Q1", case, tags=["smoke"], priority="P0")
        cases = store.list_test_cases(set_id)
        assert len(cases) == 1
        assert cases[0]["tags"] == ["smoke"]
        assert cases[0]["priority"] == "P0"

        plan = {"set_ids": [set_id], "strategy": {"type": "smoke"}}
        store.save_test_plan(plan_id, "冒烟计划", agent_id, "smoke", "enabled", 1, plan)
        store.save_plan_version(plan_id, 1, plan)
        assert store.get_test_plan(plan_id)["version"] == 1
        assert store.get_plan_version(plan_id, 1)["payload"]["set_ids"] == [set_id]

        store.save_test_run(run_id, plan_id, 1, "CREATED", request_id="req-1", payload={"x": 1})
        assert store.get_test_run(run_id)["state"] == "CREATED"
        store.update_test_run(run_id, state="DONE", report_path="/reports/x.html")
        assert store.get_test_run(run_id)["report_path"] == "/reports/x.html"
    finally:
        _cleanup(agent_id, set_id, plan_id, run_id)
