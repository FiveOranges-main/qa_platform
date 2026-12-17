# -*- coding: utf-8 -*-
"""模型调用重试与判读分批最小回归测试。"""
from __future__ import annotations

import json
from pathlib import Path

import model_judge
import platform_config as cfgmod

ROOT = Path(__file__).resolve().parents[1]


def test_verified_anchor_criteria_are_correct():
    data = json.loads((ROOT / "config" / "anchors.json").read_text(encoding="utf-8"))
    cases = {c.get("qid"): c for c in data.get("cases", [])}
    sr04 = cases.get("SM-SR-04", {})
    assert "99.8%" in sr04.get("expected", "")
    assert "6 行" in sr04.get("expected", "")
    assert "GUID" in sr04.get("negative_criteria", "")
    assert "内码口径；主值 99%" not in sr04.get("negative_criteria", "")
    api01 = cases.get("SM-API-01", {})
    assert "32 条" in api01.get("expected", "")
    bom01 = cases.get("SM-BOM-01", {})
    assert "FIsDefault=0" in bom01.get("expected", "")
    for qid in ("SM-SR-01", "SM-ORD-01", "SM-ORD-04", "SM-PUR-02"):
        assert "；" in cases[qid].get("negative_criteria", "")
        assert "错" in cases[qid].get("negative_criteria", "") or "不是" in cases[qid].get("negative_criteria", "")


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
