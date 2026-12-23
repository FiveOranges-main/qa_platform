# -*- coding: utf-8 -*-
"""OntoEngine 正式 Agent API 公共客户端。

配置全部来自本地 config/platform.json 与环境变量，不进入前端 Agent 表单。
Agent 列表实时从 GET /api/v1/app/assistants 获取，不做缓存兜底。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from platform_config import load_config


class ApiError(RuntimeError):
    def __init__(self, message, code=None, status=None, retryable=False):
        super().__init__(message)
        self.code = code or ""
        self.status = status
        self.retryable = retryable


def api_config():
    return dict(load_config().get("openapi") or {})


def http_json(method, url, headers, body=None, timeout=40):
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        status = e.code
    except urllib.error.URLError as e:
        raise ApiError(str(e), code="NETWORK_ERROR", retryable=True)

    try:
        obj = json.loads(text) if text else {}
    except ValueError:
        obj = {}
    code = obj.get("code") if isinstance(obj, dict) else None
    message = obj.get("message") if isinstance(obj, dict) else None
    if status >= 400 or (code not in (None, "ok", 0)):
        raise ApiError(message or str(obj)[:200] or "HTTP %s" % status,
                       code=code, status=status,
                       retryable=status in (429, 500, 502, 503, 504))
    return obj


def _env(name, required=True):
    value = os.environ.get(str(name or ""), "")
    if required and not value:
        raise ApiError("环境变量 %s 未设置" % (name or "<未配置>"), code="CONFIG_MISSING")
    return value


class TokenProvider:
    def __init__(self, cfg=None):
        self.cfg = cfg or api_config()
        self.token = ""
        self.token_key = ""
        self.expires_at = 0.0

    def get(self, force=False):
        cfg = self.cfg
        principal_ref = str(cfg.get("principal_ref") or "").strip()
        subject_token = _env(cfg.get("subject_token_env") or "PA_SUBJECT_TOKEN")
        token_key = hashlib.sha256(
            ("%s|%s" % (principal_ref, subject_token)).encode("utf-8")).hexdigest()
        if (not force and self.token and self.token_key == token_key
                and time.time() < self.expires_at - 30):
            return self.token
        if not cfg.get("base_url") or not principal_ref:
            raise ApiError("本地正式 API 配置缺少 base_url 或 principal_ref", code="CONFIG_MISSING")
        body = {
            "grant_type": "app_attested",
            "client_id": _env(cfg.get("client_id_env") or "PA_CLIENT_ID"),
            "client_secret": _env(cfg.get("client_secret_env") or "PA_CLIENT_SECRET"),
            "principal_ref": principal_ref,
            "subject_token": subject_token,
            "subject_token_expires_in": int(cfg.get("subject_token_expires_in") or 1800),
        }
        if cfg.get("identity_issuer") and cfg.get("identity_subject"):
            body["identity_issuer"] = cfg["identity_issuer"]
            body["identity_subject"] = cfg["identity_subject"]
        obj = http_json("POST", str(cfg["base_url"]).rstrip("/") + "/api/v1/app/oauth/token",
                        {"Content-Type": "application/json"}, body)
        data = obj.get("data") or {}
        token = data.get("access_token") or data.get("delegated_token") or ""
        if not token:
            raise ApiError("换签响应缺少 access_token", code="TOKEN_MISSING")
        self.token = token
        self.token_key = token_key
        self.expires_at = time.time() + int(data.get("expires_in") or 840)
        return token


def _bearer(token, idempotency_key=None):
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = str(idempotency_key)[:255]
    return headers


def discover_agents(cfg=None):
    """实时获取 Agent 列表；失败直接抛错，不缓存、不回退。"""
    cfg = cfg or api_config()
    provider = TokenProvider(cfg)
    token = provider.get()
    base = str(cfg.get("base_url") or "").rstrip("/")
    try:
        obj = http_json("GET", base + "/api/v1/app/assistants", _bearer(token), timeout=30)
    except ApiError as e:
        if e.code in ("TOKEN_REVOKED", "MEMBERSHIP_STALE", "AUTH_REQUIRED", "SUBJECT_CREDENTIAL_EXPIRED"):
            token = provider.get(force=True)
            obj = http_json("GET", base + "/api/v1/app/assistants", _bearer(token), timeout=30)
        else:
            raise
    recommended = cfg.get("recommended_sets") or {}
    out = []
    for a in ((obj.get("data") or {}).get("list") or []):
        ref = str(a.get("assistant_ref") or "").strip()
        if not ref:
            continue
        out.append({
            "assistant_ref": ref,
            "display_name": a.get("display_name") or ref,
            "description": a.get("description") or "",
            "scenarios": a.get("scenarios") or [],
            "scenario_cards": a.get("scenario_cards") or [],
            "suggested_sets": list(recommended.get(ref) or []),
        })
    return out


def _idempotency_key(cfg, assistant_ref, qid, question, kind):
    seed = "%s|%s|%s|%s|%s" % (cfg.get("request_key") or "", assistant_ref, qid, question, kind)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


_TOKEN_ERRORS = ("TOKEN_REVOKED", "MEMBERSHIP_STALE", "AUTH_REQUIRED", "SUBJECT_CREDENTIAL_EXPIRED")


def _scenario_refs(cfg, assistant_ref):
    by_ref = cfg.get("scenario_refs_by_assistant") or {}
    refs = by_ref.get(assistant_ref)
    if refs is None:
        refs = cfg.get("scenario_refs")
    return refs if isinstance(refs, list) and refs else None


def _post_with_token_retry(method, url, token, provider, body, idempotency_key):
    try:
        return http_json(method, url, _bearer(token, idempotency_key), body)
    except ApiError as e:
        if e.code not in _TOKEN_ERRORS:
            raise
        token = provider.get(force=True)
        return http_json(method, url, _bearer(token, idempotency_key), body)


def ask_one(cfg, assistant_ref, question, qid, provider=None):
    """对一个 Agent 提交一次 run，并返回最终答案。"""
    cfg = cfg or api_config()
    provider = provider or TokenProvider(cfg)
    token = provider.get()
    base = str(cfg.get("base_url") or "").rstrip("/")
    if not base or not assistant_ref:
        raise ApiError("正式 API 配置缺少 base_url 或 assistant_ref", code="CONFIG_MISSING")

    conv_body = {"assistant_ref": assistant_ref}
    if cfg.get("conversation_title_template"):
        conv_body["title"] = str(cfg["conversation_title_template"]).replace(
            "{{qid}}", str(qid)).replace("{{assistant_ref}}", str(assistant_ref))
    scenario_refs = _scenario_refs(cfg, assistant_ref)
    if scenario_refs:
        conv_body["scenario_refs"] = scenario_refs

    conv = _post_with_token_retry(
        "POST", base + "/api/v1/app/conversations", token, provider, conv_body,
        _idempotency_key(cfg, assistant_ref, qid, question, "conversation"))["data"]
    conversation_id = conv.get("id")
    if not conversation_id:
        raise ApiError("创建会话响应缺少 id", code="CONVERSATION_MISSING")

    run_body = {"message": question, "assistant_ref": assistant_ref}
    if scenario_refs:
        run_body["scenario_refs"] = scenario_refs
    if cfg.get("citation_delivery"):
        run_body["citation_delivery"] = cfg["citation_delivery"]
    if cfg.get("root_task_ref"):
        run_body["root_task_ref"] = str(cfg["root_task_ref"])
    run = _post_with_token_retry(
        "POST", base + "/api/v1/app/conversations/%s/runs" % conversation_id,
        token, provider, run_body,
        _idempotency_key(cfg, assistant_ref, qid, question, "run"))["data"]
    run_id = run.get("id")
    if not run_id:
        raise ApiError("提交 run 响应缺少 id", code="RUN_MISSING")

    interval = max(1, int(cfg.get("poll_interval") or 2))
    deadline = time.time() + max(30, int(cfg.get("poll_timeout") or 600))
    last = {}
    while time.time() < deadline:
        try:
            obj = http_json("GET", base + "/api/v1/app/runs/%s" % run_id,
                            _bearer(token), timeout=30)
        except ApiError as e:
            if e.code in _TOKEN_ERRORS:
                token = provider.get(force=True)
                continue
            raise
        last = obj.get("data") or {}
        if last.get("status") in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(interval)
    else:
        raise ApiError("run 轮询超时", code="RUN_TIMEOUT")

    status = last.get("status")
    if status == "failed":
        err = last.get("error") or {}
        code = err.get("code") or "RUN_FAILED"
        raise ApiError(err.get("message") or code, code=code)
    if status == "cancelled":
        raise ApiError("run 已取消", code="RUN_CANCELLED")
    awaiting = last.get("awaiting")
    if awaiting:
        raise ApiError("run 需要人工处理: %s" % awaiting,
                       code="AWAITING_" + str(awaiting).upper())
    answer = ((last.get("result") or {}).get("answer") or "")
    if not answer:
        raise ApiError("run 成功但 result.answer 为空", code="EMPTY_ANSWER")
    meta = dict(last)
    meta["conversation_id"] = conversation_id
    return answer, meta
