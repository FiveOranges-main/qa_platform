# -*- coding: utf-8 -*-
"""人工判读最小回归测试。"""
from __future__ import annotations

import pytest

import platform_engine as engine
import platform_store as store
from platform_config import run_dir
from profile_utils import profile_sha256

BIN_PROFILE = "review-selftest-binary"
SCORE_PROFILE = "review-selftest-score"


def _ensure_profiles():
    if not (engine.profiles_dir() / (BIN_PROFILE + ".json")).exists():
        engine.create_profile({
            "name": BIN_PROFILE, "version": "v1", "verdict_mode": "binary",
            "principle": "按预期要点判定通过或不通过",
            "verdicts": [
                {"key": "pass", "label": "通过"},
                {"key": "fail", "label": "不通过"},
                {"key": "not_collected", "label": "未采集"},
            ],
            "report": {"group_by": "category", "show": ["qid", "prompt", "verdict"]},
        })
    if not (engine.profiles_dir() / (SCORE_PROFILE + ".json")).exists():
        engine.create_profile({
            "name": SCORE_PROFILE, "version": "v1", "verdict_mode": "score",
            "principle": "按维度评分",
            "dimensions": [
                {"key": "accuracy", "name": "准确性", "max": 40},
                {"key": "completeness", "name": "完整性", "max": 30},
                {"key": "clarity", "name": "清晰度", "max": 30},
                {"key": "deduction", "name": "严重问题", "max": 0, "min": -10},
            ],
            "thresholds": {"pass": 85, "conditional": 70},
            "deduction_hints": {}, "attribution": {},
        })


def _setup(task_id: str, profile: str, mode: str) -> None:
    _ensure_profiles()
    store.purge_task(task_id)
    rd = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {
        "profile": profile, "verdict_mode": mode, "title": "人工判读测试",
        "profile_sha256": profile_sha256(profile),
    })
    engine._write(rd / "cases.json", [
        {"qid": "Q1", "category": "分类", "prompt": "问题一", "expected": "要点一"},
    ])
    engine._write(rd / "progress.json", {"Q1": {"answer": "这是采集到的回答"}})
    engine._write(rd / "results.json", {"Q1": {"verdict": "未采集", "reason": "", "answer_html": ""}})
    store.save_task(task_id, "WAIT_REVIEW", profile=profile, title="人工判读测试",
                    payload={"profile": profile, "execution": {"auto_judge": False}})


def test_manual_review_view_does_not_call_model():
    task_id = "manual-view-selftest"
    _setup(task_id, BIN_PROFILE, "binary")
    view = engine.manual_review_view(task_id)
    assert view["editable"] is True
    assert view["mode"] == "binary"
    assert view["items"][0]["answer"] == "这是采集到的回答"
    assert [v["key"] for v in view["verdicts"]] == ["pass", "fail", "not_collected"]
    store.purge_task(task_id)


def test_save_binary_manual_review_generates_report():
    task_id = "manual-binary-selftest"
    _setup(task_id, BIN_PROFILE, "binary")
    result = engine.save_manual_review(task_id, {"items": [
        {"qid": "Q1", "verdict": "通过", "reason": "符合预期"},
    ]})
    assert result["complete"] is True
    assert result["state"] == "DONE"
    results = engine._read(run_dir(task_id) / "results.json", {})
    assert results["Q1"]["verdict"] == "通过"
    assert results["Q1"]["manual_reviewed"] is True
    assert (run_dir(task_id) / "report.html").exists()
    store.purge_task(task_id)


def test_save_binary_manual_review_rejects_invalid_verdict():
    task_id = "manual-invalid-selftest"
    _setup(task_id, BIN_PROFILE, "binary")
    with pytest.raises(ValueError, match="判定不合法"):
        engine.save_manual_review(task_id, {"items": [
            {"qid": "Q1", "verdict": "可能通过", "reason": "理由"},
        ]})
    store.purge_task(task_id)


def test_save_score_manual_review_computes_total_and_generates_report():
    task_id = "manual-score-selftest"
    _setup(task_id, SCORE_PROFILE, "score")
    result = engine.save_manual_review(task_id, {"items": [
        {"qid": "Q1", "scores": {"accuracy": 40, "completeness": 30,
                                "clarity": 20, "deduction": 0},
         "why": "各项符合", "issues": [], "miss": []},
    ]})
    assert result["complete"] is True
    assert result["state"] == "DONE"
    results = engine._read(run_dir(task_id) / "results.json", {})
    assert results["Q1"]["total"] == 90
    assert results["Q1"]["judge_source"] == "manual"
    assert (run_dir(task_id) / "report.html").exists()
    store.purge_task(task_id)
