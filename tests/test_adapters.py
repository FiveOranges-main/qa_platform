# -*- coding: utf-8 -*-
"""内置适配器最小回归测试：不依赖本机 WorkBuddy skill。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import platform_config
import render_report

ROOT = Path(__file__).resolve().parents[1]


def test_builtin_adapters_win_without_local_skills(monkeypatch):
    monkeypatch.setenv("QA_SKILLS_HOME", str(ROOT / "__missing_skills__"))
    collector = Path(platform_config.adapter_script("collect.py", "collector"))
    fetch = Path(platform_config.adapter_script("fetch.py", "source"))
    verify = Path(platform_config.adapter_script("verify.py", "source"))
    rules = Path(platform_config.adapter_script("rules.py", "report"))
    assert collector.exists() and collector.parent == ROOT / "scripts" / "adapters" / "collector"
    assert fetch.exists() and verify.exists()
    assert rules.exists()


def test_report_rules_loaded_from_builtin_adapter(monkeypatch):
    monkeypatch.setenv("QA_SKILLS_HOME", str(ROOT / "__missing_skills__"))
    helper = render_report._load_inject_module()
    assert helper is not None
    assert helper.loss_of("Q1", "cover", 45, None, {"cover": 40}) == 5
    assert helper.classify("编号不一致", {"dimensions": [{"key": "fact"}],
                                          "attribution": {"fact": ["编号"]}}) == "fact"


def test_adapter_config_falls_back_to_example():
    path = Path(platform_config.adapter_config("k3cloud.json"))
    assert path.exists()
    assert path.name.endswith(".example.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "your-" in data["base_url"]


def test_builtin_collector_runs_http_sse_without_skill(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _json(self, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            if self.path == "/sessions":
                return self._json({"data": {"id": "s1"}})
            if self.path == "/sessions/s1/messages":
                return self._json({"data": {"streamUrl": "/stream/s1"}})
            self.send_error(404)

        def do_GET(self):
            if self.path != "/stream/s1":
                return self.send_error(404)
            body = ('data: {"delta":"答案"}\n\n'
                    'event: message.done\n\n').encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = "http://127.0.0.1:%d" % server.server_address[1]
        questions = tmp_path / "questions.json"
        progress = tmp_path / "progress.json"
        config = tmp_path / "config.json"
        questions.write_text(json.dumps([{"qid": "Q1", "prompt": "问题一"}], ensure_ascii=False),
                             encoding="utf-8")
        config.write_text(json.dumps({
            "base_url": base, "assistant_ref": "test-bot",
            "gap_seconds": 0, "fail_limit": 2,
            "outputs": {"progress": str(progress)},
            "auth_env": "QA_TEST_COOKIE",
        }, ensure_ascii=False), encoding="utf-8")

        env = os.environ.copy()
        env["QA_TEST_COOKIE"] = "test-session"
        env["QA_SKILLS_HOME"] = str(ROOT / "__missing_skills__")
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [sys.executable, str(ROOT / "scripts" / "adapters" / "collector" / "collect.py"),
               "--questions", str(questions), "--config", str(config)]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        data = json.loads(progress.read_text(encoding="utf-8"))
        assert data["Q1"]["answer"] == "答案"
        assert data["Q1"]["err"] is None
    finally:
        server.shutdown()
        server.server_close()


def test_fetch_supports_base_url_override(tmp_path):
    import importlib.util
    from pathlib import Path

    path = ROOT / "scripts" / "adapters" / "source" / "fetch.py"
    spec = importlib.util.spec_from_file_location("fetch_adapter_probe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    adapter = {"base_url": "https://placeholder.example.com", "api_path": "/api", "objects": {"SAL_SaleOrder": {"form_id": "SAL_SaleOrder", "fields": ["FBillNo"], "filter_field": "FBillNo"}}}
    mod.load_adapter = lambda _: adapter
    captured = {}

    def fake_http(method, url, headers, body=None, timeout=60):
        captured["url"] = url
        return 200, {}, "[]"

    mod.http = fake_http
    mod.make_headers = lambda a: {}
    mod.session_ok = lambda a, h, b: (True, "ok")
    out = tmp_path / "data.json"
    sys.argv = ["fetch.py", "--adapter", "x", "--object", "SAL_SaleOrder",
                "--out", str(out), "--filter-confirmed", "--base-url", "http://real.example.com:8081"]
    mod.main()
    assert captured["url"] == "http://real.example.com:8081/api"


def test_session_ok_reports_403_clearly(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "adapters" / "source" / "common.py"
    spec = importlib.util.spec_from_file_location("common_probe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "http", lambda *a, **k: (403, {}, ""))

    ok, detail = mod.session_ok({
        "session_check": {"probe": {"form_id": "SAL_SaleOrder", "fields": ["FBillNo"]}}
    }, {}, "http://x")
    assert ok is False
    assert "HTTP 403" in detail
    assert "重新粘贴取数 cURL" in detail


def test_personal_agent_ask_one_success(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "personal_agent_api.py"
    spec = importlib.util.spec_from_file_location("personal_agent_api_probe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeToken:
        def get(self, force=False):
            return "token"

    responses = []

    def fake_http_json(method, url, headers, body=None, timeout=40):
        responses.append((method, url, body))
        if url.endswith("/oauth/token"):
            return {"code": "ok", "data": {"access_token": "token", "expires_in": 900}}
        if url.endswith("/conversations"):
            return {"code": "ok", "data": {"id": "conv1"}}
        if url.endswith("/runs"):
            return {"code": "ok", "data": {"id": "run1"}}
        if "/runs/run1" in url:
            return {"code": "ok", "data": {"status": "succeeded", "awaiting": None,
                                           "conversation_id": "conv1",
                                           "result": {"answer": "正式 API 答案"}}}
        raise AssertionError(url)

    monkeypatch.setattr(mod, "http_json", fake_http_json)
    answer, meta = mod.ask_one({"base_url": "https://onto.example", "poll_interval": 1},
                               "erp-query", "问题", "Q1", FakeToken())
    assert answer == "正式 API 答案"
    assert meta["status"] == "succeeded"
    assert any(u.endswith("/conversations/run1") is False for _, u, _ in responses)


def test_personal_agent_awaiting_not_auto_confirmed(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "personal_agent_api.py"
    spec = importlib.util.spec_from_file_location("personal_agent_api_probe2", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeToken:
        def get(self, force=False):
            return "token"

    def fake_http_json(method, url, headers, body=None, timeout=40):
        if url.endswith("/conversations"):
            return {"code": "ok", "data": {"id": "conv1"}}
        if url.endswith("/runs"):
            return {"code": "ok", "data": {"id": "run1"}}
        if "/runs/run1" in url:
            return {"code": "ok", "data": {"status": "succeeded", "awaiting": "confirmation",
                                           "result": {"answer": "预览"}}}
        raise AssertionError(url)

    monkeypatch.setattr(mod, "http_json", fake_http_json)
    try:
        mod.ask_one({"base_url": "https://onto.example"}, "erp-query", "问题", "Q1", FakeToken())
    except mod.ApiError as e:
        assert e.code == "AWAITING_CONFIRMATION"
    else:
        raise AssertionError("awaiting 应抛错，不能自动确认")


def test_personal_agent_token_cache_keyed_by_subject_token(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "personal_agent_api.py"
    spec = importlib.util.spec_from_file_location("personal_agent_api_token_probe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setenv("PA_CLIENT_ID", "id")
    monkeypatch.setenv("PA_CLIENT_SECRET", "secret")
    monkeypatch.setenv("PA_SUBJECT_TOKEN", "token-a")
    calls = []

    def fake_http_json(method, url, headers, body=None, timeout=40):
        calls.append(body["subject_token"])
        return {"code": "ok", "data": {"access_token": "delegated", "expires_in": 900}}

    monkeypatch.setattr(mod, "http_json", fake_http_json)
    provider = mod.TokenProvider({"principal_ref": "qa", "base_url": "https://x"})
    assert provider.get() == "delegated"
    assert provider.get() == "delegated"
    assert calls == ["token-a"]

    monkeypatch.setenv("PA_SUBJECT_TOKEN", "token-b")
    assert provider.get() == "delegated"
    assert calls == ["token-a", "token-b"]


def test_personal_agent_retries_token_error_on_post(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "personal_agent_api.py"
    spec = importlib.util.spec_from_file_location("personal_agent_api_post_retry", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeToken:
        def __init__(self):
            self.value = "old"

        def get(self, force=False):
            if force:
                self.value = "new"
            return self.value

    provider = FakeToken()
    seen = []

    def fake_http_json(method, url, headers, body=None, timeout=40):
        seen.append((method, url, headers.get("Authorization")))
        if method == "POST" and url.endswith("/conversations") and headers.get("Authorization") == "Bearer old":
            raise mod.ApiError("token revoked", code="TOKEN_REVOKED", status=401)
        if url.endswith("/conversations"):
            return {"code": "ok", "data": {"id": "conv1"}}
        if url.endswith("/runs"):
            return {"code": "ok", "data": {"id": "run1"}}
        if "/runs/run1" in url:
            return {"code": "ok", "data": {"status": "succeeded", "awaiting": None,
                                           "result": {"answer": "ok"}}}
        raise AssertionError(url)

    monkeypatch.setattr(mod, "http_json", fake_http_json)
    answer, _ = mod.ask_one({"base_url": "https://onto.example"}, "erp-query", "问题", "Q1", provider)
    assert answer == "ok"
    assert ("POST", "https://onto.example/api/v1/app/conversations", "Bearer new") in seen


def test_personal_agent_scenario_refs_by_assistant(monkeypatch):
    import importlib.util

    path = ROOT / "scripts" / "personal_agent_api.py"
    spec = importlib.util.spec_from_file_location("personal_agent_api_scenario", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeToken:
        def get(self, force=False):
            return "token"

    bodies = []

    def fake_http_json(method, url, headers, body=None, timeout=40):
        if body is not None:
            bodies.append(dict(body))
        if url.endswith("/conversations"):
            return {"code": "ok", "data": {"id": "conv1"}}
        if url.endswith("/runs"):
            return {"code": "ok", "data": {"id": "run1"}}
        if "/runs/run1" in url:
            return {"code": "ok", "data": {"status": "succeeded", "awaiting": None,
                                           "result": {"answer": "ok"}}}
        raise AssertionError(url)

    monkeypatch.setattr(mod, "http_json", fake_http_json)
    cfg = {"base_url": "https://onto.example",
           "scenario_refs": ["global.scene"],
           "scenario_refs_by_assistant": {"erp-query": ["erp.scene"]}}
    mod.ask_one(cfg, "erp-query", "问题", "Q1", FakeToken())
    assert bodies[0]["scenario_refs"] == ["erp.scene"]
    assert bodies[1]["scenario_refs"] == ["erp.scene"]
