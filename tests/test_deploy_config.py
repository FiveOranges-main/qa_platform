# -*- coding: utf-8 -*-
"""部署配置外置最小回归测试。"""
from __future__ import annotations

from pathlib import Path

import platform_config as cfgmod

ROOT = Path(__file__).resolve().parents[1]


def test_env_overrides_file_values(monkeypatch):
    monkeypatch.setenv("QA_SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("QA_SERVER_PORT", "9999")
    monkeypatch.setenv("QA_DB_PATH", "runs/deploy_test.sqlite3")
    monkeypatch.setenv("QA_MODEL_API_URL", "https://model.example.test/v1")
    monkeypatch.setenv("QA_MODEL_NAME", "deploy-model")
    monkeypatch.setenv("QA_LOCK_WAIT_SECONDS", "17")
    monkeypatch.setenv("QA_ALLOW_LOCAL_SKILLS", "true")
    cfg = cfgmod.load_config()
    assert cfg["server"]["host"] == "0.0.0.0"
    assert cfg["server"]["port"] == 9999
    assert cfg["paths"]["db"].endswith("runs\\deploy_test.sqlite3") or cfg["paths"]["db"].endswith("runs/deploy_test.sqlite3")
    assert cfg["model"]["api_url"] == "https://model.example.test/v1"
    assert cfg["model"]["name"] == "deploy-model"
    assert cfg["execution"]["lock_wait_seconds"] == 17
    assert cfg["runtime"]["allow_local_skills"] is True


def test_config_example_has_deploy_keys():
    text = (ROOT / "config" / "platform.example.json").read_text(encoding="utf-8")
    for key in ("use_builtin_adapters", "allow_local_skills", "lock_wait_seconds",
                "QA_MODEL_API_URL", "QA_SERVER_HOST"):
        assert key in text
