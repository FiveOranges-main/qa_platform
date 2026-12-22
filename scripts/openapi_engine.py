# -*- coding: utf-8 -*-
"""开放测试平台业务层：Agent、标准测试集、测试计划、运行与报告。

外部平台只传 plan_id；本模块负责：
1. 平台侧维护 Agent 与功能域标准测试集
2. 平台侧配置测试计划并发布版本
3. 按计划策略从标准测试集选用例
4. 冻结计划/用例/profile/执行参数快照
5. 生成内部任务并执行
6. 返回 run_id 与 HTML 报告链接
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import platform_engine as engine
import platform_store as store
from curl_credentials import extract_credentials


def _slug(value, fallback="item"):
    text = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "-", str(value or "").strip()).strip("-")
    return (text or fallback)[:48]


def _new_id(prefix, *parts):
    seed = ("%s|%s|%s" % (prefix, "|".join(str(x) for x in parts), time.time_ns())).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha1(seed).hexdigest()[:10])


def _actor_name(actor):
    return engine.actor_name(actor)


# --------------------
# Agent
# --------------------

def save_agent(body, actor=None):
    body = dict(body or {})
    name = str(body.get("name") or "").strip()
    if not name:
        raise ValueError("Agent 名称不能为空")
    agent_id = str(body.get("agent_id") or "").strip() or _new_id("agent", name)
    assistant_ref = str(body.get("assistant_ref") or "").strip()
    existing = store.get_agent(agent_id)
    payload = dict(existing.get("payload") or {}) if existing else {}
    payload.update(dict(body.get("payload") or {}))
    suggested = body.get("suggested_sets")
    if suggested is None:
        suggested = payload.get("suggested_sets") or []
    if isinstance(suggested, str):
        suggested = [x.strip() for x in re.split(r"[\r\n,，、]+", suggested) if x.strip()]
    payload["suggested_sets"] = list(dict.fromkeys(str(x).strip() for x in suggested if str(x).strip()))[:30]
    for key in ("target", "profile", "execution", "report", "description", "transport", "api"):
        if key in body:
            payload[key] = body[key]
    transport = str(body.get("transport") or payload.get("transport") or "browser_curl").lower()
    if transport not in ("browser_curl", "personal_agent_api"):
        raise ValueError("不支持的调用方式: %s" % transport)
    payload["transport"] = transport
    api_cfg = dict(payload.get("api") or {})
    if transport == "personal_agent_api":
        api_cfg.update({
            "base_url": str(body.get("api_base_url") or api_cfg.get("base_url") or "").strip(),
            "client_id_env": str(body.get("api_client_id_env") or api_cfg.get("client_id_env") or "PA_CLIENT_ID").strip(),
            "client_secret_env": str(body.get("api_client_secret_env") or api_cfg.get("client_secret_env") or "PA_CLIENT_SECRET").strip(),
            "subject_token_env": str(body.get("api_subject_token_env") or api_cfg.get("subject_token_env") or "PA_SUBJECT_TOKEN").strip(),
            "principal_ref": str(body.get("api_principal_ref") or api_cfg.get("principal_ref") or "").strip(),
            "identity_issuer": str(body.get("api_identity_issuer") or api_cfg.get("identity_issuer") or "").strip(),
            "identity_subject": str(body.get("api_identity_subject") or api_cfg.get("identity_subject") or "").strip(),
            "assistant_ref": assistant_ref or str(api_cfg.get("assistant_ref") or "").strip(),
        })
        missing = [k for k in ("base_url", "principal_ref", "assistant_ref") if not api_cfg.get(k)]
        if missing:
            raise ValueError("正式 API 配置缺少: %s" % ", ".join(missing))
        payload["api"] = api_cfg
        if not assistant_ref:
            assistant_ref = api_cfg["assistant_ref"]
    curl_text = str(body.get("curl_text") or payload.get("curl_text") or "").strip()
    if curl_text:
        parsed = extract_credentials(curl_text)
        if not assistant_ref:
            assistant_ref = parsed.get("assistant_ref", "")
        cfg, summary = engine._prepare_curl_config(
            {"curl_text": curl_text},
            agent_id,
            engine.run_dir(agent_id),
            body.get("cookie_env") or "QA_COOKIE",
            "curl.txt",
            _actor_name(actor),
        )
        payload["target"] = cfg
        payload["credential_summary"] = summary
    store.save_agent(agent_id, name, assistant_ref, body.get("status") or "enabled",
                     payload, _actor_name(actor))
    return store.get_agent(agent_id)


def list_agents(status=None):
    return store.list_agents(status=status)


# --------------------
# 标准测试集 / 用例
# --------------------

def save_test_set(body, actor=None):
    body = dict(body or {})
    agent_id = str(body.get("agent_id") or "").strip()
    name = str(body.get("name") or "").strip()
    if not agent_id or not name:
        raise ValueError("标准测试集需要 agent_id 和 name")
    if not store.get_agent(agent_id):
        raise ValueError("Agent 不存在: %s" % agent_id)
    set_id = str(body.get("set_id") or "").strip() or _new_id("set", agent_id, name)
    existing = store.get_test_set(set_id)
    version = int(existing["version"] or 1) if existing else 1
    if body.get("bump_version"):
        version += 1
    payload = dict(existing.get("payload") or {}) if existing else {}
    payload.update(dict(body.get("payload") or {}))
    store.save_test_set(set_id, agent_id, name, body.get("description") or "",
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
    saved = []
    seen = set()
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
            tags = [x.strip() for x in tags.split(",") if x.strip()]
        store.save_test_case(set_id, test_set["agent_id"], qid, case, tags,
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
    config.setdefault("set_ids", [])
    config.setdefault("strategy", {"type": "smoke", "per_set_count": 1,
                                   "prefer_tag": "smoke", "fallback_first": True})
    config.setdefault("profile", "ontoqa-smoke-binary-v2")
    config.setdefault("execution", {"gap_seconds": 15, "fail_limit": 3,
                                    "probe_interval": 60, "auto_judge": True})
    return config


def save_test_plan(body, actor=None):
    body = dict(body or {})
    agent_id = str(body.get("agent_id") or "").strip()
    name = str(body.get("name") or "").strip()
    plan_type = str(body.get("type") or body.get("plan_type") or "smoke").strip()
    if not agent_id or not name:
        raise ValueError("测试计划需要 agent_id 和 name")
    if not store.get_agent(agent_id):
        raise ValueError("Agent 不存在: %s" % agent_id)
    if plan_type not in ("smoke", "regression", "custom"):
        raise ValueError("测试计划类型不支持: %s" % plan_type)
    plan_id = str(body.get("plan_id") or "").strip() or _new_id("plan", agent_id, name)
    existing = store.get_test_plan(plan_id)
    version = int(existing["version"] or 1) if existing else 1
    if body.get("bump_version"):
        version += 1
    config = dict(existing.get("payload") or {}) if existing else {}
    config.update(dict(body.get("payload") or body.get("config") or {}))
    if "set_ids" in body:
        config["set_ids"] = body["set_ids"]
    if "strategy" in body:
        config["strategy"] = body["strategy"]
    if "profile" in body:
        config["profile"] = body["profile"]
    if "execution" in body:
        config["execution"] = body["execution"]
    # 已发布计划被修改后必须重新发布，不能直接影响外部调用。
    status = body.get("status") or (existing["status"] if existing else "draft")
    if existing and not body.get("status") and existing.get("status") == "enabled":
        old_config = json.dumps(_plan_config(existing), ensure_ascii=False, sort_keys=True)
        new_config = json.dumps(_plan_config({"payload": config}), ensure_ascii=False, sort_keys=True)
        if old_config != new_config:
            status = "draft"
    store.save_test_plan(plan_id, name, agent_id, plan_type,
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
        new_text = json.dumps(config, ensure_ascii=False, sort_keys=True)
        if old_text != new_text:
            version += 1
    snapshot = {
        "plan_id": plan_id,
        "name": plan["name"],
        "agent_id": plan["agent_id"],
        "type": plan["type"],
        "version": version,
        "config": config,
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
            "plan_id": p["plan_id"],
            "name": p["name"],
            "agent_id": p["agent_id"],
            "type": p["type"],
            "version": int(p.get("version") or 1),
            "status": p["status"],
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
            "plan_id": p["plan_id"],
            "name": p["name"],
            "agent_id": p["agent_id"],
            "type": p["type"],
            "version": int(p.get("version") or 1),
            "description": (config.get("description") or ""),
            "set_count": len(config.get("set_ids") or []),
            "enabled": p["status"] == "enabled",
        })
    return plans


def preview_plan(plan_id):
    plan, snapshot = _plan_snapshot(plan_id)
    selected = _select_cases(plan["agent_id"], snapshot["config"])
    return {
        "plan_id": plan_id,
        "name": plan["name"],
        "version": int(plan.get("version") or 1),
        "strategy": snapshot["config"].get("strategy") or {},
        "selected": [{"set_id": c["set_id"], "qid": c["qid"], "prompt": c["prompt"]}
                     for c in selected],
    }


def _plan_snapshot(plan_id):
    plan = store.get_test_plan(plan_id)
    if not plan:
        raise ValueError("测试计划不存在: %s" % plan_id)
    version = int(plan.get("version") or 1)
    version_row = store.get_plan_version(plan_id, version)
    if version_row:
        snapshot = dict(version_row.get("payload") or {})
        config = dict(snapshot.get("config") or snapshot)
    else:
        config = _plan_config(plan)
        snapshot = {"plan_id": plan_id, "name": plan["name"], "agent_id": plan["agent_id"],
                    "type": plan["type"], "version": version, "config": config}
    snapshot.setdefault("config", config)
    return plan, snapshot


def _select_cases(agent_id, config):
    set_ids = config.get("set_ids") or []
    strategy = dict(config.get("strategy") or {})
    strategy_type = strategy.get("type") or config.get("type") or "smoke"
    prefer_tag = str(strategy.get("prefer_tag") or "smoke").strip()
    selected = []
    for set_id in set_ids:
        test_set = store.get_test_set(set_id)
        if not test_set or test_set["agent_id"] != agent_id:
            raise ValueError("测试集不属于该 Agent: %s" % set_id)
        cases = store.list_test_cases(set_id=set_id, enabled_only=True)
        if strategy_type == "regression":
            picked = cases
        else:
            count = max(1, int(strategy.get("per_set_count") or 1))
            tagged = [c for c in cases if prefer_tag and prefer_tag in (c.get("tags") or [])]
            pool = tagged or cases
            picked = pool[:count]
        selected.extend(picked)
    return selected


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
    selected = _select_cases(plan["agent_id"], config)
    if not selected:
        raise ValueError("测试计划引用的标准测试集为空，无法执行")
    agent = store.get_agent(plan["agent_id"])
    if not agent:
        raise ValueError("测试计划绑定的 Agent 不存在")
    agent_payload = agent.get("payload") or {}
    target_cfg = dict(agent_payload.get("target") or {})
    transport = str(agent_payload.get("transport") or target_cfg.get("transport") or "browser_curl").lower()
    target_cfg["transport"] = transport
    if not target_cfg.get("assistant_ref"):
        target_cfg["assistant_ref"] = (agent.get("assistant_ref")
                                      or (agent_payload.get("api") or {}).get("assistant_ref")
                                      or "")
    if transport == "personal_agent_api":
        api_cfg = dict(agent_payload.get("api") or {})
        if not api_cfg.get("assistant_ref"):
            api_cfg["assistant_ref"] = target_cfg.get("assistant_ref") or agent.get("assistant_ref") or ""
        missing = [k for k in ("base_url", "principal_ref", "assistant_ref") if not api_cfg.get(k)]
        if missing:
            raise ValueError("Agent 正式 API 配置缺少: %s" % ", ".join(missing))
        target_cfg["api"] = api_cfg
    elif not target_cfg.get("curl_file"):
        raise ValueError("Agent 未配置被测 cURL")
    cases = []
    for c in selected:
        case = dict(c.get("payload") or {})
        case.setdefault("qid", c["qid"])
        case.setdefault("prompt", c["prompt"] or "")
        case.setdefault("category", c["set_id"])
        case["source"] = c["set_id"]
        cases.append(case)
    execution = dict(config.get("execution") or {})
    run_id = _new_id("run", plan_id)
    task_payload = {
        "mode": "run_only",
        "title": "%s v%s · %s" % (plan["name"], plan_version, run_id[-6:]),
        "target": target_cfg,
        "cases": {"format": "json", "inline": cases},
        "profile": config.get("profile") or "ontoqa-smoke-binary-v2",
        "execution": execution,
        "report": dict(config.get("report") or {"include_diff": True, "include_sse_events": True}),
    }
    created = engine.create_task(task_payload, actor=actor)
    task_id = created["task_id"]
    store.save_test_run(run_id, plan_id, plan_version, created["state"],
                        task_id=task_id, request_id=request_id or run_id,
                        payload={"plan_snapshot": snapshot,
                                 "case_count": len(cases),
                                 "set_ids": config.get("set_ids") or []},
                        owner=_actor_name(actor))
    engine._enqueue(task_id)
    return store.get_test_run(run_id)


def get_run(run_id):
    run = store.get_test_run(run_id)
    if not run:
        raise ValueError("运行记录不存在: %s" % run_id)
    task_id = run.get("task_id")
    if task_id:
        task_row = store.get_task(task_id)
        if task_row:
            state = task_row["state"]
            report_path = task_row.get("report_path") or ""
            updates = {"state": state}
            if report_path:
                updates["report_path"] = report_path
            if state == "FAILED":
                updates["error"] = task_row.get("error") or ""
            run = store.update_test_run(run_id, **updates)
    return _run_view(run)


def _run_view(run):
    task_id = run.get("task_id") or ""
    report_url = "/tasks/%s/report" % task_id if task_id else ""
    return {
        "run_id": run["run_id"],
        "plan_id": run["plan_id"],
        "plan_version": int(run.get("plan_version") or 1),
        "task_id": run.get("task_id") or "",
        "state": run["state"],
        "case_count": int((run.get("payload") or {}).get("case_count") or 0),
        "report_url": report_url,
        "error": run.get("error") or "",
        "created_at": run["created_at"],
        "updated_at": run["updated_at"],
    }
