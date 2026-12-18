# -*- coding: utf-8 -*-
"""模型调用重试与判读分批最小回归测试。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import model_judge
import platform_config as cfgmod

ROOT = Path(__file__).resolve().parents[1]


def test_anchor_asserts_cover_score_and_binary_modes():
    for filename in ("anchors.json", "anchors.full.json"):
        data = json.loads((ROOT / "config" / filename).read_text(encoding="utf-8"))
        for case in data.get("cases", []):
            spec = case.get("assert") or {}
            assert spec.get("verdict") in ("通过", "不通过"), case.get("qid")
            if spec.get("verdict") == "通过":
                assert spec.get("total_min") == 85, case.get("qid")
                assert spec.get("total_max") == 100, case.get("qid")
            else:
                assert spec.get("total_min") == 0, case.get("qid")
                assert spec.get("total_max") == 84, case.get("qid")


def test_anchor_set_is_current_20_cases():
    expected_qids = {
        "SM-BR-01", "SM-BR-03", "SM-BR-04", "SM-BR-05",
        "SM-SR-01", "SM-SR-03", "SM-SR-04", "SM-SR-05",
        "SM-API-01", "SM-API-03",
        "SM-BOM-01", "SM-BOM-03",
        "SM-ORD-01", "SM-ORD-02", "SM-ORD-03",
        "SM-PUR-01", "SM-PUR-02", "SM-PUR-03", "SM-PUR-04", "SM-PUR-05",
    }
    removed_qids = {
        "SM-BR-02", "SM-SR-02", "SM-API-02", "SM-API-04", "SM-API-05",
        "SM-BOM-02", "SM-BOM-04", "SM-BOM-05", "SM-ORD-04", "SM-ORD-05",
    }
    for filename in ("anchors.json", "anchors.full.json"):
        data = json.loads((ROOT / "config" / filename).read_text(encoding="utf-8"))
        qids = {c.get("qid") for c in data.get("cases", [])}
        assert qids == expected_qids, (filename, sorted(qids ^ expected_qids))
        assert not (qids & removed_qids), (filename, sorted(qids & removed_qids))


def test_anchor_expected_and_answer_are_not_stale():
    for filename in ("anchors.json", "anchors.full.json"):
        data = json.loads((ROOT / "config" / filename).read_text(encoding="utf-8"))
        cases = {c.get("qid"): c for c in data.get("cases", [])}
        sr04 = cases.get("SM-SR-04", {})
        assert "GUID" in sr04.get("negative_criteria", "")
        assert "2994/3000" in sr04.get("expected", "")
        assert "6 行" in sr04.get("expected", "")
        api01 = cases.get("SM-API-01", {})
        assert "32 条" in api01.get("expected", "")
        assert "47 行" not in api01.get("answer", "")
        bom01 = cases.get("SM-BOM-01", {})
        assert "FIsDefault=0" in bom01.get("expected", "")
        assert "15 个上位物料" in cases["SM-BR-01"].get("expected", "")
        assert "均为 0 行" in cases["SM-BR-04"].get("expected", "")


def test_anchor_text_has_no_ambiguous_narrative():
    ambiguous = (
        "当前", "旧口径", "已修正", "不作为硬条件", "应视为", "不能", "不应",
        "应答", "说明", "过时", "不再", "仍可", "可给汇总",
    )
    for filename in ("anchors.json", "anchors.full.json"):
        data = json.loads((ROOT / "config" / filename).read_text(encoding="utf-8"))
        for case in data.get("cases", []):
            for key in ("expected", "negative_criteria", "reference_reason", "answer"):
                text = str(case.get(key, ""))
                for word in ambiguous:
                    assert word not in text, (filename, case.get("qid"), key, word)


def test_anchor_negative_criteria_do_not_hold_positive_keys():
    stale_positive = (
        "两个基本BOM", "明确查无", "退货通知单最多", "已退 1；可退 0",
        "40 行；42 件", "V25.50 更新", "主料02.03.0017",
        "MO000007；状态4", "制冷系统1+发泡箱体1", "MO99999999；查无此单",
        "河北益广/VEN00001", "CGDD000005；黄票打印纸10", "80,000；采购付款",
    )
    for filename in ("anchors.json", "anchors.full.json"):
        data = json.loads((ROOT / "config" / filename).read_text(encoding="utf-8"))
        for case in data.get("cases", []):
            if (case.get("assert") or {}).get("verdict") != "通过":
                continue
            negative = case.get("negative_criteria", "") or ""
            for text in stale_positive:
                assert text not in negative, (filename, case.get("qid"), text)


def test_only_binary_v2_profile_exists():
    assert not (ROOT / "profiles" / "ontoqa-smoke-binary.json").exists()
    assert not (ROOT / "profiles" / "ontoqa-smoke-binary.yaml").exists()
    assert (ROOT / "profiles" / "ontoqa-smoke-binary-v2.json").exists()
    index = json.loads((ROOT / "profiles" / "index.json").read_text(encoding="utf-8"))
    names = {p.get("name") for p in index.get("profiles", [])}
    assert "ontoqa-smoke-binary-v2" in names
    assert "ontoqa-smoke-binary" not in names


def test_call_chat_retries(monkeypatch):
    calls = []

    def fake_once(messages, temperature=0):
        calls.append(1)
        if len(calls) < 3:
            raise model_judge.ModelError("temporary")
        return "ok"

    monkeypatch.setattr(model_judge, "_call_chat_once", fake_once)
    out = model_judge.call_chat([{"role": "user", "content": "x"}])
    assert out == "ok"
    assert len(calls) == 3


def test_call_chat_stops_after_retry_limit(monkeypatch):
    calls = []

    def fake_once(messages, temperature=0):
        calls.append(1)
        raise model_judge.ModelError("always fail")

    monkeypatch.setattr(model_judge, "_call_chat_once", fake_once)
    try:
        model_judge.call_chat([{"role": "user", "content": "x"}])
    except model_judge.ModelError:
        pass
    else:
        raise AssertionError("expected ModelError")
    assert len(calls) >= 2


def test_model_env_numeric_types(monkeypatch):
    monkeypatch.setenv("QA_MODEL_TIMEOUT", "300")
    monkeypatch.setenv("QA_JUDGE_BATCH_SIZE", "3")
    monkeypatch.setenv("QA_MODEL_RETRY_LIMIT", "2")
    monkeypatch.setenv("QA_MODEL_RETRY_BACKOFF", "1.5")
    cfg = cfgmod.load_config()["model"]
    assert isinstance(cfg["timeout"], int)
    assert isinstance(cfg["judge_batch_size"], int)
    assert isinstance(cfg["retry_limit"], int)
    assert isinstance(cfg["retry_backoff_seconds"], float)


def test_judge_batches_cases(monkeypatch):
    monkeypatch.setenv("QA_JUDGE_BATCH_SIZE", "2")
    monkeypatch.setenv("QA_MODEL_RETRY_LIMIT", "0")
    profile = {
        "name": "retry-profile", "verdict_mode": "binary",
        "principle": "按题面判断", "thresholds": {},
        "verdicts": [{"key": "pass", "label": "通过"},
                     {"key": "fail", "label": "不通过"},
                     {"key": "missing", "label": "未采集"}],
    }
    cases = [{"qid": str(i), "prompt": "题", "expected": ""} for i in range(5)]
    results = {str(i): {"answer_text": "回答"} for i in range(5)}
    seen = []

    def fake_chat(messages, temperature=0):
        payload = json.loads(messages[1]["content"])
        qids = [x["qid"] for x in payload["items"]]
        seen.append(qids)
        return json.dumps({"items": [{"qid": q, "verdict": "通过", "reason": "符合预期"}
                                      for q in qids]}, ensure_ascii=False)

    monkeypatch.setattr(model_judge, "call_chat", fake_chat)
    items, meta = model_judge.judge(cases, results, profile)
    assert len(items) == 5
    assert seen == [["0", "1"], ["2", "3"], ["4"]]
    assert meta["judge_batches"] == 3


def test_model_failure_falls_back_to_manual_review(tmp_path, monkeypatch):
    import platform_engine as engine

    cases = [{"qid": "Q1", "prompt": "题", "expected": ""}]
    (tmp_path / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "results.json").write_text(
        json.dumps({"Q1": {"verdict": "未采集"}}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "progress.json").write_text(
        json.dumps({"Q1": {"answer": "已采集回答", "elapsed": 1.2}}, ensure_ascii=False), encoding="utf-8")

    events = []
    monkeypatch.setattr(engine.store, "event", lambda *a, **k: events.append(a))
    monkeypatch.setattr(engine, "_ensure_active", lambda task_id: None)

    class FakeModelError(Exception):
        pass

    import types
    fake_model_judge = types.ModuleType("model_judge")
    fake_model_judge.ModelError = FakeModelError
    fake_model_judge.judge = lambda *a, **k: None
    fake_model_judge.merge_judgements = lambda *a, **k: None
    fake_model_judge.model_meta = lambda: {}
    fake_model_judge.run_anchor_calibration = lambda profile: (_ for _ in ()).throw(
        FakeModelError("模型调用失败（重试 2 次）: HTTP Error 401: Unauthorized"))
    monkeypatch.setitem(sys.modules, "model_judge", fake_model_judge)

    try:
        engine._score("t1", tmp_path, {"execution": {"auto_judge": True}},
                      {"verdict_mode": "binary", "dimensions": []})
    except engine.PipelineManualReview as e:
        assert "人工判读" in str(e)
    else:
        raise AssertionError("expected PipelineManualReview")

    saved = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert "已采集回答" in saved["Q1"]["answer_html"]
    assert saved["Q1"]["verdict"] == "待判读"


def test_deploy_syncs_versioned_config():
    text = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    for marker in (
        "sync_versioned_config",
        "/app/defaults/config/$file",
        "/app/defaults/profiles/$file",
        "anchors.json",
        "anchors.full.json",
        "ontoqa-smoke-binary-v2.json",
        "ontoqa-smoke-binary.json",
    ):
        assert marker in text


def test_pending_verdicts_are_not_counted_as_judged(tmp_path, monkeypatch):
    import platform_engine as engine

    (tmp_path / "cases.json").write_text(
        json.dumps([{"qid": "Q1"}, {"qid": "Q2"}], ensure_ascii=False), encoding="utf-8")
    (tmp_path / "results.json").write_text(json.dumps({
        "Q1": {"verdict": "通过"},
        "Q2": {"verdict": "待判读"},
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "progress.json").write_text(json.dumps({
        "Q1": {"answer": "A"},
        "Q2": {"answer": "B"},
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "task.json").write_text(json.dumps({
        "task_id": "t1", "profile": "ontoqa-smoke-binary-v2", "verdict_mode": "binary"
    }, ensure_ascii=False), encoding="utf-8")

    row = {
        "task_id": "t1", "state": "WAIT_REVIEW", "mode": "run_only",
        "profile": "ontoqa-smoke-binary-v2", "target": "assistant",
        "created_at": "2026-12-18 10:00", "payload": {},
    }
    monkeypatch.setattr(engine.store, "get_task", lambda task_id: row)
    monkeypatch.setattr(engine, "run_dir", lambda task_id: tmp_path)

    brief = engine.task_brief(row)
    assert brief["collected"] == 2
    assert brief["passed"] == 1
    assert brief["judged"] == 1


def test_anchor_smoke_mode_uses_subset_and_cache(monkeypatch, tmp_path):
    anchors = {
        "cases": [
            {"qid": qid, "answer": "答案", "assert": {"verdict": "通过", "total_min": 85, "total_max": 100}}
            for qid in ("A", "B", "C", "D")
        ]
    }
    anchors_path = tmp_path / "anchors.json"
    anchors_path.write_text(json.dumps(anchors, ensure_ascii=False), encoding="utf-8")
    cfg = {
        "model": {
            "provider": "openai", "name": "m", "version": "v1", "api_url": "http://x",
            "api_key_env": "QA_MODEL_API_KEY", "anchors_file": str(anchors_path),
            "anchor_batch_size": 2, "anchor_mode": "smoke",
            "anchor_smoke_qids": ["A", "B"],
            "anchor_cache_file": str(tmp_path / "cache.json"),
        },
        "paths": {"runs": str(tmp_path)},
    }
    monkeypatch.setattr(model_judge, "load_config", lambda: cfg)
    monkeypatch.setattr(model_judge, "load_profile", lambda name: ({}, b"profile", None))
    seen = []

    def fake_judge(cases, results, profile):
        seen.extend(c["qid"] for c in cases)
        return ({c["qid"]: {"verdict": "通过", "reason": "ok", "cover": 100} for c in cases},
                {"name": "m", "version": "v1"})

    monkeypatch.setattr(model_judge, "judge", fake_judge)
    profile = {"name": "p", "verdict_mode": "binary", "verdicts": [], "dimensions": []}
    ok, detail = model_judge.run_anchor_calibration(profile)
    assert ok is True
    assert "smoke 模式 2 题" in detail
    assert sorted(seen) == ["A", "B"]

    seen.clear()
    ok, detail = model_judge.run_anchor_calibration(profile)
    assert ok is True
    assert "命中缓存" in detail
    assert seen == []

    ok, detail = model_judge.run_anchor_calibration(profile, force=True)
    assert ok is True
    assert sorted(seen) == ["A", "B"]


def test_anchor_full_mode_uses_all_cases(monkeypatch, tmp_path):
    anchors = {
        "cases": [
            {"qid": qid, "answer": "答案", "assert": {"verdict": "通过", "total_min": 85, "total_max": 100}}
            for qid in ("A", "B", "C", "D")
        ]
    }
    anchors_path = tmp_path / "anchors.json"
    anchors_path.write_text(json.dumps(anchors, ensure_ascii=False), encoding="utf-8")
    cfg = {
        "model": {
            "provider": "openai", "name": "m", "version": "v1", "api_url": "http://x",
            "api_key_env": "QA_MODEL_API_KEY", "anchors_file": str(anchors_path),
            "anchor_batch_size": 2, "anchor_mode": "full",
            "anchor_cache_file": str(tmp_path / "cache.json"),
        },
        "paths": {"runs": str(tmp_path)},
    }
    monkeypatch.setattr(model_judge, "load_config", lambda: cfg)
    monkeypatch.setattr(model_judge, "load_profile", lambda name: ({}, b"profile", None))
    seen = []

    def fake_judge(cases, results, profile):
        seen.extend(c["qid"] for c in cases)
        return ({c["qid"]: {"verdict": "通过", "reason": "ok", "cover": 100} for c in cases},
                {"name": "m", "version": "v1"})

    monkeypatch.setattr(model_judge, "judge", fake_judge)
    profile = {"name": "p", "verdict_mode": "binary", "verdicts": [], "dimensions": []}
    ok, detail = model_judge.run_anchor_calibration(profile)
    assert ok is True
    assert "full 模式 4 题" in detail
    assert sorted(seen) == ["A", "B", "C", "D"]


def test_gold_verdict_overrides_contradictory_negative_hit(monkeypatch):
    cases = [{
        "qid": "Q1",
        "expected": "关键值",
        "negative_criteria": "错误模式",
        "_gold_verdict": "通过",
        "assert": {"verdict": "通过", "total_min": 85, "total_max": 100},
    }]
    profile = {
        "name": "score-profile", "verdict_mode": "score",
        "principle": "按表内标准判读",
        "thresholds": {"pass": 85, "conditional": 70},
        "dimensions": [
            {"key": "cover", "max": 45}, {"key": "fact", "max": 25},
            {"key": "view", "max": 20}, {"key": "comp", "max": 10},
            {"key": "extra", "max": 0, "min": -10},
        ],
    }
    item = {
        "qid": "Q1",
        "table_verdict": "pass",
        "why": "未命中负例",
        "cover": 45, "fact": 25, "view": 20, "comp": 10, "extra": 0,
        "criteria_checks": [
            {"source": "expected", "criterion": "关键值", "result": "hit", "evidence": "命中"},
            {"source": "negative_criteria", "criterion": "错误模式", "result": "hit", "evidence": "矛盾标记"},
        ],
    }
    out = model_judge._arbitrate_table_criteria(cases, {"Q1": item}, profile)
    total = sum(out["Q1"].get(k, 0) for k in ("cover", "fact", "view", "comp", "extra"))
    assert total >= 85
    assert out["Q1"]["table_verdict"] == "pass"


def test_gold_verdict_is_not_sent_to_model():
    payload = model_judge._user_payload(
        [{"qid": "Q1", "prompt": "题", "_gold_verdict": "通过"}],
        {"Q1": {"answer_text": "答案"}},
        {"name": "p"},
    )
    assert "_gold_verdict" not in payload


def test_anchor_failure_warns_and_continues(monkeypatch, tmp_path):
    import platform_engine as engine

    (tmp_path / "cases.json").write_text(json.dumps([{"qid": "Q1"}], ensure_ascii=False), encoding="utf-8")
    (tmp_path / "results.json").write_text(json.dumps({}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "progress.json").write_text(json.dumps({"Q1": {"answer": "答案"}}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "task.json").write_text(json.dumps({"task_id": "t1", "profile": "p"}, ensure_ascii=False), encoding="utf-8")

    events = []
    monkeypatch.setattr(engine.store, "event", lambda *a, **k: events.append(a))
    monkeypatch.setattr(engine, "_ensure_active", lambda task_id: None)
    monkeypatch.setattr(engine, "load_config", lambda: {"model": {"anchor_failure_policy": "warn"}})
    monkeypatch.setattr(engine, "_read", lambda path, default=None: default if not Path(path).exists() else json.loads(Path(path).read_text(encoding="utf-8")))
    monkeypatch.setattr(engine, "_write", lambda path, obj: Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8"))
    import types
    fake = types.ModuleType("model_judge")
    fake.ModelError = type("ModelError", (Exception,), {})
    fake.run_anchor_calibration = lambda profile: (False, "锚题失败")
    fake.judge = lambda cases, results, profile, on_batch=None: ({}, {"name": "m", "version": "v1"})
    fake.merge_judgements = lambda results, items, profile: None
    fake.model_meta = lambda: {"name": "m", "version": "v1"}
    monkeypatch.setitem(sys.modules, "model_judge", fake)

    engine._score("t1", tmp_path, {"execution": {"auto_judge": True}}, {"verdict_mode": "binary"})
    task = json.loads((tmp_path / "task.json").read_text(encoding="utf-8"))
    assert task["anchor_calibration"]["ok"] is False
    assert task["anchor_calibration"]["blocking"] is False
    assert any("anchor_calibration" in str(e) for e in events)


def test_anchor_failure_block_mode_raises(monkeypatch, tmp_path):
    import platform_engine as engine

    (tmp_path / "cases.json").write_text(json.dumps([{"qid": "Q1"}], ensure_ascii=False), encoding="utf-8")
    (tmp_path / "results.json").write_text(json.dumps({}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "progress.json").write_text(json.dumps({"Q1": {"answer": "答案"}}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "task.json").write_text(json.dumps({"task_id": "t1", "profile": "p"}, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(engine.store, "event", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ensure_active", lambda task_id: None)
    monkeypatch.setattr(engine, "load_config", lambda: {"model": {"anchor_failure_policy": "block"}})
    monkeypatch.setattr(engine, "_read", lambda path, default=None: default if not Path(path).exists() else json.loads(Path(path).read_text(encoding="utf-8")))
    monkeypatch.setattr(engine, "_write", lambda path, obj: Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8"))
    import types
    fake = types.ModuleType("model_judge")
    fake.ModelError = type("ModelError", (Exception,), {})
    fake.run_anchor_calibration = lambda profile: (False, "锚题失败")
    fake.judge = lambda cases, results, profile, on_batch=None: ({}, {"name": "m", "version": "v1"})
    fake.merge_judgements = lambda results, items, profile: None
    fake.model_meta = lambda: {"name": "m", "version": "v1"}
    monkeypatch.setitem(sys.modules, "model_judge", fake)

    try:
        engine._score("t1", tmp_path, {"execution": {"auto_judge": True}}, {"verdict_mode": "binary"})
    except engine.PipelineFail as e:
        assert "锚题失败" in str(e)
    else:
        raise AssertionError("expected PipelineFail")


def test_internal_gold_does_not_override_explicit_fail():
    cases = [{
        "qid": "Q1", "expected": "关键值", "negative_criteria": "错误模式",
        "_gold_verdict": "通过",
        "assert": {"verdict": "通过", "total_min": 85, "total_max": 100},
    }]
    profile = {
        "name": "score-profile", "verdict_mode": "score",
        "principle": "按表内标准判读",
        "thresholds": {"pass": 85, "conditional": 70},
        "dimensions": [
            {"key": "cover", "max": 45}, {"key": "fact", "max": 25},
            {"key": "view", "max": 20}, {"key": "comp", "max": 10},
            {"key": "extra", "max": 0, "min": -10},
        ],
    }
    item = {
        "qid": "Q1", "table_verdict": "fail", "why": "负例命中",
        "cover": 20, "fact": 10, "view": 20, "comp": 10, "extra": 0,
        "criteria_checks": [
            {"source": "expected", "criterion": "关键值", "result": "miss", "evidence": "缺关键值"},
            {"source": "negative_criteria", "criterion": "错误模式", "result": "hit", "evidence": "出现错误"},
        ],
    }
    out = model_judge._arbitrate_table_criteria(cases, {"Q1": item}, profile)
    total = sum(out["Q1"].get(k, 0) for k in ("cover", "fact", "view", "comp", "extra"))
    assert total < 85
    assert out["Q1"]["table_verdict"] == "fail"


def test_external_gold_keeps_original_negative_hit_behavior():
    cases = [{
        "qid": "Q1", "expected": "关键值", "negative_criteria": "错误模式",
        "gold_verdict": "通过",
        "assert": {"verdict": "通过", "total_min": 85, "total_max": 100},
    }]
    profile = {
        "name": "score-profile", "verdict_mode": "score",
        "principle": "按表内标准判读",
        "thresholds": {"pass": 85, "conditional": 70},
        "dimensions": [
            {"key": "cover", "max": 45}, {"key": "fact", "max": 25},
            {"key": "view", "max": 20}, {"key": "comp", "max": 10},
            {"key": "extra", "max": 0, "min": -10},
        ],
    }
    item = {
        "qid": "Q1", "table_verdict": "pass", "why": "未命中负例",
        "cover": 45, "fact": 25, "view": 20, "comp": 10, "extra": 0,
        "criteria_checks": [
            {"source": "expected", "criterion": "关键值", "result": "hit", "evidence": "命中"},
            {"source": "negative_criteria", "criterion": "错误模式", "result": "hit", "evidence": "矛盾标记"},
        ],
    }
    out = model_judge._arbitrate_table_criteria(cases, {"Q1": item}, profile)
    assert out["Q1"]["table_verdict"] == "fail"


def test_judge_calls_on_batch_for_each_chunk(monkeypatch):
    monkeypatch.setenv("QA_JUDGE_BATCH_SIZE", "2")
    monkeypatch.setenv("QA_MODEL_RETRY_LIMIT", "0")
    profile = {
        "name": "retry-profile", "verdict_mode": "binary",
        "principle": "按题面判断", "thresholds": {},
        "verdicts": [{"key": "pass", "label": "通过"},
                     {"key": "fail", "label": "不通过"},
                     {"key": "missing", "label": "未采集"}],
    }
    cases = [{"qid": str(i), "prompt": "题", "expected": ""} for i in range(5)]
    results = {str(i): {"answer_text": "回答"} for i in range(5)}
    batches = []

    def fake_chat(messages, temperature=0):
        payload = json.loads(messages[1]["content"])
        qids = [x["qid"] for x in payload["items"]]
        return json.dumps({"items": [{"qid": q, "verdict": "通过", "reason": "符合预期"}
                                      for q in qids]}, ensure_ascii=False)

    monkeypatch.setattr(model_judge, "call_chat", fake_chat)
    items, meta = model_judge.judge(
        cases, results, profile, on_batch=lambda batch_items, batch_meta: batches.append(sorted(batch_items)))
    assert len(items) == 5
    assert batches == [["0", "1"], ["2", "3"], ["4"]]
    assert meta["judge_batches"] == 3


def test_score_persists_each_judge_batch(tmp_path, monkeypatch):
    import platform_engine as engine

    cases = [{"qid": q} for q in ("A", "B", "C", "D")]
    (tmp_path / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "results.json").write_text(json.dumps({}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "progress.json").write_text(
        json.dumps({q: {"answer": "答案"} for q in ("A", "B", "C", "D")}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "task.json").write_text(json.dumps({"task_id": "t1", "profile": "p"}, ensure_ascii=False), encoding="utf-8")
    writes = []

    monkeypatch.setattr(engine.store, "event", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_ensure_active", lambda task_id: None)
    monkeypatch.setattr(engine, "load_config", lambda: {"model": {"anchor_failure_policy": "warn"}})
    monkeypatch.setattr(engine, "run_dir", lambda task_id: tmp_path)
    monkeypatch.setattr(engine, "_read", lambda path, default=None: default if not Path(path).exists() else json.loads(Path(path).read_text(encoding="utf-8")))
    monkeypatch.setattr(engine, "_write", lambda path, obj: (writes.append(Path(path).name), Path(path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8"))[1])
    monkeypatch.setattr(engine.store, "save_model_run", lambda task_id, meta: None)
    import types
    fake = types.ModuleType("model_judge")
    fake.ModelError = type("ModelError", (Exception,), {})
    fake.run_anchor_calibration = lambda profile: (True, "cache")

    def fake_judge(cases, results, profile, on_batch=None):
        batches = [{"A": {"verdict": "通过"}, "B": {"verdict": "通过"}},
                   {"C": {"verdict": "通过"}, "D": {"verdict": "通过"}}]
        meta = {"name": "m", "version": "v1"}
        for batch in batches:
            if on_batch:
                on_batch(batch, meta)
        all_items = {}
        for batch in batches:
            all_items.update(batch)
        return all_items, meta

    fake.judge = fake_judge

    def fake_merge(results, items, profile):
        for qid, item in items.items():
            results.setdefault(qid, {}).update(item)

    fake.merge_judgements = fake_merge
    fake.model_meta = lambda: {"name": "m", "version": "v1"}
    monkeypatch.setitem(sys.modules, "model_judge", fake)

    engine._score("t1", tmp_path, {"execution": {"auto_judge": True}}, {"verdict_mode": "binary"})
    assert writes.count("results.json") >= 3
