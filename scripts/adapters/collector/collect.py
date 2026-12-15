# -*- coding: utf-8 -*-
"""内置 HTTP/SSE 采集器：逐题创建会话、发送消息、读取回答并写入进度文件。

由 run_collect.py 调用，命令行接口保持与原 skill 版一致：
  python collect.py --questions questions.json --config config.json [--failed]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def http(method, url, headers, body, timeout=40):
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def resolve_stream(url, base=""):
    value = str(url or "")
    if value.startswith("http://") or value.startswith("https://"):
        return value

    base = str(base or os.environ.get("QA_STREAM_ORIGIN") or "").rstrip("/")
    if not base:
        raise ValueError("SSE streamUrl 是相对路径，但配置里没有 base_url")

    # 站点返回的 streamUrl 以 / 开头时，是相对站点根路径，不是相对 API base。
    # 例如 /api/v1/workspace/runs/<id>/stream 不应拼成 base_url + 同名前缀。
    if value.startswith("/"):
        parts = urllib.parse.urlsplit(base)
        origin = "%s://%s" % (parts.scheme, parts.netloc) if parts.scheme and parts.netloc else base
        return urllib.parse.urljoin(origin + "/", value.lstrip("/"))

    return urllib.parse.urljoin(base + "/", value.lstrip("/"))


def read_sse(url, headers, timeout=240, on_event=None):
    """逐行读取 SSE，遇到 message.done / message.error 后结束。"""
    req = urllib.request.Request(url, headers=headers or {})
    delta, err, err_code = "", None, None
    events = {}
    current = None
    error_pending = False
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("event:"):
                current = line[6:].strip()
                events[current] = events.get(current, 0) + 1
                if current in ("message.error", "error"):
                    error_pending = True
                if on_event:
                    on_event(current)
            elif line.startswith("data:"):
                segment = line[5:].strip()
                if segment.startswith("{"):
                    try:
                        obj = json.loads(segment)
                        if isinstance(obj.get("delta"), str):
                            delta += obj["delta"]
                        elif isinstance(obj.get("data"), dict) and isinstance(obj["data"].get("delta"), str):
                            delta += obj["data"]["delta"]
                        kind = obj.get("type") or current
                        if kind in ("message.error", "error") or (
                                "code" in obj and obj.get("code") not in (None, "200")):
                            err_code = obj.get("code")
                            err = obj.get("message") or obj.get("error") or err_code or "message.error"
                    except Exception:
                        pass
            if "message.done" in events:
                break
            if error_pending and (err_code or err or "data:" in line):
                break
    return delta, err, err_code, events


def ask_one(base, ref, headers, question, sse_headers=None):
    session_resp = http(
        "POST", base + "/sessions", headers,
        json.dumps({"assistantRef": ref}))
    session = json.loads(session_resp[1])
    sid = session["data"]["id"]
    msg_resp = http(
        "POST", base + "/sessions/%s/messages" % sid, headers,
        json.dumps({"prompt": question, "referenceReportIds": [], "assistantRef": ref},
                   ensure_ascii=False))
    data = json.loads(msg_resp[1])["data"]
    stream_url = resolve_stream(data["streamUrl"], base)
    stream_headers = {"accept": "text/event-stream"}
    for key in ("Cookie", "User-Agent"):
        if headers.get(key):
            stream_headers[key] = headers[key]
    if sse_headers:
        stream_headers.update(sse_headers)
    answer, err, err_code, _ = read_sse(stream_url, stream_headers)
    if err:
        return None, err, err_code
    if not answer.strip():
        return None, "empty answer", None
    return answer, None, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--failed", action="store_true", help="只跑未完成/失败的题")
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as fh:
        cfg = json.load(fh)
    with open(args.questions, encoding="utf-8") as fh:
        questions = json.load(fh)

    base = str(cfg.get("base_url") or "").rstrip("/")
    ref = str(cfg.get("assistant_ref") or "")
    if not base or not ref:
        raise SystemExit("collect 配置缺少 base_url 或 assistant_ref")
    gap = int(cfg.get("gap_seconds", 15) or 15)
    fail_limit = int(cfg.get("fail_limit", 3) or 3)
    progress_path = (cfg.get("outputs") or {}).get("progress")
    if not progress_path:
        raise SystemExit("collect 配置缺少 outputs.progress")

    progress = {}
    if os.path.exists(progress_path):
        with open(progress_path, encoding="utf-8") as fh:
            progress = json.load(fh) or {}

    headers = {
        "Content-Type": "application/json",
        "accept": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0",
    }
    auth_env = str(cfg.get("auth_env") or "QA_COOKIE")
    cookie = os.environ.get(auth_env) or os.environ.get("QA_COOKIE")
    if cookie:
        headers["Cookie"] = cookie

    def done(qid):
        return qid in progress and bool(progress[qid].get("answer"))

    targets = [item for item in questions if not done(item.get("qid"))]
    print("待跑 %d 题" % len(targets), flush=True)

    consecutive = 0
    for item in targets:
        qid, question = item.get("qid"), item.get("prompt")
        started = time.time()
        try:
            answer, err, err_code = ask_one(base, ref, headers, question)
        except Exception as e:
            answer, err, err_code = None, str(e), None
        elapsed = round(time.time() - started, 1)
        if err:
            consecutive += 1
            progress[qid] = {"q": question, "answer": None, "err": err,
                             "err_code": err_code, "elapsed": elapsed}
            print("%s FAIL(%d)%s: %s" % (
                qid, consecutive, (" [%s]" % err_code) if err_code else "", str(err)[:70]),
                flush=True)
        else:
            consecutive = 0
            progress[qid] = {"q": question, "answer": answer, "err": None,
                             "err_code": None, "elapsed": elapsed}
            print("%s OK %d字 %ss" % (qid, len(answer), elapsed), flush=True)
        with open(progress_path, "w", encoding="utf-8") as fh:
            json.dump(progress, fh, ensure_ascii=False, indent=1)
        if err_code == "BUDGET_EXCEEDED":
            print("账号运行额度已用尽（BUDGET_EXCEEDED），立即停止本轮。", flush=True)
            sys.exit(4)
        if consecutive >= fail_limit:
            print("连续失败 %d 次，退出本轮。" % consecutive, flush=True)
            sys.exit(3)
        if gap:
            time.sleep(gap)
    print("本轮完成", flush=True)


if __name__ == "__main__":
    main()
