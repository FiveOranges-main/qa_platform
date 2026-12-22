# -*- coding: utf-8 -*-
"""正式 Agent API 采集器：OAuth 换签 → conversation → run → 轮询结果。

配置里只写环境变量名，不写 client_secret / subject_token 明文。
命令行兼容 collect.py：python personal_agent.py --questions q.json --config c.json [--failed]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request


class ApiError(RuntimeError):
    def __init__(self, message, code=None, status=None, retryable=False):
        super().__init__(message)
        self.code = code or ""
        self.status = status
        self.retryable = retryable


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
    def __init__(self, cfg):
        self.cfg = cfg
        self.token = ""
        self.token_key = ""
        self.expires_at = 0.0

    def get(self, force=False):
        api = self.cfg
        principal_ref = api.get("principal_ref") or ""
        subject_token = _env(api.get("subject_token_env") or "PA_SUBJECT_TOKEN")
        token_key = hashlib.sha256(("%s|%s" % (principal_ref, subject_token)).encode("utf-8")).hexdigest()
        if (not force and self.token and self.token_key == token_key
                and time.time() < self.expires_at - 30):
            return self.token
        body = {
            "grant_type": "app_attested",
            "client_id": _env(api.get("client_id_env") or "PA_CLIENT_ID"),
            "client_secret": _env(api.get("client_secret_env") or "PA_CLIENT_SECRET"),
            "principal_ref": principal_ref,
            "subject_token": subject_token,
            "subject_token_expires_in": int(api.get("subject_token_expires_in") or 1800),
        }
        if not body["principal_ref"]:
            raise ApiError("正式 API 配置缺少 principal_ref", code="CONFIG_MISSING")
        if api.get("identity_issuer") and api.get("identity_subject"):
            body["identity_issuer"] = api["identity_issuer"]
            body["identity_subject"] = api["identity_subject"]
        base = str(api.get("base_url") or "").rstrip("/")
        obj = http_json("POST", base + "/api/v1/app/oauth/token",
                        {"Content-Type": "application/json"}, body)
        data = obj.get("data") or {}
        self.token = data.get("access_token") or data.get("delegated_token") or ""
        self.token_key = token_key
        if not self.token:
            raise ApiError("换签响应缺少 access_token", code="TOKEN_MISSING")
        ttl = int(data.get("expires_in") or api.get("delegated_token_ttl") or 840)
        self.expires_at = time.time() + ttl
        return self.token


def _headers(token, idempotency_key=None):
    out = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if idempotency_key:
        out["Idempotency-Key"] = str(idempotency_key)[:255]
    return out


def _idempotency_key(cfg, qid, question, kind):
    seed = "%s|%s|%s|%s" % (cfg.get("run_key") or "", qid, question, kind)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def ask_one(cfg, ref, question, qid, token_provider):
    base = str(cfg.get("base_url") or "").rstrip("/")
    if not base:
        raise ApiError("正式 API 配置缺少 base_url", code="CONFIG_MISSING")
    if not ref:
        raise ApiError("正式 API 配置缺少 assistant_ref", code="CONFIG_MISSING")
    token = token_provider.get()
    conv_body = {"assistant_ref": ref}
    if cfg.get("conversation_title_template"):
        conv_body["title"] = str(cfg["conversation_title_template"]).replace("{{qid}}", str(qid))
    scenario_refs = cfg.get("scenario_refs")
    if isinstance(scenario_refs, list) and scenario_refs:
        conv_body["scenario_refs"] = scenario_refs
    conv = http_json("POST", base + "/api/v1/app/conversations",
                     _headers(token, _idempotency_key(cfg, qid, question, "conversation")),
                     conv_body)["data"]
    conversation_id = conv.get("id")
    if not conversation_id:
        raise ApiError("创建会话响应缺少 id", code="CONVERSATION_MISSING")

    run_body = {"message": question, "assistant_ref": ref}
    if isinstance(scenario_refs, list) and scenario_refs:
        run_body["scenario_refs"] = scenario_refs
    if cfg.get("citation_delivery"):
        run_body["citation_delivery"] = cfg["citation_delivery"]
    if cfg.get("root_task_ref"):
        run_body["root_task_ref"] = str(cfg["root_task_ref"])
    run = http_json("POST", base + "/api/v1/app/conversations/%s/runs" % conversation_id,
                    _headers(token, _idempotency_key(cfg, qid, question, "run")),
                    run_body)["data"]
    run_id = run.get("id")
    if not run_id:
        raise ApiError("提交 run 响应缺少 id", code="RUN_MISSING")

    interval = max(1, int(cfg.get("poll_interval") or 2))
    timeout = max(30, int(cfg.get("poll_timeout") or 600))
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        try:
            obj = http_json("GET", base + "/api/v1/app/runs/%s" % run_id,
                            _headers(token), timeout=30)
        except ApiError as e:
            if e.code in ("TOKEN_REVOKED", "MEMBERSHIP_STALE", "SUBJECT_CREDENTIAL_EXPIRED", "AUTH_REQUIRED"):
                token = token_provider.get(force=True)
                continue
            raise
        last = obj.get("data") or {}
        status = last.get("status")
        if status in ("succeeded", "failed", "cancelled"):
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
        raise ApiError("run 需要人工处理: %s" % awaiting, code="AWAITING_" + str(awaiting).upper())
    result = last.get("result") or {}
    answer = result.get("answer")
    if not answer:
        raise ApiError("run 成功但 result.answer 为空", code="EMPTY_ANSWER")
    return answer, last


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--failed", action="store_true")
    args = parser.parse_args()

    cfg = json.load(open(args.config, encoding="utf-8"))
    questions = json.load(open(args.questions, encoding="utf-8"))
    api_cfg = cfg.get("api") or cfg
    progress_path = (cfg.get("outputs") or {}).get("progress")
    if not progress_path:
        raise SystemExit("collect 配置缺少 outputs.progress")
    progress = json.load(open(progress_path, encoding="utf-8")) if os.path.exists(progress_path) else {}

    def done(qid):
        return qid in progress and bool(progress[qid].get("answer"))

    targets = [q for q in questions if not done(q.get("qid"))]
    print("正式 API 待跑 %d 题" % len(targets), flush=True)
    ref = str(api_cfg.get("assistant_ref") or cfg.get("assistant_ref") or "")
    gap = int(cfg.get("gap_seconds", 15) or 15)
    fail_limit = int(cfg.get("fail_limit", 3) or 3)
    token_provider = TokenProvider(api_cfg)
    consecutive = 0
    for item in targets:
        qid, question = item.get("qid"), item.get("prompt") or ""
        started = time.time()
        try:
            answer, meta = ask_one(api_cfg, ref, question, qid, token_provider)
        except ApiError as e:
            answer, err, err_code = None, str(e), e.code
            consecutive += 1
            progress[qid] = {"q": question, "answer": None, "err": err,
                             "err_code": err_code, "elapsed": round(time.time() - started, 1),
                             "api_status": getattr(e, "status", None)}
        except Exception as e:
            answer, err, err_code = None, str(e), None
            consecutive += 1
            progress[qid] = {"q": question, "answer": None, "err": err,
                             "err_code": err_code, "elapsed": round(time.time() - started, 1)}
        else:
            consecutive = 0
            progress[qid] = {
                "q": question, "answer": answer, "err": None, "err_code": None,
                "elapsed": round(time.time() - started, 1),
                "conversation_id": (meta.get("conversation_id") or ""),
                "run_id": meta.get("id") or "",
            }
        with open(progress_path, "w", encoding="utf-8") as fh:
            json.dump(progress, fh, ensure_ascii=False, indent=1)
        if err_code == "BUDGET_EXCEEDED":
            sys.exit(4)
        if consecutive >= fail_limit:
            sys.exit(3)
        if gap:
            time.sleep(gap)
    print("正式 API 本轮完成", flush=True)


if __name__ == "__main__":
    main()
