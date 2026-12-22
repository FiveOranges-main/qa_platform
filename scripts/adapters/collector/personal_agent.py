# -*- coding: utf-8 -*-
"""正式 Agent API 采集器：按用例 assistant_ref 调用不同 Agent。

配置来自本地 platform config；命令行兼容 collect.py。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from personal_agent_api import ApiError, TokenProvider, api_config, ask_one


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--failed", action="store_true")
    args = parser.parse_args()

    cfg = json.load(open(args.config, encoding="utf-8"))
    questions = json.load(open(args.questions, encoding="utf-8"))
    api_cfg = api_config()
    progress_path = (cfg.get("outputs") or {}).get("progress")
    if not progress_path:
        raise SystemExit("collect 配置缺少 outputs.progress")
    progress = json.load(open(progress_path, encoding="utf-8")) if os.path.exists(progress_path) else {}

    def done(qid):
        return qid in progress and bool(progress[qid].get("answer"))

    targets = [q for q in questions if not done(q.get("qid"))]
    print("正式 API 待跑 %d 题" % len(targets), flush=True)
    gap = int(cfg.get("gap_seconds", 15) or 15)
    fail_limit = int(cfg.get("fail_limit", 3) or 3)
    provider = TokenProvider(api_cfg)
    consecutive = 0
    for item in targets:
        qid, question = item.get("qid"), item.get("prompt") or ""
        assistant_ref = str(item.get("assistant_ref") or cfg.get("assistant_ref") or "").strip()
        started = time.time()
        try:
            if not assistant_ref:
                raise ApiError("用例缺少 assistant_ref", code="ASSISTANT_MISSING")
            answer, meta = ask_one(api_cfg, assistant_ref, question, qid, provider)
        except ApiError as e:
            answer, err, err_code = None, str(e), e.code
            consecutive += 1
            progress[qid] = {"q": question, "answer": None, "err": err,
                             "err_code": err_code,
                             "elapsed": round(time.time() - started, 1),
                             "assistant_ref": assistant_ref,
                             "api_status": getattr(e, "status", None)}
        except Exception as e:
            answer, err, err_code = None, str(e), None
            consecutive += 1
            progress[qid] = {"q": question, "answer": None, "err": err,
                             "err_code": err_code,
                             "elapsed": round(time.time() - started, 1),
                             "assistant_ref": assistant_ref}
        else:
            consecutive = 0
            progress[qid] = {
                "q": question, "answer": answer, "err": None, "err_code": None,
                "elapsed": round(time.time() - started, 1),
                "assistant_ref": assistant_ref,
                "conversation_id": meta.get("conversation_id") or "",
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
