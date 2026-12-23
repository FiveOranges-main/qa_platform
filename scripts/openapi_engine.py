# -*- coding: utf-8 -*-
"""开放测试平台业务层。

外部平台只传 plan_id；本模块负责：
1. 实时从正式 API 获取 Agent，不在前端配置 Agent
2. 按 assistant_ref 维护功能域标准测试集
3. 配置跨 Agent 测试计划（所有 Agent / 指定 Agent，冒烟 / 回归）
4. 冻结计划/用例/profile/执行参数快照
5. 生成内部任务并执行，用例携带 assistant_ref
6. 返回 run_id 与 HTML 报告链接
"""
from __future__ import annotations

import hashlib
import json
import re
import time

import platform_engine as engine
import platform_store as store
from personal_agent_api import ApiError, discover_agents


def _new_id(prefix, *parts):
    seed = ("%s|%s|%s" % (prefix, "|".join(str(x) for x in parts), time.time_ns())).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha1(seed).hexdigest()[:10])


def _actor_name(actor):
    return engine.actor_name(actor)


# --------------------
# Agent：实时 API 发现
# --------------------

def list_agents(status=None):
    """实时拉取 Agent；失败直接抛错，不缓存、不回退。"""
    try:
        agents = discover_agents()
    except ApiError as e:
        raise RuntimeError("正式 Agent API 不可用: %s" % e)
    if status:
        agents = [a for a in agents if a.get("status") == status]
    return agents


# --------------------
# 标准测试集 / 用例
# --------------------

def save_test_set(body, actor=None):
    body = dict(body or {})
    agent_ref = str(body.get("agent_ref") or body.get("agent_id") or "").strip()
    name = str(body.get("name") or "").strip()
    if not agent_ref or not name:
        raise ValueError("标准测试集需要 agent_ref 和 name")
    set_id = str(body.get("set_id") or "").strip() or _new_id("set", agent_ref, name)
    existing = store.get_test_set(set_id)
    version = int(existing["version"] or 1) if existing else 1
    if body.get("bump_version"):
        version += 1
    payload = dict(existing.get("payload") or {}) if existing else {}
    payload.update(dict(body.get("payload") or {}))
    store.save_test_set(set_id, agent_ref, name, body.get("description") or "",
                        body.get("status") or "enabled", version, payload,
                        _actor_name(actor))
    return store.get_test_set(set_id)


def list_test_sets(agent_id=None, status=None):
    return store.list_test_sets(agent_id=agent_id, status=status)


def import_test_cases(set_id, cases, actor=None):
    test_set = store.get_test_set(set_id)
    if not test_set:
        raise ValueError("标准测试集不存在: %s" % set_id)
    if not isinstance(cases, list) or not cases:
        raise ValueError("用例列表不能为空")
    saved, seen = [], set()
    for case in cases:
        if not isinstance(case, dict):
            continue
        qid = str(case.get("qid") or "").strip()
        prompt = str(case.get("prompt") or "").strip()
        if not qid or not prompt:
            continue
        if qid in seen:
            raise ValueError("同一测试集内 qid 重复: %s" % qid)
        seen.add(qid)
        tags = case.get("tags") or []
        if isinstance(tags, str):
            tags = [x.strip() for x in re.split(r"[,，、]", tags) if x.strip()]
        payload = dict(case)
        payload["assistant_ref"] = test_set["agent_id"]
        store.save_test_case(set_id, test_set["agent_id"], qid, payload, tags,
                             case.get("priority") or "", case.get("enabled", True) is not False)
        saved.append(qid)
    if not saved:
        raise ValueError("没有导入有效用例")
    return {"set_id": set_id, "imported": len(saved), "qids": saved}


def list_test_cases(set_id=None, agent_id=None, enabled_only=True):
    return store.list_test_cases(set_id=set_id, agent_id=agent_id, enabled_only=enabled_only)


# --------------------
# 测试计划
# --------------------

def _plan_config(plan):
    config = dict(plan.get("payload") or {})
    config.setdefault("scope", "all")
    config.setdefault("agent_refs", [])
    config.setdefault("set_ids", [])
    config.setdefault("strategy", {"type": "smoke", "per_set_count": 1,
                                   "prefer_tag": "smoke", "fallback_first": True})
    config.setdefault("profile", "ontoqa-smoke-binary-v2")
    config.setdefault("execution", {"gap_seconds": 15, "fail_limit": 3,
                                    "probe_interval": 60, "auto_judge": True})
    return config


def save_test_plan(body, actor=None):
    body = dict(body or {})
    name = str(body.get("name") or "").strip()
    plan_type = str(body.get("type") or body.get("plan_type") or "smoke").strip()
    if not name:
        raise ValueError("测试计划需要 name")
    if plan_type not in ("smoke", "regression", "custom"):
        raise ValueError("测试计划类型不支持: %s" % plan_type)
    plan_id = str(body.get("plan_id") or "").strip() or _new_id("plan", name)
    existing = store.get_test_plan(plan_id)
    version = int(existing["version"] or 1) if existing else 1
    if body.get("bump_version"):
        version += 1
    config = dict(existing.get("payload") or {}) if existing else {}
    config.update(dict(body.get("payload") or body.get("config") or {}))
    for key in ("scope", "agent_refs", "set_ids", "strategy", "profile", "execution",
                "description", "report"):
        if key in body:
            config[key] = body[key]
    if plan_type in ("smoke", "regression") and not isinstance(config.get("strategy"), dict):
        config["strategy"] = {"type": plan_type, "per_set_count": 1,
                              "prefer_tag": "smoke", "fallback_first": True}
    elif isinstance(config.get("strategy"), dict):
        config["strategy"].setdefault("type", plan_type)
    status = body.get("status") or (existing["status"] if existing else "draft")
    if existing and not body.get("status") and existing.get("status") == "enabled":
        old_text = json.dumps(_plan_config(existing), ensure_ascii=False, sort_keys=True)
        new_text = json.dumps(_plan_config({"payload": config}), ensure_ascii=False, sort_keys=True)
        if old_text != new_text:
            status = "draft"
    store.save_test_plan(plan_id, name, "__all__", plan_type,
                         status, version, config, _actor_name(actor))
    return store.get_test_plan(plan_id)


def publish_test_plan(plan_id, actor=None):
    plan = store.get_test_plan(plan_id)
    if not plan:
        raise ValueError("测试计划不存在: %s" % plan_id)
    version = int(plan.get("version") or 1)
    config = _plan_config(plan)
    existing_version = store.get_plan_version(plan_id, version)
    if existing_version:
        old_config = dict((existing_version.get("payload") or {}).get("config") or {})
        old_text = json.dumps(old_config, ensure_ascii=False, sort_keys=True)
        if old_text != json.dumps(config, ensure_ascii=False, sort_keys=True):
            version += 1
    snapshot = {
        "plan_id": plan_id, "name": plan["name"], "agent_id": plan["agent_id"],
        "type": plan["type"], "version": version, "config": config,
    }
    store.save_plan_version(plan_id, version, snapshot, _actor_name(actor))
    store.save_test_plan(plan_id, plan["name"], plan["agent_id"], plan["type"],
                         "enabled", version, plan.get("payload") or {}, _actor_name(actor))
    return store.get_plan_version(plan_id, version)


def list_all_plans():
    plans = []
    for p in store.list_test_plans():
        config = _plan_config(p)
        plans.append({
            "plan_id": p["plan_id"], "name": p["name"], "type": p["type"],
            "version": int(p.get("version") or 1), "status": p["status"],
            "scope": config.get("scope") or "all",
            "agent_refs": config.get("agent_refs") or [],
            "set_count": len(config.get("set_ids") or []),
            "profile": config.get("profile") or "",
            "enabled": p["status"] == "enabled",
        })
    return plans


def list_public_plans():
    plans = []
    for p in store.list_test_plans(status="enabled"):
        config = _plan_config(p)
        plans.append({
            "plan_id": p["plan_id"], "name": p["name"], "type": p["type"],
            "version": int(p.get("version") or 1),
            "description": config.get("description") or "",
            "scope": config.get("scope") or "all",
            "agent_refs": config.get("agent_refs") or [],
            "set_count": len(config.get("set_ids") or []),
            "enabled": p["status"] == "enabled",
        })
    return plans


def _plan_snapshot(plan_id):
    plan = store.get_test_plan(plan_id)
    if not plan:
        raise ValueError("测试计划不存在: %s" % plan_id)
    version = int(plan.get("version") or 1)
    row = store.get_plan_version(plan_id, version)
    if row:
        snapshot = dict(row.get("payload") or {})
        config = dict(snapshot.get("config") or snapshot)
    else:
        config = _plan_config(plan)
        snapshot = {"plan_id": plan_id, "name": plan["name"], "agent_id": plan["agent_id"],
                    "type": plan["type"], "version": version, "config": config}
    snapshot.setdefault("config", config)
    return plan, snapshot


def _select_cases(config):
    agents = list_agents()
    by_ref = {a["assistant_ref"]: a for a in agents}
    scope = str(config.get("scope") or "all").lower()
    warnings = []
    if scope == "selected":
        requested_refs = [str(x).strip() for x in (config.get("agent_refs") or []) if str(x).strip()]
        agent_refs = [x for x in requested_refs if x in by_ref]
        missing = [x for x in requested_refs if x not in by_ref]
        if missing:
            warnings.append("指定 Agent 不在实时列表中，已跳过: %s" % ", ".join(missing))
    else:
        agent_refs = [a["assistant_ref"] for a in agents]
    set_ids = set(str(x).strip() for x in (config.get("set_ids") or []) if str(x).strip())
    strategy = dict(config.get("strategy") or {})
    strategy_type = strategy.get("type") or "smoke"
    prefer_tag = str(strategy.get("prefer_tag") or "smoke").strip()
    selected = []
    for ref in agent_refs:
        agent = by_ref[ref]
        sets = store.list_test_sets(agent_id=ref, status="enabled")
        if set_ids:
            sets = [s for s in sets if s["set_id"] in set_ids]
        if not sets:
            warnings.append("%s 没有可用标准测试集，已跳过" % ref)
            continue
        for test_set in sets:
            cases = store.list_test_cases(set_id=test_set["set_id"], enabled_only=True)
            if strategy_type == "regression":
                picked = cases
            else:
                count = max(1, int(strategy.get("per_set_count") or 1))
                tagged = [c for c in cases if prefer_tag and prefer_tag in (c.get("tags") or [])]
                pool = tagged or cases
                picked = pool[:count]
            for c in picked:
                case = dict(c.get("payload") or {})
                original_qid = str(c["qid"] or "").strip()
                case.setdefault("prompt", c["prompt"] or "")
                case["original_qid"] = original_qid
                case["orig"] = original_qid
                case["qid"] = "%s::%s::%s" % (ref, test_set["set_id"], original_qid)
                case["assistant_ref"] = ref
                display = agent.get("display_name") or ref
                case["category"] = display if display == ref else "%s (%s)" % (display, ref)
                case["source"] = test_set["name"]
                case["set_id"] = test_set["set_id"]
                selected.append(case)
    return selected, warnings


def preview_plan(plan_id):
    plan, snapshot = _plan_snapshot(plan_id)
    selected, warnings = _select_cases(snapshot["config"])
    return {
        "plan_id": plan_id, "name": plan["name"],
        "version": int(plan.get("version") or 1),
        "strategy": snapshot["config"].get("strategy") or {},
        "selected": [{"assistant_ref": c.get("assistant_ref"), "set_id": c.get("set_id"),
                      "qid": c.get("original_qid") or c["qid"],
                      "run_qid": c["qid"], "prompt": c["prompt"]} for c in selected],
        "warnings": warnings,
    }


# --------------------
# 运行与报告
# --------------------

def run_plan(plan_id, body=None, actor=None):
    body = dict(body or {})
    plan = store.get_test_plan(plan_id)
    if not plan:
        raise ValueError("测试计划不存在: %s" % plan_id)
    if plan["status"] != "enabled":
        raise ValueError("测试计划未启用: %s" % plan_id)
    request_id = str(body.get("request_id") or "").strip()
    existing = store.find_test_run_by_request_id(request_id)
    if existing:
        return _run_view(existing)

    plan_version = int(plan.get("version") or 1)
    snapshot = _plan_snapshot(plan_id)[1]
    config = snapshot["config"]
    selected, warnings = _select_cases(config)
    if not selected:
        raise ValueError("测试计划引用的标准测试集为空，无法执行")

    run_id = _new_id("run", plan_id)
    task_payload = {
        "mode": "run_only",
        "title": "%s v%s · %s" % (plan["name"], plan_version, run_id[-6:]),
        "target": {"transport": "personal_agent_api"},
        "cases": {"format": "json", "inline": selected},
        "profile": config.get("profile") or "ontoqa-smoke-binary-v2",
        "execution": dict(config.get("execution") or {}),
        "report": dict(config.get("report") or {"include_diff": True, "include_sse_events": True}),
    }
    created = engine.create_task(task_payload, actor=actor)
    store.save_test_run(run_id, plan_id, plan_version, created["state"],
                        task_id=created["task_id"], request_id=request_id or run_id,
                        payload={"plan_snapshot": snapshot, "case_count": len(selected),
                                 "agent_refs": sorted({c["assistant_ref"] for c in selected}),
                                 "warnings": warnings},
                        owner=_actor_name(actor))
    engine._enqueue(created["task_id"])
    return store.get_test_run(run_id)


def get_run(run_id, actor=None):
    run = store.get_test_run(run_id)
    if not run:
        raise ValueError("运行记录不存在: %s" % run_id)
    if actor is not None and not engine.can_access_task(
            {"owner": run.get("owner") or "local"}, actor, write=False):
        raise KeyError(run_id)
    task_id = run.get("task_id")
    if task_id:
        task_row = store.get_task(task_id)
        if task_row:
            updates = {"state": task_row["state"]}
            if task_row.get("report_path"):
                updates["report_path"] = task_row["report_path"]
            if task_row["state"] == "FAILED":
                updates["error"] = task_row.get("error") or ""
            run = store.update_test_run(run_id, **updates)
    return _run_view(run)


def _run_view(run):
    task_id = run.get("task_id") or ""
    return {
        "run_id": run["run_id"], "plan_id": run["plan_id"],
        "plan_version": int(run.get("plan_version") or 1),
        "task_id": task_id, "state": run["state"],
        "case_count": int((run.get("payload") or {}).get("case_count") or 0),
        "agent_refs": (run.get("payload") or {}).get("agent_refs") or [],
        "warnings": (run.get("payload") or {}).get("warnings") or [],
        "report_url": "/tasks/%s/report" % task_id if task_id else "",
        "error": run.get("error") or "",
        "created_at": run["created_at"], "updated_at": run["updated_at"],
    }
