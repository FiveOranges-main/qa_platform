# -*- coding: utf-8 -*-
"""任务编排：状态机、后台队列、异常映射、账号锁、拓展与判定流水线。"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import credential_store
from curl_credentials import extract_credentials
from expand_cases import compute_diff, generate, merge_candidates
from platform_config import (
    adapter_config, adapter_script, load_config, profiles_dir, run_dir,
    skill_asset, skill_script,
)


def adapter_status():
    """启动时检查内置适配器是否齐全。"""
    result = {}
    for kind, filename in (("collector", "collect.py"), ("source", "fetch.py"),
                           ("source", "verify.py"), ("report", "rules.py")):
        path = Path(adapter_script(filename, kind))
        key = "%s/%s" % (kind, filename)
        result[key] = {"path": str(path), "exists": path.exists()}
    return result
from profile_utils import (
    assert_profile, assert_profile_name, freeze_task_profile, load_profile,
    profile_exists, profile_sha256, validate_profile, write_profile,
)
from review_gate import apply_queue, build_queue
from sync_results import _plain, to_html

import platform_store as store


class PipelinePause(RuntimeError):
    pass


class PipelineFail(RuntimeError):
    pass


class PipelineCancelled(RuntimeError):
    pass


class PipelineStale(RuntimeError):
    """旧代次 worker 发现任务已被重跑，应安静退出。"""
    pass


class PipelineManualReview(RuntimeError):
    """自动判读不可用时，保留采集结果并转入人工判读。"""
    pass


ACTIVE_STATES = ("CREATED", "VALIDATING", "EXPANDING", "COLLECTING", "SCORING", "REPORTING")
MANUAL_STATES = ("WAIT_REVIEW", "DONE", "FAILED")

_Q = queue.Queue()
_QUEUED = set()
_RUNNING = set()
_STARTED = False
_WORKER_THREAD = None
_THREAD_LOCK = threading.Lock()
_TASK_GENERATION = {}


def _now_id():
    return "run_" + dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + hashlib.sha1(os.urandom(8)).hexdigest()[:6]


def _write(path, obj):
    """JSON 原子写：避免进程中断时留下半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _enqueue(task_id):
    with _THREAD_LOCK:
        if task_id not in _QUEUED and task_id not in _RUNNING:
            _QUEUED.add(task_id)
            _Q.put(task_id)


def worker_status():
    alive = bool(_WORKER_THREAD and _WORKER_THREAD.is_alive())
    return {"alive": alive, "queued": len(_QUEUED), "running": len(_RUNNING)}


def start_background():
    global _STARTED, _WORKER_THREAD
    if _WORKER_THREAD and _WORKER_THREAD.is_alive():
        return
    _STARTED = True
    try:
        store.cleanup_expired_locks()
    except Exception:
        pass
    try:
        write_profile_index()
    except Exception:
        pass
    # 服务重启恢复：所有非终态任务重新入队，COLLECTING 还要遵守 retry_after。
    try:
        for row in store.list_tasks():
            state = row["state"]
            if state in ACTIVE_STATES:
                if state == "COLLECTING" and (row["retry_after"] or 0) > time.time():
                    continue
                _enqueue(row["task_id"])
    except Exception:
        pass
    _WORKER_THREAD = threading.Thread(target=_loop, name="qa-task-worker", daemon=True)
    _WORKER_THREAD.start()


def _loop():
    while True:
        task_id = None
        try:
            try:
                task_id = _Q.get(timeout=1)
            except queue.Empty:
                task_id = None
            if task_id:
                with _THREAD_LOCK:
                    _RUNNING.add(task_id)
                try:
                    _run_task(task_id)
                except PipelineCancelled:
                    store.event(task_id, "CANCELLED", "cancelled", "任务已取消，停止执行")
                    store.release_lock(task_id)
                except PipelineStale:
                    store.event(task_id, "", "stale_worker",
                                "任务已被重跑，旧 worker 退出，不覆盖新结果")
                except Exception as e:  # 兜底，状态机内部应自行落状态
                    try:
                        store.event(task_id, "FAILED", "unhandled", str(e))
                        store.save_task(task_id, "FAILED", error=str(e))
                    finally:
                        store.release_lock(task_id)
                finally:
                    with _THREAD_LOCK:
                        _QUEUED.discard(task_id)
                        _RUNNING.discard(task_id)
                continue
            # watchdog：固定间隔探活，不指数退避；同时兜底恢复非终态任务。
            for row in store.list_tasks():
                state = row["state"]
                if state in ACTIVE_STATES:
                    if state == "COLLECTING" and (row["retry_after"] or 0) > time.time():
                        continue
                    _enqueue(row["task_id"])
        except Exception as e:
            # 数据库抖动、DNS 临时失败等不能让 worker 线程退出。
            print("[qa-task-worker] recoverable error: %s" % e, file=sys.stderr, flush=True)
            time.sleep(1)


def _ensure_active(task_id):
    row = store.get_task(task_id)
    if not row or row["state"] == "CANCELLED":
        raise PipelineCancelled(task_id)
    expected = _TASK_GENERATION.get(task_id)
    if expected is not None and int(row.get("generation") or 0) != expected:
        raise PipelineStale(task_id)
    if row["state"] not in ACTIVE_STATES:
        raise PipelinePause("任务状态已变化: %s" % row["state"])


def _script(name, args, env=None, task_id=None, label=""):
    cmd = [sys.executable, name] + [str(x) for x in args]
    child = os.environ.copy()
    child.setdefault("PYTHONIOENCODING", "utf-8")
    child.update(env or {})
    label = label or Path(name).name
    store.event(task_id or "-", "", "script_start", "%s %s" % (label, " ".join(cmd[1:])))
    p = subprocess.Popen(
        cmd, env=child, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace")
    if task_id:
        store.add_process(task_id, label, p.pid)
    out, err = [], []

    def _drain(stream, buf):
        for line in stream:
            buf.append(line)

    threads = [
        threading.Thread(target=_drain, args=(p.stdout, out), daemon=True),
        threading.Thread(target=_drain, args=(p.stderr, err), daemon=True),
    ]
    for t in threads:
        t.start()
    cancelled = False
    stale = False
    ttl = load_config()["execution"].get("lock_ttl_seconds", 300)
    generation = _TASK_GENERATION.get(task_id) if task_id else None
    while p.poll() is None:
        row = store.get_task(task_id) if task_id else None
        if generation is not None and row and int(row.get("generation") or 0) != generation:
            stale = True
            store.terminate_processes(task_id)
            try:
                p.terminate()
            except OSError:
                pass
            break
        if task_id and store.is_cancelled(task_id):
            cancelled = True
            store.terminate_processes(task_id)
            try:
                p.terminate()
            except OSError:
                pass
            break
        if task_id:
            store.refresh_lock(task_id, ttl)
        time.sleep(0.25)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    for t in threads:
        t.join(timeout=2)
    stdout, stderr = "".join(out), "".join(err)
    if not stale and generation is not None and task_id:
        row = store.get_task(task_id)
        if row and int(row.get("generation") or 0) != generation:
            stale = True
    status = "cancelled" if cancelled else "done"
    store.finish_process(p.pid, p.returncode, status)
    tail = (("STDOUT:\n" + stdout if stdout else "") +
            ("\nSTDERR:\n" + stderr if stderr else "")).strip()[-2000:]
    store.event(task_id or "-", "", "script_end", "%s exit=%s status=%s %s" % (label, p.returncode, status, tail))
    if cancelled:
        raise PipelineCancelled(task_id or "")
    if stale:
        raise PipelineStale(task_id or "")
    return SimpleNamespace(returncode=p.returncode, stdout=stdout, stderr=stderr)


def _state(task_id, state, **kwargs):
    kwargs.setdefault("stage", state)
    store.save_task(task_id, state, **kwargs)
    store.event(task_id, state, "state", kwargs.get("error") or "")


def _prepare_curl_config(cfg, task_id, rd, env_name, filename, owner="local"):
    """把粘贴的 cURL 转为脱敏文件，并把 Cookie 注册到内存凭证库。"""
    cfg = dict(cfg or {})
    curl_text = cfg.pop("curl_text", "")
    if not curl_text:
        return cfg, None
    parsed = extract_credentials(curl_text)
    path = rd / filename
    path.write_text(parsed["sanitized_curl"], encoding="utf-8")
    cfg["curl_file"] = str(path)
    if not cfg.get("assistant_ref") and parsed.get("assistant_ref"):
        cfg["assistant_ref"] = parsed["assistant_ref"]
    credential_id = credential_store.scoped_id(owner, cfg.get("credential_id") or task_id)
    summary = credential_store.put(env_name, credential_id, parsed)
    cfg["credential_id"] = credential_id
    return cfg, summary


def update_task_curl(task_id, curl_text, cookie_env="QA_COOKIE", actor=None, kind="target"):
    """为已存在任务补填被测 cURL 或取数 cURL。"""
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    curl_text = str(curl_text or "").strip()
    if not curl_text:
        raise ValueError("cURL 不能为空")
    kind = str(kind or "target").lower()
    is_source = kind == "source"
    default_env = "K3_COOKIE" if is_source else "QA_COOKIE"
    if not cookie_env or (cookie_env == "QA_COOKIE" and is_source):
        cookie_env = default_env
    cookie_env = str(cookie_env)
    if not is_source:
        from run_collect import _find_message_request
        if not _find_message_request(curl_text):
            raise ValueError("cURL 缺少 POST .../sessions/{id}/messages 请求")

    rd = run_dir(task_id)
    if not rd.is_dir():
        raise ValueError("任务目录不存在: %s" % rd)
    filename = "source_curl.txt" if is_source else "curl.txt"
    cfg, summary = _prepare_curl_config(
        {"curl_text": curl_text}, task_id, rd, cookie_env, filename,
        row.get("owner") or "local")

    payload = dict(row.get("payload") or {})
    key = "source" if is_source else "target"
    section = dict(payload.get(key) or {})
    section.update(cfg)
    payload[key] = section
    store.save_task(task_id, row["state"], payload=payload)

    if not is_source:
        task = _read(rd / "task.json", {})
        if cfg.get("assistant_ref") and not task.get("target"):
            task["target"] = cfg["assistant_ref"]
            _write(rd / "task.json", task)
    cookie_count = (summary or {}).get("cookie_count", 0)
    store.event(task_id, row["state"], "curl_updated",
                "已补填%s cURL；环境变量 %s；Cookie 数 %s" % (
                    "取数" if is_source else "被测", cookie_env, cookie_count))
    return {"task_id": task_id, "curl_file": cfg["curl_file"],
            "credential": summary, "kind": kind, "cookie_env": cookie_env}


def update_task_settings(task_id, settings):
    """原地修改任务执行设置，不重建任务。"""
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    settings = dict(settings or {})
    payload = dict(row.get("payload") or {})
    exec_cfg = dict(payload.get("execution") or {})

    if "auto_judge" in settings:
        exec_cfg["auto_judge"] = bool(settings["auto_judge"])
    for key, default in (("gap_seconds", 15), ("fail_limit", 3), ("probe_interval", 60)):
        if key in settings and settings[key] not in (None, ""):
            try:
                value = int(settings[key])
            except (TypeError, ValueError):
                raise ValueError("%s 必须是数字" % key)
            if value < 0:
                raise ValueError("%s 不能为负数" % key)
            if key == "fail_limit" and value == 0:
                raise ValueError("连续失败上限至少为 1")
            exec_cfg[key] = value
        exec_cfg.setdefault(key, default)

    payload["execution"] = exec_cfg
    store.save_task(task_id, row["state"], payload=payload)
    store.event(task_id, row["state"], "settings_updated",
                "已调整执行设置：自动判读=%s" % ("开启" if exec_cfg.get("auto_judge", True) else "关闭"))
    return {"task_id": task_id, "state": row["state"], "execution": exec_cfg}


def actor_name(actor):
    return str((actor or {}).get("username") or "local")


def can_access_task(row, actor, write=False):
    if not row:
        return False
    actor = actor or {"username": "local", "role": "admin", "source": "local"}
    if actor.get("role") == "admin" or actor.get("source") in ("api_token", "local"):
        return True
    if write and actor.get("role") not in ("admin", "tester"):
        return False
    return str(row.get("owner") or "local") == actor_name(actor)


def require_task(task_id, actor, write=False):
    row = store.get_task(task_id)
    if not can_access_task(row, actor, write=write):
        raise KeyError(task_id)
    return row


def create_task(payload, actor=None):
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是对象")
    mode = payload.get("mode", "run_only")
    if mode not in ("run_only", "expand_and_run"):
        raise ValueError("mode 必须是 run_only 或 expand_and_run")
    profile_name = str(payload.get("profile") or "").strip()
    # 兼容旧前端把下拉显示文本 "name (binary)" 当成值提交的情况。
    profile_name = re.sub(r"\s*\((?:binary|score)\)\s*$", "", profile_name, flags=re.I)
    if not profile_name:
        raise ValueError("缺少 profile")
    profile, _, _ = load_profile(profile_name)
    assert_profile(profile, profile_name)

    # 在创建任务目录前先校验被测 cURL，避免失败时留下空目录。
    target_cfg = payload.get("target") or {}
    raw_target_curl = str(target_cfg.get("curl_text") or "")
    if raw_target_curl:
        from run_collect import _find_message_request
        if not _find_message_request(raw_target_curl):
            raise ValueError(
                "被测 cURL 缺少 POST .../sessions/{id}/messages 请求；"
                "请把浏览器里“创建会话”和“发消息”两条 cURL 一起粘贴")

    task_id = str(payload.get("task_id") or _now_id())
    owner = actor_name(actor)
    rd = run_dir(task_id)
    existing = store.get_task(task_id)
    if existing:
        if not can_access_task(existing, actor, write=True):
            raise KeyError(task_id)
        return {"task_id": task_id, "state": existing["state"], "existing": True}
    request_id = str(payload.get("request_id") or "").strip()
    if request_id:
        duplicate = store.find_by_request_id(request_id)
        if duplicate:
            if not can_access_task(duplicate, actor, write=True):
                raise ValueError("request_id 已存在")
            return {"task_id": duplicate["task_id"], "state": duplicate["state"],
                    "existing": True, "duplicate_request": True,
                    "title": task_brief(duplicate)["title"]}

    base_title = str(payload.get("title") or "").strip() or task_id
    taken = {str((r.get("payload") or {}).get("title") or "").strip()
             for r in store.list_tasks() if not r.get("deleted_at") and not r.get("archived_at")}
    if base_title in taken:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = "%s · %s" % (base_title, stamp)
        i = 2
        while candidate in taken:
            candidate = "%s · %s-%d" % (base_title, stamp, i)
            i += 1
        payload["title"] = candidate
    else:
        payload["title"] = base_title

    rd.mkdir(parents=True, exist_ok=True)
    cases_cfg = payload.get("cases") or {}
    if isinstance(cases_cfg.get("inline"), list):
        cases = cases_cfg["inline"]
    elif cases_cfg.get("path"):
        cases = _read(cases_cfg["path"], [])
    else:
        raise ValueError("cases.inline 或 cases.path 必须提供一个")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases 必须是非空数组")
    qids = [str(c.get("qid") or "").strip() for c in cases if isinstance(c, dict)]
    if any(not x for x in qids):
        raise ValueError("用例 qid 不能为空")
    if len(qids) != len(set(qids)):
        duplicates = sorted({x for x in qids if qids.count(x) > 1})
        raise ValueError("用例 qid 重复: %s" % ", ".join(duplicates[:10]))
    case_roles = sorted({str(c.get("assistant_ref") or "").strip() for c in cases
                         if isinstance(c, dict) and str(c.get("assistant_ref") or "").strip()})
    multi_agent_api = str((payload.get("target") or {}).get("transport") or "").lower() == "personal_agent_api"
    if len(case_roles) > 1 and not multi_agent_api:
        raise ValueError(
            "一份测试集只能包含一个角色助手，发现多个：%s；请按助手拆成多份测试集"
            % ", ".join(case_roles[:10]))
    case_role = case_roles[0] if case_roles else ""
    _write(rd / "cases.json", cases)

    credential_summaries = []
    target, target_cred = _prepare_curl_config(
        payload.get("target"), task_id, rd,
        (payload.get("target") or {}).get("cookie_env") or "QA_COOKIE", "curl.txt", owner)
    src, source_cred = _prepare_curl_config(
        payload.get("source"), task_id, rd,
        (payload.get("source") or {}).get("cookie_env") or "K3_COOKIE", "source_curl.txt", owner)
    if target_cred:
        credential_summaries.append(target_cred)
    if source_cred:
        credential_summaries.append(source_cred)
    msg = None
    if target.get("curl_file"):
        try:
            from run_collect import _find_message_request
            msg = _find_message_request(Path(target["curl_file"]).read_text(encoding="utf-8"))
        except OSError:
            raise ValueError("被测 cURL 文件不存在: %s" % target["curl_file"])
        if not msg:
            raise ValueError(
                "被测 cURL 缺少 POST .../sessions/{id}/messages 请求；"
                "请把浏览器里“创建会话”和“发消息”两条 cURL 一起粘贴")
    assistant = target.get("assistant_ref") or ""
    if not multi_agent_api and not assistant and msg and msg.get("body"):
        m = re.search(r'"assistantRef"\s*:\s*"([^"]+)"', msg["body"])
        assistant = m.group(1) if m else ""
    if multi_agent_api:
        assistant = case_roles[0] if len(case_roles) == 1 else "multi-agent"
    else:
        if case_role and assistant and case_role != assistant:
            raise ValueError("测试集角色助手（%s）与被测 cURL 中的角色（%s）不一致" % (case_role, assistant))
        if case_role and not assistant:
            assistant = case_role
            payload.setdefault("target", {})["assistant_ref"] = case_role

    task = {
        "task_id": task_id,
        "profile": profile_name,
        "case_count": len(cases),
        "title": payload.get("title") or task_id,
        "lead": payload.get("lead", ""),
        "truth_note": payload.get("truth_note", ""),
        "target": assistant,
        "report": payload.get("report") or {},
        "mode": mode,
    }
    freeze_task_profile(task, profile_name)
    _write(rd / "task.json", task)

    results = _read(rd / "results.json", {}) or {}
    if profile.get("verdict_mode") == "binary":
        for c in cases:
            results.setdefault(c["qid"], {"verdict": "未采集", "reason": "", "answer_html": "", "summary": ""})
    else:
        for c in cases:
            results.setdefault(c["qid"], {"answer_html": "", "summary": "", "issues": [], "miss": []})
    _write(rd / "results.json", results)

    expansion = payload.get("expansion") or {}
    need_confirm = mode == "expand_and_run" and not expansion.get("filter_field_confirmed", False)
    state = "WAIT_CONFIRM" if need_confirm else "CREATED"
    account = (target.get("cookie_env") or "QA_COOKIE") + "|" + assistant
    stored = dict(payload)
    stored["task_id"] = task_id
    stored["target"] = target
    stored["source"] = src
    stored.setdefault("execution", {})
    store.save_task(task_id, state, profile=profile_name, mode=mode, target=assistant,
                    account=account, payload=stored, request_id=request_id or None,
                    title=payload["title"], owner=owner)
    store.event(task_id, state, "created", "cases=%d mode=%s" % (len(cases), mode))
    write_profile_index()
    if not need_confirm:
        _enqueue(task_id)
    return {"task_id": task_id, "state": state, "case_count": len(cases),
            "credentials": credential_summaries}


def confirm_task(task_id, confirm):
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    if row["state"] != "WAIT_CONFIRM":
        return {"task_id": task_id, "state": row["state"], "message": "无需确认"}
    payload = row["payload"] or {}
    expansion = payload.setdefault("expansion", {})
    if confirm.get("filter_field_confirmed"):
        expansion["filter_field_confirmed"] = True
    rd = run_dir(task_id)
    if (rd / "cases_candidate.json").exists():
        reviewed = confirm.get("reviewed_items")
        if reviewed is None and confirm.get("reviewed_file"):
            reviewed = _read(confirm["reviewed_file"], {})
        if reviewed is None:
            return {"task_id": task_id, "state": "WAIT_CONFIRM", "message": "待审用例尚未审核"}
        candidates = _read(rd / "cases_candidate.json", [])
        approved, rejected = apply_queue(candidates, reviewed)
        original = _read(rd / "cases_original.json", [])
        diff = _read(rd / "expansion_diff.json", {})
        merge_candidates(original, approved, rd, diff)
        task = _read(rd / "task.json", {})
        task["case_count"] = len(_read(rd / "cases.json", []))
        _write(rd / "task.json", task)
        store.event(task_id, "WAIT_CONFIRM", "review_applied", "approved=%d rejected=%d" % (len(approved), len(rejected)))
        # 候选已审核并合并，后续重跑不再重复拓展。
        expansion["require_review"] = False
        payload["rerun_skip_expand"] = True
        payload["pending_review"] = False
    else:
        # 第一道确认：只确认取数过滤字段，拓展还没执行，不能跳过 _expand()。
        expansion["filter_field_confirmed"] = True
        payload["rerun_skip_expand"] = False
        payload["pending_review"] = False
        store.event(task_id, "WAIT_CONFIRM", "filter_confirmed", "过滤字段已确认，进入取数拓展")
    store.save_task(task_id, "VALIDATING", payload=payload, error="")
    _enqueue(task_id)
    return {"task_id": task_id, "state": "VALIDATING"}


def resume_task(task_id):
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    if row["state"] not in ("PAUSED", "CANCELLED", "FAILED"):
        return {"task_id": task_id, "state": row["state"], "message": "当前状态无需续跑"}
    payload = row["payload"] or {}
    stage = str(row.get("stage") or "")
    expansion = payload.get("expansion") or {}
    need_expand = (
        payload.get("mode") == "expand_and_run"
        and not payload.get("rerun_skip_expand")
        and (stage in ("CREATED", "VALIDATING", "EXPANDING", "WAIT_CONFIRM")
             or not expansion.get("filter_field_confirmed"))
    )
    if need_expand:
        state = "WAIT_CONFIRM" if not expansion.get("filter_field_confirmed") else "VALIDATING"
        store.save_task(task_id, state, error="", retry_after=None, watchdog_retries=0, stage=state)
        store.update_task_fields(task_id, {"retry_after": None, "stage": state})
        store.event(task_id, state, "resume", "从拓展阶段恢复")
        if state == "VALIDATING":
            _enqueue(task_id)
        return {"task_id": task_id, "state": state}
    store.save_task(task_id, "COLLECTING", error="", retry_after=None,
                    watchdog_retries=0, stage="collecting")
    store.update_task_fields(task_id, {"retry_after": None, "stage": "collecting"})
    store.event(task_id, "COLLECTING", "resume", "使用 --failed 只补未完成题")
    _enqueue(task_id)
    return {"task_id": task_id, "state": "COLLECTING"}


def _snapshot_previous_run(rd, task_id, row):
    """重跑前保存上一轮快照，供“重跑前后变化”使用。"""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest = rd / "history" / stamp
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("results.json", "progress.json", "task.json", "report.html",
                 "baseline_compare.json", "rerun_compare.json"):
        src = rd / name
        if src.exists():
            try:
                shutil.copy2(src, dest / name)
            except OSError:
                pass
    meta = task_brief(row)
    _write(dest / "run_meta.json", {
        "run_at": store.now(), "trigger": "rerun_snapshot", "task_id": task_id,
        "state": row["state"],
        "case_count": meta.get("case_count", 0), "judged": meta.get("judged", 0),
        "passed": meta.get("passed", 0), "elapsed": meta.get("elapsed", 0),
    })
    _write(rd / "previous_run.json", {"snapshot": "history/%s" % stamp,
                                      "run_at": store.now()})
    histories = sorted([p for p in (rd / "history").iterdir() if p.is_dir()],
                       key=lambda p: p.name)
    for old in histories[:-10]:
        try:
            shutil.rmtree(old)
        except OSError:
            pass


def rerun_task(task_id):
    """从头重跑：保留用例和配置，清空采集/判读/报告产物后重新入队。"""
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    if row.get("deleted_at"):
        return {"task_id": task_id, "state": row["state"], "message": "回收站任务不能重跑"}
    stopped = store.terminate_processes(task_id)
    store.release_lock(task_id)
    next_generation = int(row.get("generation") or 0) + 1
    rd = run_dir(task_id)
    _snapshot_previous_run(rd, task_id, row)
    runtime_files = ("progress.json", "results.json", "report.html",
                     "questions_targets.json", "questions_full.json",
                     "questions_5xx_retry.json", "pending_rejudge.json",
                     "baseline_compare.json", "rerun_compare.json")
    for name in runtime_files:
        try:
            (rd / name).unlink(missing_ok=True)
        except OSError:
            pass
    payload = row["payload"] or {}
    expansion = payload.get("expansion") or {}
    # 用文件痕迹判断，不信任可能被旧版本错误写入的 rerun_skip_expand。
    expanded = payload.get("mode") != "expand_and_run" or (rd / "cases_original.json").exists()
    payload["rerun_skip_expand"] = expanded
    if not expanded:
        expansion["filter_field_confirmed"] = False
        expansion["require_review"] = True
        payload["expansion"] = expansion
        for name in ("cases_candidate.json", "review_queue.json", "cases_original.json",
                     "expansion_diff.json", "data.json", "manifest.json"):
            try:
                (rd / name).unlink(missing_ok=True)
            except OSError:
                pass
    store.save_task(task_id, "CREATED", payload=payload, error="",
                    retry_after=None, watchdog_retries=0, report_path=None,
                    stage="created", generation=next_generation)
    store.update_task_fields(task_id, {"retry_after": None, "report_path": None})
    store.event(task_id, "CREATED", "rerun",
                "清空采集/判读结果，使用当前用例重跑；终止进程 %s" % stopped)
    _enqueue(task_id)
    return {"task_id": task_id, "state": "CREATED", "stopped_pids": stopped}


def cancel_task(task_id):
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    stopped = store.terminate_processes(task_id)
    store.save_task(task_id, "CANCELLED", error="用户取消")
    store.release_lock(task_id)
    store.event(task_id, "CANCELLED", "cancel", "终止子进程 %s" % stopped)
    return {"task_id": task_id, "state": "CANCELLED", "stopped_pids": stopped}


def batch_tasks(ids, action):
    """批量任务操作；返回逐项结果，跳过项必须给出明确原因。"""
    results = []
    seen = set()
    for raw in ids or []:
        task_id = str(raw or "").strip()
        if not task_id or task_id in seen:
            continue
        seen.add(task_id)
        row = store.get_task(task_id)
        if not row:
            results.append({"task_id": task_id, "ok": False, "reason": "任务不存在"})
            continue
        state = row["state"]
        try:
            if action == "cancel":
                if state not in ACTIVE_STATES:
                    results.append({"task_id": task_id, "ok": False, "reason": "当前状态无需取消"})
                else:
                    cancel_task(task_id)
                    results.append({"task_id": task_id, "ok": True, "action": "cancel"})
            elif action == "resume":
                if state not in ("PAUSED", "FAILED", "CANCELLED"):
                    results.append({"task_id": task_id, "ok": False, "reason": "当前状态不能续跑"})
                else:
                    resume_task(task_id)
                    results.append({"task_id": task_id, "ok": True, "action": "resume"})
            elif action == "rerun":
                if row.get("deleted_at") or row.get("archived_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "回收站或已归档任务不能重跑"})
                else:
                    rerun_task(task_id)
                    results.append({"task_id": task_id, "ok": True, "action": "rerun"})
            elif action == "archive":
                if state in ACTIVE_STATES or row.get("deleted_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "运行中或已删除任务不能归档"})
                else:
                    store.update_task_fields(task_id, {"archived_at": store.now()})
                    store.event(task_id, row["state"], "archived", "任务已归档")
                    results.append({"task_id": task_id, "ok": True, "action": "archive"})
            elif action == "unarchive":
                if not row.get("archived_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "任务未归档"})
                else:
                    store.update_task_fields(task_id, {"archived_at": None})
                    store.event(task_id, row["state"], "unarchived", "任务已恢复")
                    results.append({"task_id": task_id, "ok": True, "action": "unarchive"})
            elif action == "delete":
                if state in ACTIVE_STATES:
                    results.append({"task_id": task_id, "ok": False, "reason": "运行中任务需先取消"})
                elif row.get("deleted_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "任务已在回收站"})
                else:
                    store.event(task_id, row["state"], "deleted", "任务已移入回收站")
                    store.update_task_fields(task_id, {"deleted_at": store.now()})
                    results.append({"task_id": task_id, "ok": True, "action": "delete"})
            elif action == "restore":
                if not row.get("deleted_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "任务未在回收站"})
                else:
                    store.update_task_fields(task_id, {"deleted_at": None})
                    store.event(task_id, row["state"], "restored", "任务已从回收站恢复")
                    results.append({"task_id": task_id, "ok": True, "action": "restore"})
            elif action == "purge":
                if not row.get("deleted_at"):
                    results.append({"task_id": task_id, "ok": False, "reason": "仅回收站任务可彻底删除"})
                else:
                    rd = run_dir(task_id)
                    try:
                        shutil.rmtree(rd)
                    except OSError:
                        pass
                    owner = row.get("owner") or "local"
                    credential_store.delete("QA_COOKIE", credential_store.scoped_id(owner, task_id))
                    credential_store.delete("K3_COOKIE", credential_store.scoped_id(owner, task_id))
                    store.release_lock(task_id)
                    store.purge_task(task_id)
                    results.append({"task_id": task_id, "ok": True, "action": "purge"})
            else:
                results.append({"task_id": task_id, "ok": False, "reason": "未知操作: %s" % action})
        except Exception as e:
            results.append({"task_id": task_id, "ok": False, "reason": str(e)})
    return {"action": action, "total": len(results),
            "succeeded": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]), "results": results}


def _run_task(task_id):
    row = store.get_task(task_id)
    if not row or row["state"] not in ACTIVE_STATES:
        return
    payload = row["payload"] or {}
    rd = run_dir(task_id)
    generation = int(row.get("generation") or 0)
    _TASK_GENERATION[task_id] = generation
    try:
        _state(task_id, "VALIDATING")
        _ensure_active(task_id)
        task = _read(rd / "task.json", {})
        profile, _, _ = load_profile(task["profile"])
        errors = validate_profile(profile, task["profile"])
        if errors:
            raise PipelineFail("profile 校验失败: " + "; ".join(errors))
        if task.get("profile_sha256") != profile_sha256(task["profile"]):
            raise PipelineFail("profile_sha256 与冻结值不一致")
        for key in ("target", "source"):
            cfg = payload.get(key) or {}
            curl = cfg.get("curl_file")
            if curl and not Path(curl).exists():
                raise PipelineFail("%s.curl_file 不存在: %s" % (key, curl))
        if payload.get("mode") == "expand_and_run" and not payload.get("rerun_skip_expand"):
            _state(task_id, "EXPANDING")
            _ensure_active(task_id)
            if not _expand(task_id, rd, payload, profile):
                return

        _state(task_id, "COLLECTING")
        _ensure_active(task_id)
        if not _collect(task_id, rd, payload):
            return

        exec_cfg = payload.get("execution") or {}
        if not exec_cfg.get("auto_judge", True):
            _state(task_id, "WAIT_REVIEW", error="等待人工判读")
            store.event(task_id, "WAIT_REVIEW", "manual_review_wait", "自动判读已关闭，等待人工录入判定结果")
            return

        _state(task_id, "SCORING")
        _ensure_active(task_id)
        _score(task_id, rd, payload, profile)

        _state(task_id, "REPORTING")
        _ensure_active(task_id)
        _report(task_id, rd, payload)
        _state(task_id, "DONE", report_path=str(rd / "report.html"))
        store.event(task_id, "DONE", "completed", "")
    except PipelineCancelled:
        store.event(task_id, "CANCELLED", "cancelled", "任务已取消，停止执行")
        store.release_lock(task_id)
    except PipelinePause as e:
        _state(task_id, "PAUSED", error=str(e))
        store.release_lock(task_id)
    except PipelineManualReview as e:
        _state(task_id, "WAIT_REVIEW", error=str(e))
        store.event(task_id, "WAIT_REVIEW", "manual_review_fallback", str(e))
        store.release_lock(task_id)
    except PipelineFail as e:
        _state(task_id, "FAILED", error=str(e))
        store.release_lock(task_id)
    except Exception as e:
        _state(task_id, "FAILED", error="%s: %s" % (type(e).__name__, e))
        store.release_lock(task_id)
    finally:
        _TASK_GENERATION.pop(task_id, None)


def _expand(task_id, rd, payload, profile):
    _ensure_active(task_id)
    expansion = payload.get("expansion") or {}
    source = payload.get("source") or {}
    source_env_name = source.get("cookie_env") or "K3_COOKIE"
    source_cred = credential_store.env_for(source_env_name, source.get("credential_id") or task_id)
    if not expansion.get("filter_field_confirmed"):
        _state(task_id, "WAIT_CONFIRM", error="过滤字段未确认", payload=payload)
        return False
    adapter_ref = source.get("adapter") or "k3cloud.json"
    adapter = Path(adapter_ref)
    if not adapter.exists():
        adapter = Path(adapter_config(adapter_ref))
    if not adapter.exists():
        raise PipelineFail("取数 adapter 不存在: %s；请从 config/adapters/*.example.json 复制并填写" % adapter_ref)
    adapter_data = _read(adapter, {})
    obj = source.get("object")
    if not obj:
        objects = adapter_data.get("objects") or {}
        obj = next(iter(objects), None)
    if not obj:
        raise PipelineFail("adapter 未声明 object")
    source_base_url = ""
    if source.get("curl_file"):
        parsed_source = extract_credentials(Path(source["curl_file"]).read_text(encoding="utf-8"))
        source_base_url = str(parsed_source.get("base_url") or "")
        _write(rd / "source_request.json", {
            "base_url": source_base_url,
            "assistant_ref": parsed_source.get("assistant_ref", ""),
            "cookie_names": sorted((parsed_source.get("cookies") or {}).keys()),
            "block_count": parsed_source.get("block_count", 0),
            "has_message": bool(parsed_source.get("has_message")),
            "sanitized_curl": parsed_source.get("sanitized_curl", ""),
        })
    fetch_args = ["--adapter", adapter, "--object", obj, "--out", rd / "data.json",
                  "--filter", source.get("filter", "")]
    if source_base_url:
        fetch_args += ["--base-url", source_base_url]
    if expansion.get("filter_field_confirmed"):
        fetch_args.append("--filter-confirmed")
    if source.get("cap"):
        fetch_args += ["--cap", source["cap"]]
    p = _script(adapter_script("fetch.py", "source"), fetch_args, env=source_cred,
                task_id=task_id, label="fetch")
    if p.returncode == 2:
        raise PipelineFail("取数会话自检失败：请重新粘贴取数网站 cURL，保存后重跑")
    if p.returncode != 0:
        raise PipelineFail("取数失败 exit=%s" % p.returncode)
    p = _script(adapter_script("verify.py", "source"),
                ["--data", rd / "data.json", "--adapter", adapter, "--out", rd / "manifest.json"],
                env=source_cred, task_id=task_id, label="verify")
    if p.returncode != 0:
        raise PipelineFail("取数核验失败 exit=%s" % p.returncode)
    manifest = _read(rd / "manifest.json", {})
    if manifest.get("verdict") != "通过":
        raise PipelineFail("取数核验不通过: %s" % manifest.get("warnings", []))

    data = _read(rd / "data.json", {})
    tpl_cfg = expansion.get("templates") or []
    if isinstance(tpl_cfg, str):
        templates = (_read(tpl_cfg, {}) or {}).get("templates", [])
    elif isinstance(tpl_cfg, dict):
        templates = tpl_cfg.get("templates", [])
    else:
        templates = tpl_cfg
    if not templates:
        templates = (_read(adapter_config("templates.example.json"), {}) or {}).get("templates", [])
    if not templates:
        raise PipelineFail("expansion.templates 不能为空")
    original = _read(rd / "cases.json", [])
    _write(rd / "cases_original.json", original)
    candidates, removed, exp_manifest = generate(
        data, templates, expansion.get("target_count", 50),
        expansion.get("dedup_threshold", 0.9), True,
        bool(expansion.get("polish")))
    diff = compute_diff(original, candidates)
    _write(rd / "expansion_manifest.json", exp_manifest)
    _write(rd / "dedup_removed.json", removed)
    _write(rd / "expansion_diff.json", diff)
    if expansion.get("require_review", True):
        _write(rd / "cases_candidate.json", candidates)
        _write(rd / "review_queue.json", build_queue(candidates, True))
        payload["pending_review"] = True
        _state(task_id, "WAIT_CONFIRM", error="拓展用例待人工审核", payload=payload)
        return False
    merge_candidates(original, candidates, rd, diff)
    task = _read(rd / "task.json", {})
    task["case_count"] = len(_read(rd / "cases.json", []))
    _write(rd / "task.json", task)
    return True


def _collect(task_id, rd, payload):
    _ensure_active(task_id)
    cases = _read(rd / "cases.json", []) or []
    progress = _read(rd / "progress.json", {}) or {}
    answered = {qid for qid, v in progress.items() if v.get("answer")}
    if cases and answered and len(answered) >= len(cases):
        store.event(task_id, "COLLECTING", "collect_skipped", "采集已全部完成，直接进入判读")
        return True
    target = payload.get("target") or {}
    transport = str(target.get("transport") or "browser_curl").lower()
    cookie_env = target.get("cookie_env") or "QA_COOKIE"
    cred_env = credential_store.env_for(cookie_env, target.get("credential_id") or task_id)
    if transport != "personal_agent_api" and not cred_env.get(cookie_env) and not os.environ.get(cookie_env):
        raise PipelinePause("未找到 Cookie：请粘贴带登录态的 cURL，或设置 %s" % cookie_env)
    row = store.get_task(task_id)
    account = row["account"] if row else cookie_env
    execution_cfg = load_config()["execution"]
    lock_ttl = execution_cfg.get("lock_ttl_seconds", 300)
    lock_wait = max(0, int(execution_cfg.get("lock_wait_seconds", 60) or 0))
    deadline = time.time() + lock_wait
    while True:
        _ensure_active(task_id)
        ok, detail = store.acquire_lock(account, task_id, lock_ttl)
        if ok:
            break
        if time.time() >= deadline:
            raise PipelinePause(detail + "；已等待 %ss" % lock_wait)
        store.event(task_id, "COLLECTING", "lock_wait", detail)
        time.sleep(min(2, lock_wait or 1))
    exec_cfg = payload.get("execution") or {}
    args = ["--curl-file", target.get("curl_file", ""),
            "--transport", transport,
            "--out", rd / "progress.json",
            "--cases", rd / "cases.json",
            "--cookie-env", cookie_env,
            "--profile", _read(rd / "task.json", {}).get("profile", ""),
            "--gap-seconds", exec_cfg.get("gap_seconds", load_config()["execution"]["gap_seconds"]),
            "--fail-limit", exec_cfg.get("fail_limit", load_config()["execution"]["fail_limit"]),
            "--probe-interval", exec_cfg.get("probe_interval", load_config()["execution"]["probe_interval"]),
            "--run", "--failed"]
    if target.get("assistant_ref"):
        args += ["--assistant-ref", target["assistant_ref"]]
    p = _script(str(Path(__file__).with_name("run_collect.py")), args, env=cred_env,
                task_id=task_id, label="collect")
    if p.returncode == 4:
        raise PipelinePause("BUDGET_EXCEEDED：额度耗尽，不重试，恢复后 resume")
    if p.returncode == 3:
        max_retry = load_config()["execution"]["watchdog_max_retries"]
        tries = (row.get("watchdog_retries") or 0) + 1
        if tries > max_retry:
            raise PipelinePause("连续失败达上限，已停止自动探活")
        interval = exec_cfg.get("probe_interval", load_config()["execution"]["probe_interval"])
        store.save_task(task_id, "COLLECTING", watchdog_retries=tries, retry_after=time.time() + interval,
                        error="连续失败 %d 次，%ss 后固定间隔探活" % (tries, interval))
        store.event(task_id, "COLLECTING", "watchdog", "第 %d 次探活安排" % tries)
        return False
    if p.returncode != 0:
        raise PipelinePause("采集失败 exit=%s" % p.returncode)
    progress = _read(rd / "progress.json", {}) or {}
    answers = [v for v in progress.values() if isinstance(v, dict) and v.get("answer")]
    if not answers:
        hint = ("请检查正式 Agent API 配置与 delegated_token" if transport == "personal_agent_api"
                else "请确认会话/Cookie 后重贴 cURL")
        raise PipelinePause("本轮无有效答案，%s 并 resume" % hint)
    cases = _read(rd / "cases.json", []) or []
    unanswered = [str(c.get("qid", "")) for c in cases
                  if c.get("qid") and not (progress.get(c["qid"]) or {}).get("answer")]
    if unanswered:
        shown = ", ".join(unanswered[:10])
        if len(unanswered) > 10:
            shown += " 等"
        raise PipelinePause("仍有 %d 题未采集成功：%s；可稍后补采或重新续跑" % (len(unanswered), shown))
    errs = [v.get("err", "") for v in progress.values() if isinstance(v, dict) and v.get("err")]
    if any("401" in str(e) or "403" in str(e) or "session" in str(e).lower() for e in errs):
        hint = ("请检查正式 Agent API 凭证并重新换签" if transport == "personal_agent_api"
                else "请重贴 cURL")
        raise PipelinePause("会话失效，%s 后 resume" % hint)
    store.release_lock(task_id)
    return True


def _score(task_id, rd, payload, profile):
    _ensure_active(task_id)
    cases = _read(rd / "cases.json", [])
    results = _read(rd / "results.json", {}) or {}
    progress = _read(rd / "progress.json", {}) or {}
    for c in cases:
        qid = c["qid"]
        r = results.setdefault(qid, {})
        ans = (progress.get(qid) or {}).get("answer")
        if ans and not r.get("answer_html"):
            r["answer_html"] = to_html(ans)
            r["summary"] = "真采集回答（%d字）" % len(ans)
            r["collected_elapsed"] = (progress.get(qid) or {}).get("elapsed")
            r["collected_session"] = (progress.get(qid) or {}).get("session_id")
        if r.get("verdict") in (None, "", "未采集") and r.get("answer_html"):
            if profile.get("verdict_mode", "score") == "binary":
                r["verdict"] = "待判读"
            else:
                for d in profile.get("dimensions", []) or []:
                    r.setdefault(d.get("key"), d.get("min", 0))
    _write(rd / "results.json", results)
    exec_cfg = payload.get("execution") or {}
    store.event(task_id, "SCORING", "judge_mode",
                "自动判读：%s" % ("开启" if exec_cfg.get("auto_judge", True) else "关闭"))
    if exec_cfg.get("auto_judge", True):
        from model_judge import ModelError, judge, merge_judgements, model_meta, run_anchor_calibration
        try:
            ok, detail = run_anchor_calibration(profile)
        except ModelError as e:
            raise PipelineManualReview("自动判读服务不可用，已保留采集结果，可人工判读：%s" % e)
        model_cfg = load_config()["model"]
        policy = str(model_cfg.get("anchor_failure_policy", "warn") or "warn").lower()
        blocking = policy == "block"
        store.event(task_id, "SCORING", "anchor_calibration", detail)
        task = _read(rd / "task.json", {})
        task["anchor_calibration"] = {"ok": bool(ok), "detail": detail, "blocking": blocking}
        _write(rd / "task.json", task)
        if not ok and blocking:
            raise PipelineFail(detail)
        def persist_batch(batch_items, batch_meta):
            merge_judgements(results, batch_items, profile)
            _write(rd / "results.json", results)
            task = _read(rd / "task.json", {})
            task["model"] = batch_meta
            _write(rd / "task.json", task)
            store.save_model_run(task_id, batch_meta)

        try:
            items, meta = judge(cases, results, profile, on_batch=persist_batch)
        except ModelError as e:
            raise PipelineManualReview("自动判读服务不可用，已保留采集结果，可人工判读：%s" % e)
        task = _read(rd / "task.json", {})
        task["model"] = meta
        _write(rd / "task.json", task)
    else:
        if profile.get("verdict_mode", "score") != "binary":
            from render_report import validate_score_results
            try:
                validate_score_results(cases, results, profile)
            except ValueError as e:
                raise PipelineFail(str(e))
    _write(rd / "results.json", results)


def _build_rerun_compare(rd, task, cases, results):
    """生成当前轮与上一轮的判定/分数变化，供任务详情和报告展示。"""
    prev_info = _read(rd / "previous_run.json", {}) or {}
    snapshot = str(prev_info.get("snapshot") or "")
    prev_task = task
    prev_results = {}
    if snapshot:
        prev_dir = (rd / snapshot).resolve()
        try:
            prev_dir.relative_to(rd.resolve())
        except ValueError:
            snapshot = ""
        else:
            prev_results = _read(prev_dir / "results.json", {}) or {}
            prev_task = _read(prev_dir / "task.json", task) or task
    mode = profile_mode(task)
    items = []
    improved = regressed = unchanged = 0
    for c in cases or []:
        qid = c.get("qid")
        cur = results.get(qid, {}) or {}
        old = prev_results.get(qid, {}) or {}
        old_value = _verdict_of(old, prev_task) if snapshot and old else "—"
        cur_value = _verdict_of(cur, task)
        if mode == "binary":
            fail_values = ("不通过", "未采集")
            if old_value == "—":
                change = "新增"
            elif old_value in fail_values and cur_value not in fail_values:
                change = "改善"
                improved += 1
            elif old_value not in fail_values and cur_value in fail_values:
                change = "退化"
                regressed += 1
            else:
                change = "无变化"
                unchanged += 1
            delta = ""
        else:
            if old_value == "—":
                change = "新增"
                delta = ""
            else:
                diff = round(float(cur_value) - float(old_value), 1)
                delta = ("+" if diff > 0 else "") + str(diff)
                if diff > 0:
                    change = "提升"
                    improved += 1
                elif diff < 0:
                    change = "下降"
                    regressed += 1
                else:
                    change = "无变化"
                    unchanged += 1
        items.append({"qid": qid, "previous": old_value, "current": cur_value,
                      "delta": delta, "change": change})
    return {
        "has_previous": bool(snapshot),
        "run_at": prev_info.get("run_at") or "",
        "metric": "分数" if mode == "score" else "判定",
        "summary": {"improved": improved, "regressed": regressed,
                    "unchanged": unchanged, "total": len(items)},
        "items": items,
    }


def _pass_line(task):
    try:
        profile, _, _ = load_profile(task.get("profile", ""))
        return float((profile.get("thresholds") or {}).get("pass", 85))
    except Exception:
        return 85.0


def _failure_of(value, task):
    if profile_mode(task) == "binary":
        return str(value) in ("不通过", "未采集", "fail", "not_collected")
    try:
        return _num(value) < _pass_line(task)
    except Exception:
        return True


def _build_stability(rd, task, cases, results):
    """基于重跑快照和当前结果统计失败题稳定性。"""
    rounds = []
    history_dir = rd / "history"
    if history_dir.is_dir():
        for path in sorted([p for p in history_dir.iterdir() if p.is_dir()],
                           key=lambda p: p.name):
            meta = _read(path / "run_meta.json", {}) or {}
            round_task = _read(path / "task.json", task) or task
            rounds.append({
                "source": "history/%s" % path.name,
                "run_at": meta.get("run_at") or path.name,
                "trigger": meta.get("trigger") or "history",
                "task": round_task,
                "results": _read(path / "results.json", {}) or {},
            })
    rounds.append({
        "source": "current",
        "run_at": "本轮",
        "trigger": "current",
        "task": task,
        "results": results or {},
    })

    items, summary = [], {
        "stable_fail": 0, "high_freq": 0, "occasional": 0,
        "recovered": 0, "regression": 0, "stable_pass": 0,
        "insufficient": 0,
    }
    for c in cases or []:
        qid = c.get("qid")
        values = []
        for item in rounds:
            result = (item["results"] or {}).get(qid)
            if not isinstance(result, dict):
                continue
            value = _verdict_of(result, item["task"])
            values.append({"run_at": item.get("run_at") or "",
                           "source": item.get("source") or "",
                           "value": value,
                           "failed": _failure_of(value, item["task"])})
        total = len(values)
        if not total:
            continue
        failed = sum(1 for v in values if v["failed"])
        consecutive = 0
        for value in reversed(values):
            if not value["failed"]:
                break
            consecutive += 1
        current = values[-1]
        previous = values[-2] if total >= 2 else None
        if total < 2:
            trend = "样本不足"
            summary["insufficient"] += 1
        elif previous and current["failed"] and not previous["failed"]:
            trend = "回归"
            summary["regression"] += 1
        elif previous and not current["failed"] and previous["failed"]:
            trend = "已恢复"
            summary["recovered"] += 1
        elif failed == total:
            trend = "稳定失败"
            summary["stable_fail"] += 1
        elif failed == 0:
            trend = "稳定通过"
            summary["stable_pass"] += 1
        elif failed / total >= 0.6:
            trend = "高频失败"
            summary["high_freq"] += 1
        else:
            trend = "偶发失败"
            summary["occasional"] += 1
        display_values = [v["value"] for v in values]
        items.append({
            "qid": qid, "prompt": c.get("prompt", ""),
            "category": c.get("category", ""),
            "values": display_values,
            "history": values,
            "rounds": total,
            "failed": failed,
            "failure_rate": round(failed / total * 100, 1),
            "consecutive_failures": consecutive,
            "current_failed": current["failed"],
            "trend": trend,
        })
    return {
        "metric": "分数" if profile_mode(task) == "score" else "判定",
        "pass_line": _pass_line(task) if profile_mode(task) == "score" else "",
        "rounds": [{"source": r["source"], "run_at": r["run_at"],
                    "trigger": r["trigger"]} for r in rounds],
        "summary": summary,
        "items": items,
    }


def _render_report_artifacts(task_id, rd, payload):
    """渲染报告并生成基线/重跑对比区块；供自动流程和人工判读共用。"""
    p = _script(str(Path(__file__).with_name("render_report.py")),
                ["--task", rd / "task.json", "--out", rd / "report.html"],
                task_id=task_id, label="render")
    if p.returncode != 0:
        raise PipelineFail("报告渲染失败 exit=%s" % p.returncode)
    task = _read(rd / "task.json", {})
    cases = _read(rd / "cases.json", [])
    results = _read(rd / "results.json", {}) or {}
    prev = store.latest_baseline(task.get("profile", ""), task.get("target", ""), task_id)
    items = []
    for c in cases:
        qid = c["qid"]
        r = results.get(qid, {})
        current = _verdict_of(r, task)
        old = prev.get(qid, {}).get("value", "—")
        if profile_mode(task) == "binary":
            change = "无变化" if old == current or old == "—" else "判定变化"
        else:
            change = "无变化" if old == "—" else ("提升" if _num(current) >= _num(old) else "下降")
        items.append({"qid": qid, "previous": old, "current": current, "change": change})
        store.save_baseline(task_id, qid, {"value": current})
    _write(rd / "baseline_compare.json", {"items": items})
    _write(rd / "rerun_compare.json", _build_rerun_compare(rd, task, cases, results))
    _write(rd / "stability_compare.json", _build_stability(rd, task, cases, results))
    # diff 追加到报告：重渲染一次，使新增区块进入 HTML
    p = _script(str(Path(__file__).with_name("render_report.py")),
                ["--task", rd / "task.json", "--out", rd / "report.html"],
                task_id=task_id, label="render_final")
    if p.returncode != 0:
        raise PipelineFail("报告渲染失败 exit=%s" % p.returncode)


def _report(task_id, rd, payload):
    _ensure_active(task_id)
    _render_report_artifacts(task_id, rd, payload)


def profile_mode(task):
    return task.get("verdict_mode") or "binary"


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _verdict_of(result, task):
    if profile_mode(task) == "binary":
        return result.get("verdict", "未采集")
    dims = []
    try:
        profile, _, _ = load_profile(task["profile"])
        dims = [d.get("key") for d in profile.get("dimensions", [])]
    except Exception:
        dims = []
    return round(sum(v for k, v in result.items() if k in dims and isinstance(v, (int, float))), 1)


def view_data(task_id):
    rd = run_dir(task_id)
    task = _read(rd / "task.json", {})
    cases = _read(rd / "cases.json", [])
    results = _read(rd / "results.json", {}) or {}
    progress = _read(rd / "progress.json", {}) or {}
    th = {}
    profile = {}
    try:
        profile, _, _ = load_profile(task.get("profile", ""))
        th = profile.get("thresholds", {})
    except Exception:
        pass
    rows = []
    for c in cases:
        qid = c["qid"]
        r = results.get(qid, {})
        p = progress.get(qid) or {}
        raw_answer = p.get("answer")
        verdict = r.get("verdict", "")
        if not verdict or (verdict == "未采集" and raw_answer):
            total = r.get("total")
            if total is None and th:
                dims = [d.get("key") for d in profile.get("dimensions", [])]
                scores = [r.get(k) for k in dims if isinstance(r.get(k), (int, float))]
                total = sum(scores) if scores else None
            if total is not None:
                verdict = ("通过" if total >= th.get("pass", 85) else
                           "条件通过" if total >= th.get("conditional", 70) else "不通过")
            else:
                verdict = ("待判读" if profile.get("verdict_mode", "binary") == "binary"
                           else "待判定") if raw_answer else "未采集"
        ans = r.get("answer_html") or to_html(raw_answer)
        rows.append({
            "qid": qid, "cat": c.get("category", ""), "orig": c.get("orig", ""),
            "prompt": c.get("prompt", ""), "expected": c.get("expected", ""),
            "verdict": verdict, "reason": r.get("reason", "") or r.get("why", ""),
            "elapsed": p.get("elapsed") or r.get("collected_elapsed") or 0,
            "answer_html": ans,
            "collect_error": p.get("err") or "",
            "anslen": len(re.sub(r"<[^>]+>", "", ans)),
            "rejudged": r.get("rejudged", ""),
        })
    return rows


def task_brief(row):
    rd = run_dir(row["task_id"])
    task = _read(rd / "task.json", {})
    execution = (row.get("payload") or {}).get("execution") or {}
    cases = _read(rd / "cases.json", [])
    results = _read(rd / "results.json", {}) or {}
    progress = _read(rd / "progress.json", {}) or {}
    collected = sum(1 for v in progress.values() if v.get("answer"))
    elapsed = round(sum(v.get("elapsed", 0) for v in progress.values()
                        if isinstance(v.get("elapsed"), (int, float))), 1)
    judged = 0
    if profile_mode(task) == "binary":
        passed = sum(1 for v in results.values() if v.get("verdict") == "通过")
        judged = sum(1 for v in results.values()
                     if v.get("verdict") in ("通过", "不通过", "条件通过"))
    else:
        keys = []
        try:
            profile, _, _ = load_profile(task.get("profile", ""))
            keys = [d.get("key") for d in profile.get("dimensions", [])]
            line = profile.get("thresholds", {}).get("pass", 85)
            complete = [v for v in results.values()
                        if v.get("model_judged") or v.get("manual_reviewed")]
            passed = sum(1 for v in complete
                         if sum(v.get(k, 0) for k in keys if isinstance(v.get(k), (int, float))) >= line)
            judged = len(complete)
        except Exception:
            passed = 0
            judged = 0
    return {
        "task_id": row["task_id"], "state": row["state"], "mode": row["mode"],
        "profile": row["profile"], "target": row["target"], "title": task.get("title", row["task_id"]),
        "case_count": len(cases), "passed": passed, "collected": collected, "judged": judged,
        "elapsed": elapsed, "created_at": row["created_at"], "error": row.get("error") or "",
        "archived_at": row.get("archived_at") or "", "deleted_at": row.get("deleted_at") or "",
        "owner": row.get("owner") or "local", "execution": execution,
        "stage": row.get("stage") or row["state"],
        "confirm_stage": (
            "review" if row["state"] == "WAIT_CONFIRM" and run_dir(row["task_id"]).joinpath("cases_candidate.json").exists()
            else "filter" if row["state"] == "WAIT_CONFIRM" else ""),
        "generation": int(row.get("generation") or 0),
    }


def list_views(actor=None):
    rows = store.list_tasks() if can_access_task({"owner": None}, actor, write=True) else store.list_tasks(actor_name(actor))
    return [task_brief(r) for r in rows]


def manual_review_view(task_id):
    """人工判读数据：只读取题目、答案和现有结果，不触发模型。"""
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    rd = run_dir(task_id)
    task = _read(rd / "task.json", {})
    cases = _read(rd / "cases.json", []) or []
    results = _read(rd / "results.json", {}) or {}
    progress = _read(rd / "progress.json", {}) or {}
    try:
        profile, _, _ = load_profile(task.get("profile", ""))
    except Exception:
        profile = {}
    mode = profile.get("verdict_mode", "binary")
    items = []
    for c in cases:
        qid = c.get("qid")
        r = results.get(qid, {}) or {}
        answer = (progress.get(qid) or {}).get("answer") or _plain(r.get("answer_html", ""))
        item = {
            "qid": qid, "prompt": c.get("prompt", ""), "expected": c.get("expected", ""),
            "category": c.get("category", ""), "answer": answer,
            "verdict": r.get("verdict", ""), "reason": r.get("reason", ""),
            "rejudged": r.get("rejudged", ""), "manual": bool(r.get("manual_reviewed")),
        }
        if mode == "score":
            dims = profile.get("dimensions", []) or []
            item["scores"] = {d.get("key"): r.get(d.get("key"), 0) for d in dims}
            item["why"] = r.get("why", "")
            item["issues"] = r.get("issues", []) or []
            item["miss"] = r.get("miss", []) or []
        items.append(item)
    return {
        "task_id": task_id, "state": row["state"], "mode": mode,
        "editable": row["state"] in MANUAL_STATES and not row.get("deleted_at") and not row.get("archived_at"),
        "verdicts": profile.get("verdicts", []) or [],
        "dimensions": profile.get("dimensions", []) or [],
        "thresholds": profile.get("thresholds", {}) or {},
        "items": items,
    }


def save_manual_review(task_id, payload):
    """保存人工判读结果；仅在采集完成后的可判读状态下允许。"""
    row = store.get_task(task_id)
    if not row:
        raise KeyError(task_id)
    if row["state"] not in MANUAL_STATES or row.get("deleted_at") or row.get("archived_at"):
        raise ValueError("当前任务状态不能进行人工判读")
    rd = run_dir(task_id)
    task = _read(rd / "task.json", {})
    cases = _read(rd / "cases.json", []) or []
    results = _read(rd / "results.json", {}) or {}
    profile, _, _ = load_profile(task.get("profile", ""))
    mode = profile.get("verdict_mode", "binary")
    by_qid = {c.get("qid"): c for c in cases}
    submitted = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(submitted, list) or not submitted:
        raise ValueError("判读结果不能为空")
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    updated = []
    for item in submitted:
        if not isinstance(item, dict):
            continue
        qid = item.get("qid")
        if qid not in by_qid:
            raise ValueError("未知题号: %s" % qid)
        r = results.setdefault(qid, {})
        if mode == "binary":
            verdict = str(item.get("verdict") or "").strip()
            reason = str(item.get("reason") or "").strip()
            labels = {str(v.get("key")): v.get("label") for v in profile.get("verdicts", [])}
            allowed = set(labels.values()) | set(labels.keys())
            if not verdict or verdict not in allowed:
                raise ValueError("题号 %s 的判定不合法: %s" % (qid, verdict))
            if not reason:
                raise ValueError("题号 %s 缺少判定理由" % qid)
            r["verdict"] = labels.get(verdict, verdict)
            r["reason"] = reason
        else:
            from render_report import compute_total
            scores = item.get("scores") or {}
            if not isinstance(scores, dict):
                raise ValueError("题号 %s 的分数格式不正确" % qid)
            for d in profile.get("dimensions", []) or []:
                key, mx, mn = d.get("key"), d.get("max"), d.get("min")
                value = scores.get(key)
                if not isinstance(value, (int, float)):
                    raise ValueError("题号 %s 缺少维度 %s 的分数" % (qid, key))
                if mx == 0 and isinstance(mn, (int, float)):
                    if not (mn <= value <= 0):
                        raise ValueError("题号 %s 维度 %s 超出范围" % (qid, key))
                elif isinstance(mx, (int, float)) and not (0 <= value <= mx):
                    raise ValueError("题号 %s 维度 %s 超出范围" % (qid, key))
                r[key] = value
            r["total"] = compute_total(profile, r)
            r["why"] = str(item.get("why") or "").strip()
            issues = item.get("issues") or []
            if isinstance(issues, str):
                issues = [x.strip() for x in re.split(r"[\n,，]", issues) if x.strip()]
            if not isinstance(issues, list):
                raise ValueError("题号 %s 的扣分点必须是数组" % qid)
            pass_line = (profile.get("thresholds") or {}).get("pass", 85)
            if r["total"] < pass_line and not issues:
                raise ValueError("题号 %s 总分低于通过线，必须填写扣分点" % qid)
            r["issues"] = issues
            miss = item.get("miss") or []
            r["miss"] = miss if isinstance(miss, list) else [str(miss)]
        r["manual_reviewed"] = True
        r["rejudged"] = now
        r["judge_source"] = "manual"
        updated.append(qid)
    _write(rd / "results.json", results)
    reviewed = sum(1 for c in cases if (results.get(c.get("qid")) or {}).get("manual_reviewed"))
    complete = bool(cases) and reviewed >= len(cases)
    if complete:
        _render_report_artifacts(task_id, rd, payload)
        store.save_task(task_id, "DONE", error="", report_path=str(rd / "report.html"))
        store.event(task_id, "DONE", "manual_review_complete",
                    "人工判读完成 %d 题，报告已生成" % len(updated))
    else:
        store.save_task(task_id, "WAIT_REVIEW", error="人工判读未完成")
        store.event(task_id, "WAIT_REVIEW", "manual_review_saved",
                    "已保存 %d 题，待判读 %d 题" % (len(updated), len(cases) - reviewed))
    return {"task_id": task_id, "updated": updated, "reviewed": reviewed,
            "total": len(cases), "complete": complete, "state": store.get_task(task_id)["state"]}


def bootstrap_view(actor=None):
    """前端启动数据：任务、判卷标准、模型状态和首屏用例视图。"""
    cfg = load_config()
    model = cfg.get("model") or {}
    key_env = model.get("api_key_env") or "QA_MODEL_API_KEY"
    tasks = list_views(actor)
    sample = []
    for t in tasks:
        try:
            rows = view_data(t["task_id"])
            if rows:
                sample = rows
                break
        except Exception:
            continue
    return {
        "tasks": tasks,
        "profiles": profiles_view(),
        "model": {
            "configured": bool(model.get("api_url") and os.environ.get(key_env)),
            "name": model.get("name", ""),
        },
        "sample_view_data": sample,
        "adapters": adapter_status(),
    }


def publish_report(task_id, actor, options=None):
    row = require_task(task_id, actor, write=True)
    if row["state"] != "DONE":
        raise ValueError("只有已完成任务可以发布报告")
    rd = run_dir(task_id)
    source = rd / "report.html"
    if not source.exists():
        raise ValueError("报告文件不存在，请先生成报告")
    brief = task_brief(row)
    options = dict(options or {})
    include_answers = bool(options.get("include_answers", True))
    publication_id = "pub_" + hashlib.sha1(
        ("%s|%s|%s" % (task_id, actor_name(actor), time.time_ns())).encode("utf-8")).hexdigest()[:12]
    dest_dir = rd / "publications" / publication_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "report.html"
    if include_answers:
        shutil.copy2(source, dest)
    else:
        summary = (
            "<html><head><meta charset='utf-8'><title>%s</title></head><body>"
            "<h1>%s</h1><p>判卷标准：%s</p><p>通过 %s / %s</p>"
            "<p class='muted'>此发布版本不包含逐题回答详情。</p></body></html>"
            % (html.escape(str(brief.get("title") or task_id)),
               html.escape(str(brief.get("title") or task_id)),
               html.escape(str(brief.get("profile") or "")),
               html.escape(str(brief.get("passed") or 0)),
               html.escape(str(brief.get("case_count") or 0)))
        )
        dest.write_text(summary, encoding="utf-8")
    rate = ("%s%%" % round(float(brief.get("passed") or 0) /
                           max(float(brief.get("judged") or 1), 1) * 100, 1))
    publication = {
        "publication_id": publication_id, "task_id": task_id,
        "owner": row.get("owner") or "local", "publisher": actor_name(actor),
        "title": brief.get("title") or task_id, "profile": brief.get("profile") or "",
        "pass_rate": rate, "case_count": int(brief.get("case_count") or 0),
        "report_path": str(dest), "include_answers": int(include_answers),
        "published_at": store.now(),
    }
    store.save_report_publication(publication)
    store.event(task_id, "DONE", "report_published",
                "publication=%s include_answers=%s" % (publication_id, include_answers))
    return dict(publication, include_answers=include_answers)


def list_report_views():
    return store.list_report_publications()


def revoke_report(publication_id, actor):
    row = store.get_report_publication(publication_id)
    if not row:
        raise KeyError(publication_id)
    if not can_access_task({"owner": row.get("owner")}, actor, write=True):
        raise KeyError(publication_id)
    store.revoke_report_publication(publication_id)
    store.event(row.get("task_id") or "-", "", "report_revoked", publication_id)
    return {"publication_id": publication_id, "revoked": True}


def get_task_view(task_id, actor=None):
    row = require_task(task_id, actor, write=False)
    if not row:
        raise KeyError(task_id)
    rd = run_dir(task_id)
    return {
        "task": task_brief(row),
        "detail": {k: v for k, v in row.items() if k != "payload"},
        "cases": _read(rd / "cases.json", []),
        "progress": _read(rd / "progress.json", {}),
        "results": _read(rd / "results.json", {}),
        "events": store.events(task_id),
        "view_data": view_data(task_id),
        "manual_review": manual_review_view(task_id),
        "rerun_compare": _read(rd / "rerun_compare.json", {}),
        "stability_compare": _read(rd / "stability_compare.json", {}) or _build_stability(
            rd, _read(rd / "task.json", {}), _read(rd / "cases.json", []) or [],
            _read(rd / "results.json", {}) or {}),
        "report_url": "/tasks/%s/report" % task_id,
        "publication": (store.list_report_publications(task_id=task_id,
                                                       include_revoked=False) or [{}])[0],
    }


def _profile_base(name: str) -> str:
    m = re.match(r"^(.*)-v(\d+)$", str(name))
    return m.group(1) if m else str(name)


def _profile_index_path() -> Path:
    return Path(load_config()["paths"]["profiles"]) / "index.json"


def write_profile_index() -> dict:
    """重建 profile 版本索引；记录各版本 sha 和被任务引用次数。"""
    base = Path(load_config()["paths"]["profiles"])
    tasks = store.list_tasks()
    entries = []
    for p in sorted(base.glob("*.json")):
        if p.stem in ("index",):
            continue
        try:
            profile, _, _ = load_profile(p.stem)
            used = sum(1 for t in tasks
                       if (t.get("profile") == p.stem or
                           (t.get("payload") or {}).get("profile") == p.stem))
            entries.append({
                "name": p.stem,
                "base": _profile_base(p.stem),
                "version": profile.get("version", ""),
                "verdict_mode": profile.get("verdict_mode", "score"),
                "sha256": profile_sha256(p.stem),
                "used_by": used,
            })
        except Exception as e:
            entries.append({"name": p.stem, "base": _profile_base(p.stem), "error": str(e)})
    history = {}
    for e in entries:
        history.setdefault(e["base"], []).append({
            "name": e["name"], "version": e.get("version", ""),
            "sha256": e.get("sha256", ""), "used_by": e.get("used_by", 0),
        })
    for items in history.values():
        items.sort(key=lambda x: int(re.search(r"\d+", x["version"]).group(0))
                   if re.search(r"\d+", x["version"]) else 0, reverse=True)
    index = {
        "updated_at": store.now(),
        "profiles": entries,
        "history": history,
    }
    _write(_profile_index_path(), index)
    return index


def profiles_view():
    base = Path(load_config()["paths"]["profiles"])
    index = _read(_profile_index_path(), {}) or {}
    history = index.get("history") or {}
    usage = {x.get("name"): x.get("used_by", 0) for x in index.get("profiles", [])}
    out = []
    for p in sorted(base.glob("*.json")):
        if p.stem == "index":
            continue
        try:
            profile, _, _ = load_profile(p.stem)
            out.append({
                "name": p.stem,
                "base": _profile_base(p.stem),
                "version": profile.get("version", ""),
                "scene": profile.get("scene", ""),
                "verdict_mode": profile.get("verdict_mode", "score"),
                "principle": profile.get("principle", ""),
                "sha256": profile_sha256(p.stem),
                "dimensions": profile.get("dimensions", []),
                "thresholds": profile.get("thresholds", {}),
                "used_by": usage.get(p.stem, 0),
                "history": history.get(_profile_base(p.stem), []),
            })
        except Exception as e:
            out.append({"name": p.stem, "error": str(e)})
    return out


def create_profile(payload):
    """从零创建全新 profile；不覆盖已有文件。"""
    name = assert_profile_name(payload.get("name"))
    if profile_exists(name):
        raise ValueError("profile 已存在: %s" % name)
    mode = payload.get("verdict_mode", "score")
    if mode not in ("binary", "score"):
        raise ValueError("verdict_mode 必须是 binary 或 score")
    profile = {
        "name": name,
        "scene": payload.get("scene") or name,
        "version": payload.get("version") or "v1",
        "verdict_mode": mode,
        "principle": payload.get("principle", ""),
    }
    if mode == "binary":
        profile["verdicts"] = payload.get("verdicts") or [
            {"key": "pass", "label": "通过"},
            {"key": "fail", "label": "不通过"},
            {"key": "not_collected", "label": "未采集"},
        ]
        profile["report"] = payload.get("report") or {
            "group_by": "category",
            "show": ["qid", "category", "orig", "question", "expected", "verdict", "reason", "answer"],
        }
        profile["summary_lines"] = payload.get("summary_lines") or []
    else:
        profile["dimensions"] = payload.get("dimensions") or []
        profile["thresholds"] = payload.get("thresholds") or {"pass": 85, "conditional": 70}
        profile["deduction_hints"] = payload.get("deduction_hints") or {}
        profile["attribution"] = payload.get("attribution") or {}
    for key in ("note",):
        if key in payload:
            profile[key] = payload[key]
    sha = write_profile(name, profile)
    write_profile_index()
    return {"name": name, "version": profile["version"], "sha256": sha, "created": True}


def delete_profile(name):
    """删除未被任何任务使用的判卷标准版本。"""
    name = assert_profile_name(name)
    if not profile_exists(name):
        raise ValueError("判卷标准不存在: %s" % name)
    index = write_profile_index()
    used = next((x.get("used_by", 0) for x in index.get("profiles", [])
                 if x.get("name") == name), 0)
    if used:
        raise ValueError("该判卷标准仍被 %d 个任务使用，不能删除" % used)
    base = profiles_dir()
    removed = []
    for suffix in (".json", ".yaml", ".yml"):
        p = base / (name + suffix)
        if p.exists():
            p.unlink()
            removed.append(p.name)
    write_profile_index()
    return {"name": name, "deleted": True, "removed": removed}


def save_profile_version(name, payload):
    name = assert_profile_name(name)
    profile, _, _ = load_profile(name)
    errors = validate_profile(profile, name)
    if errors:
        raise ValueError("原 profile 校验失败: " + "; ".join(errors))
    m = re.match(r"^(.*)-v(\d+)$", name)
    base, num = (m.group(1), int(m.group(2))) if m else (name, 1)
    new_name = "%s-v%d" % (base, num + 1)
    while profile_exists(new_name):
        num += 1
        new_name = "%s-v%d" % (base, num + 1)
    updated = dict(profile)
    for key in ("scene", "version", "principle", "verdict_mode", "verdicts", "report",
                "summary_lines", "dimensions", "thresholds", "deduction_hints", "attribution", "note"):
        if key in payload:
            updated[key] = payload[key]
    updated["name"] = new_name
    updated["version"] = "v%d" % (num + 1)
    sha = write_profile(new_name, updated, overwrite=False)
    write_profile_index()
    return {"name": new_name, "version": updated["version"], "sha256": sha, "created": True}


start_background()
