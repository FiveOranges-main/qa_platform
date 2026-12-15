# -*- coding: utf-8 -*-
"""采集器 streamUrl 解析回归测试。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "adapters" / "collector"))

import collect  # noqa: E402


BASE = "https://chatbox.smshj.com/api/v1/workspace"


def test_absolute_stream_url_unchanged():
    url = "https://chatbox.smshj.com/api/v1/workspace/runs/x/stream"
    assert collect.resolve_stream(url, BASE) == url


def test_root_relative_stream_url_uses_origin():
    url = "/api/v1/workspace/runs/x/stream"
    assert collect.resolve_stream(url, BASE) == (
        "https://chatbox.smshj.com/api/v1/workspace/runs/x/stream")


def test_base_relative_stream_url_uses_base():
    url = "runs/x/stream"
    assert collect.resolve_stream(url, BASE) == (
        "https://chatbox.smshj.com/api/v1/workspace/runs/x/stream")


def test_missing_base_raises_for_relative_url():
    try:
        collect.resolve_stream("/api/v1/workspace/runs/x/stream", "")
    except ValueError:
        return
    raise AssertionError("relative streamUrl without base should raise")
