# -*- coding: utf-8 -*-
"""开放测试平台业务层回归测试。"""
from __future__ import annotations

import openapi_engine as oe
import platform_engine as engine
import platform_store as store
from personal_agent_api import ApiError


def _clean(set_ids, plan_ids, run_ids):
    for plan_id in plan_ids:
        store.delete_test_plan(plan_id)
    for set_id in set_ids:
        store.delete_test_set(set_id)
    with store._LOCK, store.connect() as conn:
        for run_id in run_ids:
            store._execute(conn, "DELETE FROM test_runs WHERE run_id=?", (run_id,))


def _fake_agents():
    return [
        {"assistant_ref": "erp-query", "display_name": "ERP 问答", "suggested_sets": ["基础查询集"]},
        {"assistant_ref": "sales-agent", "display_name": "销售分析", "suggested_sets": ["销售汇总集"]},
    ]


def test_list_agents_is_live_and_fails_without_fallback(monkeypatch):
    def boom():
        raise ApiError("boom", code="NETWORK_ERROR")

    monkeypatch.setattr(oe, "discover_agents", boom)
    try:
        oe.list_agents()
    except RuntimeError as e:
        assert "正式 Agent API 不可用" in str(e)
    else:
        raise AssertionError("Agent 发现失败应抛错，不应回退缓存")


def test_plan_selection_smoke_and_regression(monkeypatch):
    set_ids = ["oe-set-a", "oe-set-b", "oe-set-c"]
    plan_ids = ["oe-plan-smoke", "oe-plan-reg"]
    _clean(set_ids, plan_ids, [])
    monkeypatch.setattr(oe, "discover_agents", _fake_agents)
    try:
        oe.save_test_set({"set_id": set_ids[0], "agent_ref": "erp-query", "name": "基础查询集"})
        oe.save_test_set({"set_id": set_ids[1], "agent_ref": "erp-query", "name": "订单履约集"})
        oe.save_test_set({"set_id": set_ids[2], "agent_ref": "sales-agent", "name": "销售汇总集"})
        oe.import_test_cases(set_ids[0], [
            {"qid": "A1", "prompt": "A1", "tags": ["smoke"]},
            {"qid": "A2", "prompt": "A2"},
        ])
        oe.import_test_cases(set_ids[1], [{"qid": "B1", "prompt": "B1"}])
        oe.import_test_cases(set_ids[2], [{"qid": "S1", "prompt": "S1"}])

        oe.save_test_plan({"plan_id": plan_ids[0], "name": "冒烟", "type": "smoke",
                           "scope": "all", "strategy": {"type": "smoke", "per_set_count": 1,
                                                        "prefer_tag": "smoke"}})
        oe.publish_test_plan(plan_ids[0])
        preview = oe.preview_plan(plan_ids[0])
        assert [(x["assistant_ref"], x["qid"]) for x in preview["selected"]] == [
            ("erp-query", "A1"), ("erp-query", "B1"), ("sales-agent", "S1")]

        oe.save_test_plan({"plan_id": plan_ids[1], "name": "回归", "type": "regression",
                           "scope": "all", "strategy": {"type": "regression"}})
        oe.publish_test_plan(plan_ids[1])
        preview = oe.preview_plan(plan_ids[1])
        assert [x["qid"] for x in preview["selected"]] == ["A1", "A2", "B1", "S1"]
    finally:
        _clean(set_ids, plan_ids, [])


def test_run_plan_cases_carry_assistant_ref_and_use_api_transport(monkeypatch):
    set_ids = ["oe-set-run"]
    plan_ids = ["oe-plan-run"]
    run_ids = []
    _clean(set_ids, plan_ids, [])
    monkeypatch.setattr(oe, "discover_agents", _fake_agents)
    try:
        oe.save_test_set({"set_id": set_ids[0], "agent_ref": "erp-query", "name": "基础查询集"})
        oe.import_test_cases(set_ids[0], [{"qid": "Q1", "prompt": "问题一", "expected": "答案"}])
        oe.save_test_plan({"plan_id": plan_ids[0], "name": "运行计划", "type": "smoke",
                           "scope": "all", "strategy": {"type": "smoke", "per_set_count": 1}})
        oe.publish_test_plan(plan_ids[0])

        made, enqueued = {}, []

        def fake_create_task(payload, actor=None):
            made["payload"] = payload
            return {"task_id": "task-oe", "state": "CREATED"}

        monkeypatch.setattr(engine, "create_task", fake_create_task)
        monkeypatch.setattr(engine, "_enqueue", lambda task_id: enqueued.append(task_id))

        run = oe.run_plan(plan_ids[0], {"request_id": "req-oe-1"})
        run_ids.append(run["run_id"])
        payload = made["payload"]
        assert payload["target"]["transport"] == "personal_agent_api"
        assert payload["cases"]["inline"][0]["assistant_ref"] == "erp-query"
        assert payload["cases"]["inline"][0]["original_qid"] == "Q1"
        assert payload["cases"]["inline"][0]["qid"] != "Q1"
        assert enqueued == ["task-oe"]

        monkeypatch.setattr(store, "get_task", lambda task_id: {
            "state": "DONE", "report_path": "/tmp/report.html", "error": ""})
        view = oe.get_run(run["run_id"])
        assert view["state"] == "DONE"
        assert view["report_url"] == "/tasks/task-oe/report"
    finally:
        _clean(set_ids, plan_ids, run_ids)


def test_edit_published_plan_requires_republish_and_bumps_version(monkeypatch):
    set_ids = ["oe-version-set"]
    plan_ids = ["oe-version-plan"]
    _clean(set_ids, plan_ids, [])
    monkeypatch.setattr(oe, "discover_agents", _fake_agents)
    try:
        oe.save_test_set({"set_id": set_ids[0], "agent_ref": "erp-query", "name": "基础查询集"})
        oe.import_test_cases(set_ids[0], [{"qid": "V1", "prompt": "问题"}])
        oe.save_test_plan({"plan_id": plan_ids[0], "name": "版本计划", "type": "smoke",
                           "scope": "all", "strategy": {"type": "smoke"}, "profile": "profile-a"})
        oe.publish_test_plan(plan_ids[0])
        assert store.get_test_plan(plan_ids[0])["status"] == "enabled"

        edited = oe.save_test_plan({"plan_id": plan_ids[0], "name": "版本计划", "type": "smoke",
                                    "scope": "all", "strategy": {"type": "smoke"},
                                    "profile": "profile-b"})
        assert edited["status"] == "draft"
        published = oe.publish_test_plan(plan_ids[0])
        assert published["version"] == 2
        assert published["payload"]["config"]["profile"] == "profile-b"
    finally:
        _clean(set_ids, plan_ids, [])


def test_list_all_plans_includes_profile():
    set_ids = ["oe-profile-set"]
    plan_ids = ["oe-profile-plan"]
    _clean(set_ids, plan_ids, [])
    try:
        oe.save_test_set({"set_id": set_ids[0], "agent_ref": "erp-query", "name": "基础查询集"})
        oe.save_test_plan({"plan_id": plan_ids[0], "name": "Profile 计划", "type": "smoke",
                           "scope": "all", "profile": "profile-x"})
        row = next(p for p in oe.list_all_plans() if p["plan_id"] == plan_ids[0])
        assert row["profile"] == "profile-x"
        assert row["scope"] == "all"
    finally:
        _clean(set_ids, plan_ids, [])


def test_cross_agent_same_qid_is_namespaced(monkeypatch):
    set_ids = ["oe-dup-a", "oe-dup-b"]
    plan_ids = ["oe-dup-plan"]
    _clean(set_ids, plan_ids, [])
    monkeypatch.setattr(oe, "discover_agents", _fake_agents)
    try:
        oe.save_test_set({"set_id": set_ids[0], "agent_ref": "erp-query", "name": "基础查询集"})
        oe.save_test_set({"set_id": set_ids[1], "agent_ref": "sales-agent", "name": "销售汇总集"})
        oe.import_test_cases(set_ids[0], [{"qid": "Q1", "prompt": "ERP 问题"}])
        oe.import_test_cases(set_ids[1], [{"qid": "Q1", "prompt": "销售问题"}])
        oe.save_test_plan({"plan_id": plan_ids[0], "name": "重复题号计划", "type": "smoke",
                           "scope": "all", "strategy": {"type": "smoke"}})
        preview = oe.preview_plan(plan_ids[0])
        run_qids = [x["run_qid"] for x in preview["selected"]]
        assert len(run_qids) == 2
        assert len(set(run_qids)) == 2
        assert all(x.startswith("erp-query::") or x.startswith("sales-agent::") for x in run_qids)
    finally:
        _clean(set_ids, plan_ids, [])
