# -*- coding: utf-8 -*-
"""真采集入口：解析 cURL → 生成 task 独立 config/questions → 调 skill 的 collect.py。

凭证只从环境变量读取，配置里只写环境变量名。
用法: python run_collect.py --curl-file <file> --out runs/<task_id>/progress.json --run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from platform_config import adapter_script, env_name, load_config


def parse_curl(text):
    t = re.sub(r"\\\n\s*", " ", text).strip()
    url_m = re.search(r"https?://[^\s'\"]+", t)
    body_m = re.search(
        r"--data(?:-raw)?\s+(?:\"((?:\\.|[^\"\\])*)\"|'((?:[^']|\\')*)'|([^\s]+))",
        t, re.S)
    method_m = re.search(r"-X\s+(\w+)", t)
    method = method_m.group(1) if method_m else ("POST" if body_m else "GET")
    body = None
    if body_m:
        body = body_m.group(1) or body_m.group(2) or body_m.group(3) or ""
        if body_m.group(1):
            body = re.sub(r'\\(["\\])', r"\1", body)
    return {
        "method": method.upper(),
        "url": url_m.group(0) if url_m else None,
        "body": body,
    }


def _find_message_request(raw):
    blocks = [b.strip() for b in re.split(r"\n(?=\s*curl(?:\.exe)?\s)|\n\s*\n", raw) if b.strip()]
    cmds = [parse_curl(b) for b in blocks]
    return next((c for c in cmds if c["url"] and "/messages" in c["url"]
                 and c["method"] == "POST"), None)


def _load_questions(cases_path, questions_path):
    src = questions_path or cases_path
    items = json.loads(Path(src).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = items.get("cases", [])
    return [{"qid": x["qid"], "prompt": x.get("prompt") or x.get("question") or ""} for x in items]


def _pending(questions, progress_path, force):
    if force or not Path(progress_path).exists():
        return questions
    progress = json.loads(Path(progress_path).read_text(encoding="utf-8"))
    return [q for q in questions if not (progress.get(q["qid"]) or {}).get("answer")]


_5XX_RE = re.compile(
    r"(?:HTTP(?:\s+Error)?\s+)?5\d{2}\b|Bad\s+Gateway|Service\s+Unavailable|Gateway\s+Timeout|Internal\s+Server\s+Error",
    re.I)


def _is_5xx_error(err):
    return bool(err and _5XX_RE.search(str(err)))


def _failed_5xx(questions, progress_path):
    if not Path(progress_path).exists():
        return []
    progress = json.loads(Path(progress_path).read_text(encoding="utf-8"))
    return [q for q in questions
            if not (progress.get(q["qid"]) or {}).get("answer")
            and _is_5xx_error((progress.get(q["qid"]) or {}).get("err"))]


def main():
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--curl-file", default="", help="浏览器 cURL 文件；personal_agent_api 模式不需要")
    ap.add_argument("--transport", default="browser_curl",
                    choices=("browser_curl", "personal_agent_api"))
    ap.add_argument("--api-config-json", default="", help="正式 Agent API 配置 JSON")
    ap.add_argument("--out", required=True, help="progress.json 绝对路径或 runs/<task_id>/progress.json")
    ap.add_argument("--cases", default=None, help="cases.json；不传则取 out 同目录")
    ap.add_argument("--questions", default=None, help="自定义 questions.json；优先于 cases.json")
    ap.add_argument("--assistant-ref", default=os.environ.get("QA_ASSISTANT_REF", ""))
    ap.add_argument("--cookie-env", default="QA_COOKIE", help="凭证环境变量名，不写凭证值")
    ap.add_argument("--profile", default="", help="profile 名，仅写入采集配置供追溯")
    ap.add_argument("--gap-seconds", type=int, default=cfg["execution"]["gap_seconds"])
    ap.add_argument("--fail-limit", type=int, default=cfg["execution"]["fail_limit"])
    ap.add_argument("--probe-interval", type=int, default=cfg["execution"]["probe_interval"])
    ap.add_argument("--run", action="store_true", help="真正采集；不加则只生成配置")
    ap.add_argument("--failed", action="store_true", help="语义同默认：只补未完成题")
    ap.add_argument("--force", action="store_true", help="忽略 progress，强制全量重跑")
    a = ap.parse_args()

    out_path = Path(a.out).resolve()
    run_dir = out_path.parent
    run_dir.mkdir(parents=True, exist_ok=True)
    cases_path = Path(a.cases) if a.cases else run_dir / "cases.json"
    all_questions = _load_questions(cases_path, a.questions)
    targets = _pending(all_questions, out_path, a.force)
    target_path = run_dir / ("questions_targets.json" if (a.failed or not a.force) else "questions_full.json")
    target_path.write_text(json.dumps(targets, ensure_ascii=False, indent=1), encoding="utf-8")

    # 采集已完成时直接进入判读，不再要求 Cookie / cURL。
    if a.run and not targets:
        print("没有待采集题目，跳过采集阶段")
        return

    cookie = ""
    cookie_env = env_name(a.cookie_env, "QA_COOKIE")
    api_cfg = {}
    if a.api_config_json:
        try:
            api_cfg = json.loads(a.api_config_json)
        except ValueError as e:
            raise SystemExit("正式 API 配置 JSON 无效: %s" % e)
        if not isinstance(api_cfg, dict):
            raise SystemExit("正式 API 配置必须是对象")

    if a.transport == "personal_agent_api":
        ref = a.assistant_ref or str(api_cfg.get("assistant_ref") or "")
        if not ref:
            raise SystemExit("正式 API 模式缺少 assistant_ref")
        collect_cfg = {
            "profile": a.profile,
            "transport": a.transport,
            "assistant_ref": ref,
            "gap_seconds": a.gap_seconds,
            "fail_limit": a.fail_limit,
            "probe_interval": a.probe_interval,
            "outputs": {"progress": str(out_path)},
            "api": api_cfg,
        }
        print("transport = personal_agent_api")
        print("assistantRef =", ref)
    else:
        cookie = os.environ.get(cookie_env)
        if not cookie:
            raise SystemExit("环境变量 %s 未设置，不能跑真采集" % cookie_env)
        raw = Path(a.curl_file).read_text(encoding="utf-8")
        msg = _find_message_request(raw)
        if not msg:
            raise SystemExit("cURL 缺发消息请求（POST .../sessions/{id}/messages）")
        base = msg["url"].split("/sessions")[0]
        ref = a.assistant_ref
        if not ref and msg["body"]:
            m = re.search(r'"assistantRef"\s*:\s*"([^"]+)"', msg["body"])
            ref = m.group(1) if m else ""
        if not ref:
            raise SystemExit("未能从 cURL 解析 assistantRef，请显式传 --assistant-ref")
        collect_cfg = {
            "profile": a.profile,
            "transport": a.transport,
            "base_url": base,
            "assistant_ref": ref,
            "gap_seconds": a.gap_seconds,
            "fail_limit": a.fail_limit,
            "probe_interval": a.probe_interval,
            "outputs": {"progress": str(out_path)},
            "auth_env": cookie_env,
        }
        print("base_url =", base)
        print("assistantRef =", ref)

    cfg_path = run_dir / "collect_config.json"
    cfg_path.write_text(json.dumps(collect_cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print("待跑 %d / %d 题 -> %s" % (len(targets), len(all_questions), target_path))
    print("配置写入", cfg_path)

    if not a.run:
        print("\n配置已生成。正式采集请加 --run；接入探测请用 skill 的 probe_api.py。")
        return

    child_env = os.environ.copy()
    if cookie:
        child_env["QA_COOKIE"] = cookie
    child_env["PYTHONIOENCODING"] = "utf-8"
    collector_name = ("personal_agent.py" if a.transport == "personal_agent_api" else "collect.py")
    cmd = [sys.executable, adapter_script(collector_name, "collector"),
           "--questions", str(target_path.resolve()), "--config", str(cfg_path)]
    if a.failed:
        cmd.append("--failed")
    print("\n[批量采集] 调 collect.py ...")
    rc = subprocess.call(cmd, env=child_env)
    if rc != 0:
        sys.exit(rc)

    # 5xx 多为网关临时错误：只重试仍失败且错误码为 5xx 的题，不重跑已成功题。
    try:
        retry_limit = max(0, int(os.environ.get("QA_5XX_RETRY_LIMIT", "2")))
    except ValueError:
        retry_limit = 2
    try:
        retry_delay = max(0.0, float(os.environ.get("QA_5XX_RETRY_DELAY", "3")))
    except ValueError:
        retry_delay = 3.0

    for attempt in range(1, retry_limit + 1):
        failed = _failed_5xx(targets, out_path)
        if not failed:
            break
        qids = ", ".join(str(q["qid"]) for q in failed)
        print("\n[5xx即时重试] 第 %d 轮，失败 %d 题：%s" % (attempt, len(failed), qids))
        retry_path = run_dir / "questions_5xx_retry.json"
        retry_path.write_text(json.dumps(failed, ensure_ascii=False, indent=1), encoding="utf-8")
        retry_cmd = [sys.executable, adapter_script(collector_name, "collector"),
                     "--questions", str(retry_path.resolve()), "--config", str(cfg_path)]
        if a.failed:
            retry_cmd.append("--failed")
        if retry_delay:
            time.sleep(retry_delay)
        rrc = subprocess.call(retry_cmd, env=child_env)
        if rrc in (3, 4):
            sys.exit(rrc)
        if rrc != 0:
            print("[5xx即时重试] 子进程异常退出 exit=%s，停止重试" % rrc)
            break
        targets = failed
    sys.exit(0)


if __name__ == "__main__":
    main()
