# -*- coding: utf-8 -*-
"""报告渲染最小回归测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import render_report
import platform_engine as engine
from platform_config import run_dir
from profile_utils import profile_sha256

PROFILE_NAME = "report-selftest-binary"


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


def test_report_renders_rerun_compare_and_renamed_baseline(monkeypatch):
    _ensure_profile()
    task_id = "report-selftest"
    rd: Path = run_dir(task_id)
    rd.mkdir(parents=True, exist_ok=True)
    engine._write(rd / "task.json", {
        "title": "报告测试", "profile": PROFILE_NAME,
        "profile_sha256": profile_sha256(PROFILE_NAME), "verdict_mode": "binary",
    })
    engine._write(rd / "cases.json", [
        {"qid": "Q1", "category": "分类", "prompt": "问题一", "expected": "要点"},
    ])
    engine._write(rd / "results.json", {"Q1": {"verdict": "通过", "answer_html": "<p>答案</p>"}})
    engine._write(rd / "rerun_compare.json", {
        "has_previous": True, "run_at": "2026-01-01 00:00:00", "metric": "判定",
        "summary": {"improved": 1, "regressed": 0, "unchanged": 0, "total": 1},
        "items": [{"qid": "Q1", "previous": "不通过", "current": "通过", "delta": "", "change": "改善"}],
    })
    engine._write(rd / "baseline_compare.json", {
        "items": [{"qid": "Q1", "previous": "不通过", "current": "通过", "change": "判定变化"}],
    })

    out = rd / "report.html"
    monkeypatch.setattr(sys, "argv", ["render_report.py", "--task", str(rd / "task.json"), "--out", str(out)])
    render_report.main()

    html = out.read_text(encoding="utf-8")
    assert "重跑前后变化" in html
    assert "同标准历史基线（参考）" in html
    assert "答案变化对比" not in html


def test_css_text_reads_report_css():
    css = render_report.css_text()
    assert ".wrap" in css
    assert ".card" in css
    assert "box-sizing" in css


def test_score_report_does_not_nest_style_tags():
    base = '<!doctype html><html><head><style>.a{color:red}</style></head><body><h2>issues</h2></body></html>'
    out = render_report._inject_score_addons(base, {}, [])
    assert "<style><style>" not in out
    assert "</style></style>" not in out
    assert out.count("<style>") == out.count("</style>") == 1
    assert ".std{" in out
