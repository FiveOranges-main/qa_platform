# -*- coding: utf-8 -*-
"""内置取数公共模块：HTTP、会话自检、错误识别、适配器加载。凭证只走环境变量。"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request


def load_adapter(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def get_cookie(adapter):
    env = adapter.get("auth_env")
    value = os.environ.get(env) if env else None
    if not value:
        raise RuntimeError("凭证环境变量 %s 未设置" % (env or "<未配置>"))
    return value


def http(method, url, headers, body=None, timeout=60):
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def detect_error(text, adapter):
    """返回 (err, code, action)。"""
    markers = (adapter.get("session_check") or {}).get("fail_markers") or []
    for marker in markers:
        if marker and str(marker) in text:
            code = "BUDGET_EXCEEDED" if "预算" in marker or "BUDGET" in marker else (
                "UPSTREAM_UNAVAILABLE" if "频繁" in marker or "UPSTREAM" in marker else "SESSION_INVALID")
            return marker, code, "stop"
    for token in ('"ResponseStatus"', '"ErrorCode": 500', "列名", "字段不存在",
                  'IsSuccess":false', 'IsSuccess": false'):
        if token.lower() in text.lower() and ("错误" in text or "Error" in text or "列名" in text):
            return "服务端错误响应", "API_ERROR", "stop"
    try:
        obj = json.loads(text)
        if isinstance(obj, list) and obj and isinstance(obj[0], list) and obj[0]:
            first = obj[0][0]
            if isinstance(first, dict) and "Result" in first:
                errors = ((first["Result"] or {}).get("ResponseStatus") or {}).get("Errors") or []
                if errors:
                    return errors[0].get("Message", "API error"), "API_ERROR", "stop"
        code = obj.get("code") or (obj.get("error") or {}).get("code") if isinstance(obj, dict) else None
        if code:
            action = ((adapter.get("response") or {}).get("error_codes") or {}).get(code, "stop")
            return obj.get("message") or str(obj)[:80], code, action
    except Exception:
        pass
    return None, None, None


def session_ok(adapter, headers, base):
    probe = (adapter.get("session_check") or {}).get("probe") or {}
    if not probe:
        return True, "no probe configured, skipped"
    url = str(base or "").rstrip("/") + adapter.get("api_path", "")
    if (adapter.get("response") or {}).get("type") == "sse":
        try:
            sid = json.loads(http("POST", str(base).rstrip("/") + "/sessions", headers,
                                  json.dumps({"assistantRef": probe.get("assistant_ref")}))[2])["data"]["id"]
            data = json.loads(http(
                "POST", str(base).rstrip("/") + "/sessions/%s/messages" % sid, headers,
                json.dumps({"prompt": probe.get("prompt", "你好"), "referenceReportIds": [],
                            "assistantRef": probe.get("assistant_ref")}, ensure_ascii=False))[2])["data"]
            return True, "session %s ok, run %s" % (sid, data.get("runId"))
        except Exception as e:
            return False, "SSE probe failed: %s" % e
    body = {"data": {
        "FormId": probe.get("form_id"),
        "FieldKeys": ",".join(probe.get("fields") or []),
        "FilterString": probe.get("filter", ""),
        "OrderString": "", "TopRowCount": probe.get("limit", 1),
        "StartRow": 0, "Limit": probe.get("limit", 1), "SubSystemId": "",
    }}
    status, headers_out, text = http("POST", url, headers, json.dumps(body))
    err, code, _ = detect_error(text, adapter)
    if err:
        return False, "session check hit %s: %s" % (code, err)
    if status in (401, 403):
        return False, "HTTP %s — 会话或 CSRF 已失效，请在任务里重新粘贴取数 cURL" % status
    if status >= 400:
        return False, "HTTP %s — 取数接口不可用: %s" % (status, text[:160])
    try:
        good = [x for x in json.loads(text) if isinstance(x, list)]
    except Exception:
        good = []
    if (adapter.get("session_check") or {}).get("must_return_nonempty", True) and not good:
        return False, "probe returned EMPTY — 会话或过滤字段口径可能无效"
    return True, "probe ok, %d row(s)" % len(good)


def make_headers(adapter):
    result = dict(adapter.get("headers") or {})
    result["Cookie"] = get_cookie(adapter)
    csrf_env = adapter.get("csrf_env")
    if csrf_env:
        csrf = os.environ.get(csrf_env)
        if not csrf:
            raise RuntimeError("凭证环境变量 %s 未设置" % csrf_env)
        result["CSRF-Token"] = csrf
    return result


def resolve_stream(url, base):
    return url if str(url).startswith("http") else urllib.parse.urljoin(base, url)
