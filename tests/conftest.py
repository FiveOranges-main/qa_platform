# -*- coding: utf-8 -*-
"""测试隔离：所有运行数据写入临时目录，不接触真实配置和凭证。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

TEST_ROOT = Path(tempfile.mkdtemp(prefix="qa_platform_tests_"))
PROJECT_ROOT = Path(__file__).resolve().parents[1]
(TEST_ROOT / "config").mkdir(parents=True, exist_ok=True)
(TEST_ROOT / "runs").mkdir(parents=True, exist_ok=True)
(TEST_ROOT / "profiles").mkdir(parents=True, exist_ok=True)
(TEST_ROOT / "assets").mkdir(parents=True, exist_ok=True)

CONFIG = {
    "runtime": {"use_builtin_adapters": True, "allow_local_skills": False},
    "adapters": {
        "collector": str(PROJECT_ROOT / "scripts" / "adapters" / "collector"),
        "source": str(PROJECT_ROOT / "scripts" / "adapters" / "source"),
        "report": str(PROJECT_ROOT / "scripts" / "adapters" / "report"),
        "config": str(PROJECT_ROOT / "config" / "adapters"),
    },
    "paths": {
        "runs": str(TEST_ROOT / "runs"),
        "profiles": str(TEST_ROOT / "profiles"),
        "assets": str(TEST_ROOT / "assets"),
        "prototype": str(TEST_ROOT / "prototype"),
        "db": str(TEST_ROOT / "runs" / "platform.sqlite3"),
    },
    "model": {
        "provider": "openai",
        "api_url": "",
        "api_key_env": "QA_TEST_MODEL_API_KEY",
        "name": "test-model",
        "version": "v1",
        "temperature": 0,
        "timeout": 1,
        "anchors_file": str(TEST_ROOT / "config" / "anchors.json"),
    },
    "server": {"api_token": "", "allowed_origins": []},
    "skills": {"qa": str(TEST_ROOT / "skills" / "qa"), "data": str(TEST_ROOT / "skills" / "data")},
}
(TEST_ROOT / "config" / "platform.json").write_text(
    json.dumps(CONFIG, ensure_ascii=False, indent=1), encoding="utf-8")
(TEST_ROOT / "config" / "anchors.json").write_text("{}", encoding="utf-8")

os.environ["QA_PROJECT_ROOT"] = str(TEST_ROOT)
os.environ["QA_PLATFORM_CONFIG"] = str(TEST_ROOT / "config" / "platform.json")
for key in ("QA_MODEL_API_KEY", "QA_COOKIE", "K3_COOKIE", "QA_API_TOKEN"):
    os.environ.pop(key, None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import credential_store  # noqa: E402
import platform_store as store  # noqa: E402
import platform_engine as engine  # noqa: E402

credential_store._CRED_FILE = TEST_ROOT / "runs" / ".credentials.json"
store.init_db()
engine._enqueue = lambda task_id: None  # 测试中不启动真实子进程


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch):
    """每个用例前重置内存凭证，避免用例互相污染。"""
    with credential_store._LOCK:
        credential_store._STORE.clear()
    credential_store._CRED_FILE.unlink(missing_ok=True)
    monkeypatch.setenv("QA_PROJECT_ROOT", str(TEST_ROOT))
    monkeypatch.setenv("QA_PLATFORM_CONFIG", str(TEST_ROOT / "config" / "platform.json"))
    yield


def pytest_sessionfinish(session, exitstatus):
    # 后台 worker 是 daemon 线程；测试结束时先让它查不到任务，再删除临时库。
    store.list_tasks = lambda: []
    engine._QUEUED.clear()
    engine._RUNNING.clear()
    store.init_db()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)
