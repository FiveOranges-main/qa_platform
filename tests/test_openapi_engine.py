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


def test_save_agent_personal_api_requires_core_fields():
    import openapi_engine as oe

    try:
        oe.save_agent({"name": "缺配置 Agent", "transport": "personal_agent_api",
                       "assistant_ref": "erp-query"})
    except ValueError as e:
        assert "base_url" in str(e) and "principal_ref" in str(e)
    else:
        raise AssertionError("正式 API 缺 core 字段应报错")

    agent = oe.save_agent({
        "name": "正式 API Agent", "transport": "personal_agent_api",
        "assistant_ref": "erp-query", "api_base_url": "https://onto.example",
        "api_principal_ref": "qa-service-user",
    })
    try:
        assert agent["payload"]["transport"] == "personal_agent_api"
        assert agent["payload"]["api"]["base_url"] == "https://onto.example"
        assert agent["payload"]["api"]["client_id_env"] == "PA_CLIENT_ID"
    finally:
        store.delete_agent(agent["agent_id"])


def test_save_agent_suggested_sets():
    import openapi_engine as oe

    agent = oe.save_agent({
        "name": "带推荐测试集的 Agent", "assistant_ref": "erp-query",
        "suggested_sets": "基础查询集\n订单履约集，BOM 集",
    })
    try:
        assert agent["payload"]["suggested_sets"] == ["基础查询集", "订单履约集", "BOM 集"]
    finally:
        store.delete_agent(agent["agent_id"])


def test_save_agent_preserves_existing_payload():
    import openapi_engine as oe

    agent = oe.save_agent({
        "name": "保留配置 Agent", "assistant_ref": "erp-query",
        "payload": {"target": {"curl_file": "/tmp/curl.txt", "cookie_env": "QA_COOKIE",
                               "assistant_ref": "erp-query"}},
    })
    try:
        edited = oe.save_agent({"agent_id": agent["agent_id"], "name": "改名 Agent",
                                "suggested_sets": "基础查询集"})
        assert edited["name"] == "改名 Agent"
        assert edited["payload"]["target"]["curl_file"] == "/tmp/curl.txt"
        assert edited["payload"]["suggested_sets"] == ["基础查询集"]
    finally:
        store.delete_agent(agent["agent_id"])


def test_edit_published_plan_requires_republish_and_bumps_version():
    import openapi_engine as oe

    agent_id, set_id, plan_id = "oe-version-agent", "oe-version-set", "oe-version-plan"
    from tests.test_openapi_engine import _clean
    _clean(agent_id, [set_id], [plan_id], [])
    try:
        oe.save_agent({"agent_id": agent_id, "name": "版本 Agent", "assistant_ref": "erp-query"})
        oe.save_test_set({"set_id": set_id, "agent_id": agent_id, "name": "基础查询集"})
        oe.import_test_cases(set_id, [{"qid": "V1", "prompt": "问题"}])
        oe.save_test_plan({"plan_id": plan_id, "agent_id": agent_id, "name": "版本计划",
                           "type": "smoke", "set_ids": [set_id], "profile": "profile-a"})
        oe.publish_test_plan(plan_id)
        assert store.get_test_plan(plan_id)["status"] == "enabled"
        assert store.get_test_plan(plan_id)["version"] == 1

        edited = oe.save_test_plan({"plan_id": plan_id, "agent_id": agent_id, "name": "版本计划",
                                    "type": "smoke", "set_ids": [set_id], "profile": "profile-b"})
        assert edited["status"] == "draft"
        assert edited["version"] == 1

        published = oe.publish_test_plan(plan_id)
        assert published["version"] == 2
        assert published["payload"]["config"]["profile"] == "profile-b"
        assert store.get_test_plan(plan_id)["status"] == "enabled"
    finally:
        _clean(agent_id, [set_id], [plan_id], [])


def test_list_all_plans_includes_profile():
    import openapi_engine as oe

    agent_id, set_id, plan_id = "oe-profile-agent", "oe-profile-set", "oe-profile-plan"
    from tests.test_openapi_engine import _clean
    _clean(agent_id, [set_id], [plan_id], [])
    try:
        oe.save_agent({"agent_id": agent_id, "name": "Profile Agent", "assistant_ref": "erp-query"})
        oe.save_test_set({"set_id": set_id, "agent_id": agent_id, "name": "基础查询集"})
        oe.import_test_cases(set_id, [{"qid": "P1", "prompt": "问题"}])
        oe.save_test_plan({"plan_id": plan_id, "agent_id": agent_id, "name": "Profile 计划",
                           "type": "smoke", "set_ids": [set_id], "profile": "profile-x"})
        row = next(p for p in oe.list_all_plans() if p["plan_id"] == plan_id)
        assert row["profile"] == "profile-x"
    finally:
        _clean(agent_id, [set_id], [plan_id], [])
