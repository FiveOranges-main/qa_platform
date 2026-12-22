# -*- coding: utf-8 -*-
"""任务状态机、幂等创建、批量操作与重跑变化最小回归测试。"""
from __future__ import annotations

import json

import pytest

import platform_engine as engine
import platform_store as store
from platform_config import run_dir
from profile_utils import profile_sha256

PROFILE_NAME = "selftest-binary"
CURL = r'''curl 'https://chat.example.com/api/v1/workspace/sessions/s1/messages' \
  -H 'content-type: application/json' \
  -b 'session=FAKE_COOKIE' \
  --data-raw '{"prompt":"问题","assistantRef":"cs-faq"}' \
  --compressed'''


def _ensure_profile():
    if not (engine.profiles_dir() / (PROFILE_NAME + ".json")).exists():
        engine.create_profile({
            "name": PROFILE_NAME,
            "version": "v1",
            "verdict_mode": "binary",
            "principle": "按预期要点判定通过或不通过",
            "verdicts": [
                {"key": "pass", "label": "通过"},
                {"key": "fail", "label": "不通过"},
                {"key": "not_collected", "label": "未采集"},
            ],
            "report": {"group_by": "category", "show": ["qid", "prompt", "verdict"]},
        })


def _create_payload(title: str, request_id: str) -> dict:
    return {
        "title": title,
        "request_id": request_id,
        "profile": PROFILE_NAME,
        "mode": "run_only",
        "target": {"curl_text": CURL, "cookie_env": "QA_COOKIE"},
        "cases": {"format": "json", "inline": [
            {"qid": "Q1", "prompt": "问题一", "expected": "要点一"},
        ]},
    }


def test_create_task_request_id_is_idempotent_and_title_unique():
    _ensure_profile()
    a = engine.create_task(_create_payload("幂等任务", "req-idempotent"))
    b = engine.create_task(_create_payload("另一个标题", "req-idempotent"))
    c = engine.create_task(_create_payload("幂等任务", "req-another"))

    assert b["existing"] is True
    assert b["task_id"] == a["task_id"]
    assert " · " in store.get_task(c["task_id"])["payload"]["title"]
    assert store.get_task(a["task_id"])["request_id"] == "req-idempotent"
    for task_id in (a["task_id"], c["task_id"]):
        store.update_task_fields(task_id, {"deleted_at": store.now()})
        engine.batch_tasks([task_id], "purge")


def test_create_task_rejects_mixed_case_roles():
    _ensure_profile()
    payload = _create_payload("多角色任务", "req-mixed-role")
    payload["cases"]["inline"][0]["assistant_ref"] = "cs-faq"
    payload["cases"]["inline"].append(
        {"qid": "Q2", "prompt": "问题二", "expected": "要点二", "assistant_ref": "erp-query"})
    with pytest.raises(ValueError, match="只能包含一个角色助手"):
        engine.create_task(payload)


def test_create_task_rejects_case_role_conflict_with_curl():
    _ensure_profile()
    payload = _create_payload("角色冲突任务", "req-role-conflict")
    payload["cases"]["inline"][0]["assistant_ref"] = "erp-query"
    with pytest.raises(ValueError, match="不一致"):
        engine.create_task(payload)


def test_batch_delete_restore_and_purge():
    task_id = "batch-selftest"
    store.purge_task(task_id)
    store.save_task(task_id, "DONE", title="批量测试", payload={"profile": PROFILE_NAME})

    assert engine.batch_tasks([task_id], "delete")["succeeded"] == 1
    assert store.get_task(task_id)["deleted_at"]
    assert engine.batch_tasks([task_id], "restore")["succeeded"] == 1
    assert not store.get_task(task_id)["deleted_at"]
    assert engine.batch_tasks([task_id], "delete")["succeeded"] == 1
    assert engine.batch_tasks([task_id], "purge")["succeeded"] == 1
    assert store.get_task(task_id) is None


def test_rerun_snapshots_previous_results_and_resets_state():
    task_id = "rerun-selftest"
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE_NAME, "profile_sha256": profile_sha256(PROFILE_NAME), "verdict_mode": "binary"})
    engine._write(rd / "results.json", {"Q1": {"verdict": "不通过"}, "Q2": {"verdict": "通过"}})
    engine._write(rd / "progress.json", {})
    (rd / "report.html").write_text("old report", encoding="utf-8")
    store.save_task(task_id, "DONE", profile=PROFILE_NAME, title="重跑测试",
                    payload={"profile": PROFILE_NAME, "mode": "run_only"})

    result = engine.rerun_task(task_id)
    assert result["state"] == "CREATED"
    assert (rd / "previous_run.json").exists()
    assert not (rd / "results.json").exists()
    assert not (rd / "report.html").exists()
    assert store.get_task(task_id)["payload"]["rerun_skip_expand"] is True

    engine._write(rd / "results.json", {"Q1": {"verdict": "通过"}, "Q2": {"verdict": "不通过"}})
    compare = engine._build_rerun_compare(
        rd, {"profile": PROFILE_NAME, "verdict_mode": "binary"},
        [{"qid": "Q1"}, {"qid": "Q2"}],
        {"Q1": {"verdict": "通过"}, "Q2": {"verdict": "不通过"}})
    assert compare["has_previous"] is True
    assert compare["summary"]["improved"] == 1
    assert compare["summary"]["regressed"] == 1
    store.update_task_fields(task_id, {"deleted_at": store.now()})
    engine.batch_tasks([task_id], "purge")


def test_delete_profile_blocked_when_used():
    _ensure_profile()
    task_id = "profile-use-selftest"
    store.purge_task(task_id)
    store.save_task(task_id, "DONE", profile=PROFILE_NAME,
                    title="使用标准", payload={"profile": PROFILE_NAME})
    with pytest.raises(ValueError, match="仍被"):
        engine.delete_profile(PROFILE_NAME)
    store.purge_task(task_id)
    result = engine.delete_profile(PROFILE_NAME)
    assert result["deleted"] is True


def test_confirm_filter_does_not_skip_expansion(tmp_path, monkeypatch):
    import platform_engine as engine

    task_id = "confirm-filter-selftest"
    payload = {
        "title": "确认过滤字段",
        "profile": "ontoqa-smoke-binary-v2",
        "mode": "expand_and_run",
        "expansion": {"target_count": 5, "filter_field_confirmed": False, "require_review": True},
    }
    store.purge_task(task_id)
    store.save_task(task_id, "WAIT_CONFIRM", payload=payload, mode="expand_and_run",
                    profile="ontoqa-smoke-binary-v2", target="cs-faq")
    enqueued = []
    monkeypatch.setattr(engine, "_enqueue", lambda tid: enqueued.append(tid))

    result = engine.confirm_task(task_id, {"filter_field_confirmed": True})
    row = store.get_task(task_id)
    assert result["state"] == "VALIDATING"
    assert row["payload"]["expansion"]["filter_field_confirmed"] is True
    assert row["payload"]["rerun_skip_expand"] is False
    assert task_id in enqueued
    store.purge_task(task_id)


def test_rerun_unexpanded_task_keeps_expansion(tmp_path, monkeypatch):
    import platform_engine as engine

    task_id = "rerun-expand-selftest"
    payload = {
        "title": "未拓展任务重跑",
        "profile": "ontoqa-smoke-binary-v2",
        "mode": "expand_and_run",
        "expansion": {"target_count": 5, "filter_field_confirmed": False, "require_review": True},
    }
    store.purge_task(task_id)
    store.save_task(task_id, "PAUSED", payload=payload, mode="expand_and_run",
                    profile="ontoqa-smoke-binary-v2", target="cs-faq")
    enqueued = []
    monkeypatch.setattr(engine, "_enqueue", lambda tid: enqueued.append(tid))

    result = engine.rerun_task(task_id)
    row = store.get_task(task_id)
    assert result["state"] == "CREATED"
    assert row["payload"]["rerun_skip_expand"] is False
    assert row["payload"]["expansion"]["filter_field_confirmed"] is False
    assert task_id in enqueued
    store.purge_task(task_id)


def test_resume_from_expanding_returns_to_validation(tmp_path, monkeypatch):
    import platform_engine as engine

    task_id = "resume-expand-selftest"
    payload = {
        "title": "拓展中恢复",
        "profile": "ontoqa-smoke-binary-v2",
        "mode": "expand_and_run",
        "expansion": {"target_count": 5, "filter_field_confirmed": True, "require_review": True},
    }
    store.purge_task(task_id)
    store.save_task(task_id, "PAUSED", payload=payload, mode="expand_and_run",
                    profile="ontoqa-smoke-binary-v2", target="cs-faq", stage="EXPANDING")
    enqueued = []
    monkeypatch.setattr(engine, "_enqueue", lambda tid: enqueued.append(tid))

    result = engine.resume_task(task_id)
    assert result["state"] == "VALIDATING"
    assert task_id in enqueued
    store.purge_task(task_id)


def test_expand_uses_source_base_url(monkeypatch, tmp_path):
    import platform_engine as engine

    curl = tmp_path / "source_curl.txt"
    curl.write_text("curl --url 'http://jindie.smshj.com:8081/k3cloud/api' -H 'Cookie: a=b'", encoding="utf-8")
    adapter = tmp_path / "adapter.json"
    adapter.write_text(json.dumps({
        "base_url": "https://placeholder.example.com", "api_path": "/api",
        "objects": {"SAL_SaleOrder": {"form_id": "SAL_SaleOrder", "fields": ["FBillNo"],
                                      "filter_field": "FBillNo"}}
    }, ensure_ascii=False), encoding="utf-8")
    rd = tmp_path
    (rd / "cases.json").write_text(json.dumps([{"qid": "Q1", "prompt": "题"}], ensure_ascii=False), encoding="utf-8")
    (rd / "data.json").write_text(json.dumps({"rows": []}, ensure_ascii=False), encoding="utf-8")
    (rd / "manifest.json").write_text(json.dumps({"verdict": "通过", "warnings": []}, ensure_ascii=False), encoding="utf-8")

    calls = []

    class FakeProc:
        returncode = 0

    def fake_script(name, args, env=None, task_id=None, label=""):
        calls.append((label, list(args)))
        return FakeProc()

    payload = {
        "source": {"curl_file": str(curl), "adapter": str(adapter), "object": "SAL_SaleOrder",
                   "cookie_env": "K3_COOKIE"},
        "expansion": {"filter_field_confirmed": True, "require_review": False, "templates": []},
    }
    monkeypatch.setattr(engine, "_ensure_active", lambda task_id: None)
    monkeypatch.setattr(engine, "_state", lambda task_id, state, **kwargs: None)
    monkeypatch.setattr(engine, "_script", fake_script)
    templates = tmp_path / "templates.json"
    templates.write_text(json.dumps({"templates": [{"id": "t", "fields": ["FBillNo"]}]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(engine, "adapter_config", lambda ref: str(templates) if ref == "templates.example.json" else str(adapter))
    monkeypatch.setattr(engine.credential_store, "env_for", lambda env, cid: {})

    engine._expand("t1", rd, payload, {"verdict_mode": "binary", "name": "p"})
    fetch_args = next(args for label, args in calls if label == "fetch")
    assert "--base-url" in fetch_args
    assert fetch_args[fetch_args.index("--base-url") + 1] == "http://jindie.smshj.com:8081"


def test_update_task_source_curl(monkeypatch):
    import platform_engine as engine

    task_id = "source-curl-selftest"
    store.purge_task(task_id)
    payload = {"title": "t", "profile": "ontoqa-smoke-binary-v2", "mode": "expand_and_run",
               "source": {"cookie_env": "K3_COOKIE"}}
    store.save_task(task_id, "FAILED", payload=payload, mode="expand_and_run",
                    profile="ontoqa-smoke-binary-v2", target="cs-faq")
    engine.run_dir(task_id).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(engine, "_prepare_curl_config",
                        lambda cfg, tid, rd, env, filename, owner: (
                            {"curl_file": str(rd / filename), "cookie_env": env},
                            {"cookie_count": 2}))

    result = engine.update_task_curl(
        task_id, "curl --url 'http://x' -H 'Cookie: a=b'", kind="source")
    row = store.get_task(task_id)
    assert result["cookie_env"] == "K3_COOKIE"
    assert row["payload"]["source"]["curl_file"].endswith("source_curl.txt")
    store.purge_task(task_id)


def test_collect_passes_personal_api_transport(monkeypatch):
    import platform_engine as engine

    task_id = "collect-api-selftest"
    store.purge_task(task_id)
    rd = engine.run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "cases.json", [{"qid": "Q1", "prompt": "问题"}])
    store.save_task(task_id, "COLLECTING", payload={"target": {
        "transport": "personal_agent_api", "assistant_ref": "erp-query",
        "api": {"base_url": "https://onto.example"}
    }, "execution": {}})
    monkeypatch.setattr(engine, "_ensure_active", lambda tid: None)
    monkeypatch.setattr(engine.store, "acquire_lock", lambda *a: (True, "ok"))
    monkeypatch.setattr(engine.store, "release_lock", lambda tid: None)

    calls = []

    class FakeProc:
        returncode = 0

    def fake_script(name, args, env=None, task_id=None, label=""):
        calls.append((name, args, env))
        return FakeProc()

    monkeypatch.setattr(engine, "_script", fake_script)
    monkeypatch.setattr(engine, "_read", lambda p, default=None: default if not p.exists() else __import__('json').loads(p.read_text(encoding='utf-8')))
    (rd / "progress.json").write_text(json.dumps({}), encoding="utf-8")

    def fake_script_with_progress(name, args, env=None, task_id=None, label=""):
        calls.append((name, args, env))
        (rd / "progress.json").write_text(
            json.dumps({"Q1": {"answer": "答案"}}), encoding="utf-8")
        return FakeProc()

    monkeypatch.setattr(engine, "_script", fake_script_with_progress)
    assert engine._collect(task_id, rd, store.get_task(task_id)["payload"]) is True
    name, args, env = calls[0]
    assert "run_collect.py" in name
    assert "--transport" in args and args[args.index("--transport") + 1] == "personal_agent_api"
    assert "--api-config-json" not in args
    assert "QA_COOKIE" not in env or env.get("QA_COOKIE") is None
    store.purge_task(task_id)


def test_create_task_rejects_duplicate_qids():
    import platform_engine as engine

    _ensure_profile()
    task_id = "duplicate-qid-selftest"
    store.purge_task(task_id)
    payload = {
        "mode": "run_only", "title": "重复题号", "profile": PROFILE_NAME,
        "target": {"transport": "personal_agent_api", "assistant_ref": "erp-query"},
        "cases": {"format": "json", "inline": [
            {"qid": "Q1", "prompt": "一", "assistant_ref": "erp-query"},
            {"qid": "Q1", "prompt": "二", "assistant_ref": "erp-query"},
        ]},
    }
    try:
        engine.create_task(payload)
    except ValueError as e:
        assert "qid 重复" in str(e)
    else:
        raise AssertionError("重复 qid 应拒绝")
    finally:
        store.purge_task(task_id)
