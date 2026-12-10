# -*- coding: utf-8 -*-
"""失败题稳定性分析最小回归测试。"""
from __future__ import annotations

import json

import platform_engine as engine
import platform_store as store
from platform_config import run_dir


TASK_ID = "stability-selftest"
PROFILE = "stability-binary"


def _ensure_profile():
    if (engine.profiles_dir() / (PROFILE + ".json")).exists():
        return
    engine.create_profile({
        "name": PROFILE, "version": "v1", "verdict_mode": "binary",
        "principle": "按预期要点判定通过或不通过",
        "verdicts": [
            {"key": "pass", "label": "通过"},
            {"key": "fail", "label": "不通过"},
            {"key": "not_collected", "label": "未采集"},
        ],
        "report": {"group_by": "category", "show": ["qid", "prompt", "verdict"]},
    })


def _setup():
    _ensure_profile()
    store.purge_task(TASK_ID)
    rd = run_dir(TASK_ID)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {"profile": PROFILE, "verdict_mode": "binary"})
    engine._write(rd / "cases.json", [
        {"qid": "Q1", "prompt": "稳定失败", "category": "测试"},
        {"qid": "Q2", "prompt": "偶发失败", "category": "测试"},
        {"qid": "Q3", "prompt": "已恢复", "category": "测试"},
        {"qid": "Q4", "prompt": "回归", "category": "测试"},
    ])
    engine._write(rd / "progress.json", {})
    history_results = [
        {"Q1": {"verdict": "不通过"}, "Q2": {"verdict": "通过"},
         "Q3": {"verdict": "不通过"}, "Q4": {"verdict": "通过"}},
        {"Q1": {"verdict": "不通过"}, "Q2": {"verdict": "不通过"},
         "Q3": {"verdict": "不通过"}, "Q4": {"verdict": "通过"}},
        {"Q1": {"verdict": "不通过"}, "Q2": {"verdict": "通过"},
         "Q3": {"verdict": "不通过"}, "Q4": {"verdict": "通过"}},
    ]
    current_results = {
        "Q1": {"verdict": "不通过"}, "Q2": {"verdict": "通过"},
        "Q3": {"verdict": "通过"}, "Q4": {"verdict": "不通过"},
    }
    for index, results in enumerate(history_results):
        folder = rd / "history" / ("20260101-00000%d-000000" % index)
        folder.mkdir(parents=True, exist_ok=True)
        engine._write(folder / "task.json", {"profile": PROFILE, "verdict_mode": "binary"})
        engine._write(folder / "results.json", results)
        engine._write(folder / "run_meta.json", {
            "run_at": "2026-01-0%d 00:00:00" % (index + 1),
            "trigger": "rerun_snapshot",
        })
    engine._write(rd / "results.json", current_results)
    store.save_task(TASK_ID, "DONE", profile=PROFILE, title="稳定性测试",
                    payload={"profile": PROFILE})


def test_stability_classifies_trends():
    _setup()
    rd = run_dir(TASK_ID)
    task = engine._read(rd / "task.json", {})
    cases = engine._read(rd / "cases.json", [])
    results = engine._read(rd / "results.json", {})
    data = engine._build_stability(rd, task, cases, results)

    trends = {item["qid"]: item["trend"] for item in data["items"]}
    assert trends == {
        "Q1": "稳定失败", "Q2": "偶发失败",
        "Q3": "已恢复", "Q4": "回归",
    }
    q1 = next(item for item in data["items"] if item["qid"] == "Q1")
    assert q1["failed"] == 4
    assert q1["consecutive_failures"] == 4
    assert q1["failure_rate"] == 100.0
    assert len(data["rounds"]) == 4
    store.purge_task(TASK_ID)


def test_stability_report_contains_block(tmp_path):
    _setup()
    rd = run_dir(TASK_ID)
    task = engine._read(rd / "task.json", {})
    cases = engine._read(rd / "cases.json", [])
    results = engine._read(rd / "results.json", {})
    engine._write(rd / "stability_compare.json",
                  engine._build_stability(rd, task, cases, results))
    engine._render_report_artifacts(TASK_ID, rd, {"profile": PROFILE})
    html = (rd / "report.html").read_text(encoding="utf-8")
    assert "失败题稳定性分析" in html
    assert "稳定失败" in html
    assert "回归" in html
    store.purge_task(TASK_ID)
