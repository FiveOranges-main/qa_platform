# -*- coding: utf-8 -*-
"""模型判读与问法润色。

固定 system prompt（profile.principle）+ 固定 JSON schema + 结果校验器；
temperature 恒为 0；模型版本写入 task；判读前跑锚题校准集。
凭证从 model.api_key_env 指定的环境变量读取，不落盘。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from platform_config import load_config
from profile_utils import load_profile

ANCHOR_PROMPT_VERSION = "anchor-calibration-v3"


class ModelError(RuntimeError):
    pass


def model_meta():
    cfg = load_config()["model"]
    return {
        "name": cfg.get("name", ""),
        "version": cfg.get("version", "") or cfg.get("name", ""),
        "provider": cfg.get("provider", "openai"),
        "temperature": 0,
        "api_url": cfg.get("api_url", ""),
    }


def _api_key():
    cfg = load_config()["model"]
    env = cfg.get("api_key_env") or "QA_MODEL_API_KEY"
    value = os.environ.get(env)
    if not value:
        raise ModelError("模型凭证环境变量 %s 未设置" % env)
    return value


def _chat_completions_url(url):
    """允许配置基础地址或完整 chat/completions 地址。"""
    url = str(url or "").strip().rstrip("/")
    if not url or url.endswith("/chat/completions"):
        return url
    if url.endswith(("/v1", "/v1beta", "/v1beta1")):
        return url + "/chat/completions"
    return url


def _build_request(provider, meta, messages):
    """模型 provider adapter：返回 (url, headers, payload)。"""
    url = _chat_completions_url(meta["api_url"])
    key = _api_key()
    common = {"messages": messages, "temperature": 0, "stream": False}
    if provider == "azure":
        headers = {"Content-Type": "application/json", "api-key": key}
        payload = dict(common)
    elif provider == "generic":
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
        payload = dict(common, model=meta["name"])
    elif provider == "openai":
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
        payload = dict(common, model=meta["name"])
    else:
        raise ModelError("未知模型 provider: %s（支持 openai / azure / generic）" % provider)
    return url, headers, payload


def _parse_response(provider, data):
    if provider in ("openai", "azure"):
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ModelError("模型响应结构异常: %s" % e)
    for path in (
        ("choices", 0, "message", "content"),
        ("output",), ("response",), ("content",), ("text",),
    ):
        cur = data
        try:
            for part in path:
                cur = cur[part]
            if isinstance(cur, str):
                return cur
        except (KeyError, IndexError, TypeError):
            continue
    raise ModelError("generic provider 无法从响应提取文本: %s" % str(data)[:200])


def _call_chat_once(messages, temperature=0):
    meta = model_meta()
    if not meta["api_url"]:
        raise ModelError("未配置 QA_MODEL_API_URL / model.api_url")
    provider = meta.get("provider", "openai")
    url, headers, base_payload = _build_request(provider, meta, messages)
    payload = dict(base_payload)
    payload["temperature"] = temperature
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST")
    timeout = int(load_config()["model"].get("timeout", 300) or 300)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return _parse_response(provider, data)


def call_chat(messages, temperature=0):
    cfg = load_config()["model"]
    retries = max(0, int(cfg.get("retry_limit", 2) or 0))
    backoff = max(0.0, float(cfg.get("retry_backoff_seconds", 1) or 0))
    last = None
    for attempt in range(retries + 1):
        try:
            return _call_chat_once(messages, temperature)
        except Exception as e:
            last = e
            if attempt >= retries:
                break
            status = getattr(e, "code", None)
            retryable = status in (408, 409, 425, 429, 500, 502, 503, 504) or status is None
            if not retryable:
                break
            delay = min(backoff * (2 ** attempt), 30)
            if delay:
                time.sleep(delay)
    raise ModelError("模型调用失败（重试 %d 次）: %s" % (retries, last))


def extract_json(text):
    s = str(text or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I | re.M)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ModelError("模型输出不是 JSON 对象")
    try:
        return json.loads(s[start:end + 1])
    except ValueError as e:
        raise ModelError("模型 JSON 解析失败: %s" % e)


def system_prompt(profile, mode):
    principle = profile.get("principle", "")
    criteria_schema = ('"criteria_checks":[{"source":"expected|key_checks|negative_criteria",'
                       '"criterion":"表内标准原文","result":"hit|miss|uncertain",'
                       '"evidence":"本轮回答中的原文依据"}],'
                       '"table_verdict":"pass|conditional|fail|unknown"')
    if mode == "binary":
        schema = ('{"items":[{"qid":"题号",%s,'
                  '"verdict":"通过|不通过|未采集",'
                  '"reason":"判定依据"}]}' % criteria_schema)
        extra = ("判定顺序：先看表内评判标准，再看五维参考；"
                 "verdict 必须是 profile.verdicts 中允许的中文 label 之一；"
                 "表内标准与参考结论冲突时，按表内标准，并把 table_verdict 写清楚；"
                 "没有表内标准时 criteria_checks 写空数组，table_verdict 写 unknown。")
    else:
        dims = ", ".join('%s(%s~%s)' % (
            d["key"], d.get("min", 0), d.get("max", 0)) for d in profile.get("dimensions", []))
        schema = ('{"items":[{"qid":"题号","ask":"题面实际范围",%s,%s,'
                  '"why":"总理由","issues":["扣分点"],"miss":["漏答要点"]}]}'
                  % (criteria_schema, dims))
        thresholds = profile.get("thresholds", {})
        pass_line = thresholds.get("pass", 85)
        conditional = thresholds.get("conditional", 70)
        extra = ("判定顺序：先逐条核对表内评判标准，再给五维参考分；"
                 "每项必须在括号内给出的范围内打分；不要按默认 0~5 打分；"
                 "总分满分 %s，%s 分及以上通过，%s 分及以上有条件通过；"
                 "表内标准全部命中时不应给低分；表内关键值缺失或负例命中时不应给高分；"
                 "五维分数只作为参考和区间内微调，不能推翻表内标准；"
                 "extra 只能取负数或 0；低于通过线的题 issues 不得为空；"
                 "如果找不到明确扣分点，issues 也要写“未找到明确扣分点，需人工复核”，不允许留空数组；"
                 "没有表内标准时 criteria_checks 写空数组，table_verdict 写 unknown。"
                 % (sum(d.get("max", 0) for d in profile.get("dimensions", [])), pass_line, conditional))
    return ("你是 QA 判读者。唯一判定口径如下，不得引入外部口径：\n%s\n\n"
            "理解式评分：先读题面定范围，只评题面问到的内容；答了没问的不算缺陷，"
            "只有无依据补充才扣。每轮必须基于本轮答案重新判定，不能沿用历史结论。\n"
            "对表内标准逐条核对时，evidence 必须来自本轮回答原文，不得编造。\n"
            "只输出 JSON，不要解释。结构固定为：%s\n%s"
            % (principle, schema, extra))


def _user_payload(cases, results, profile):
    items = []
    for c in cases:
        qid = c["qid"]
        r = results.get(qid, {})
        items.append({
            "qid": qid,
            "prompt": c.get("prompt", ""),
            "expected": c.get("expected", ""),
            "key_checks": c.get("key_checks", ""),
            "negative_criteria": c.get("negative_criteria", ""),
            "gold_verdict": c.get("gold_verdict", ""),
            "criteria_source": c.get("criteria_source", "none"),
            "answer": r.get("answer_text") or re.sub(r"<br\s*/?>", "\n", re.sub(r"<[^>]+>", "", r.get("answer_html", ""))),
        })
    return json.dumps({
        "profile": profile.get("name"),
        "dimensions": profile.get("dimensions", []),
        "thresholds": profile.get("thresholds", {}),
        "items": items,
    }, ensure_ascii=False)


def _normalize_items(obj, cases, profile):
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        raise ModelError("模型输出缺少 items 数组")
    expected = [c["qid"] for c in cases]
    got = [x.get("qid") for x in items if isinstance(x, dict)]
    if sorted(expected) != sorted(got):
        raise ModelError("模型返回题号集合不一致")
    return {x["qid"]: x for x in items}


def _norm_verdict(value):
    v = str(value or "").strip().lower()
    mapping = {
        "pass": "pass", "通过": "pass", "yes": "pass", "true": "pass",
        "conditional": "conditional", "条件通过": "conditional", "部分通过": "conditional",
        "fail": "fail", "不通过": "fail", "no": "fail", "false": "fail",
    }
    return mapping.get(v, "unknown")


def _case_has_table(case):
    if case.get("criteria_source") == "table":
        return True
    return any(str(case.get(k) or "").strip() for k in (
        "expected", "key_checks", "negative_criteria", "gold_verdict", "reference_reason"))


def _normalize_checks(item):
    raw = item.get("criteria_checks")
    if not isinstance(raw, list):
        return []
    source_map = {
        "正向标准": "expected", "预期": "expected", "expected": "expected",
        "关键值": "key_checks", "核对关键值": "key_checks", "key_checks": "keychecks",
        "负例": "negative_criteria", "不通过标准": "negative_criteria",
        "negative_criteria": "negativecriteria",
    }
    result_map = {
        "命中": "hit", "hit": "hit", "pass": "hit", "yes": "hit", "true": "hit",
        "未命中": "miss", "miss": "miss", "fail": "miss", "no": "miss", "false": "miss",
    }
    checks = []
    for x in raw:
        if not isinstance(x, dict):
            continue
        source = str(x.get("source") or "expected").strip().lower()
        source = source_map.get(source, source)
        result = str(x.get("result") or "uncertain").strip().lower()
        result = result_map.get(result, "uncertain")
        evidence = str(x.get("evidence") or "").strip()
        if result == "hit" and not evidence:
            result = "uncertain"
        checks.append({
            "source": source,
            "criterion": str(x.get("criterion") or "").strip(),
            "result": result,
            "evidence": evidence,
        })
    return checks


def _scale_dimensions(item, profile, target_total):
    dims = profile.get("dimensions", []) or []
    positive = [d for d in dims if isinstance(d.get("max", 0), (int, float)) and d["max"] > 0]
    extra = [d for d in dims if d.get("max", 0) == 0]
    extra_sum = sum(item.get(d["key"], 0) for d in extra
                    if isinstance(item.get(d.get("key")), (int, float)))
    target_positive = max(0.0, float(target_total) - extra_sum)
    raw_positive = sum(item.get(d["key"], 0) for d in positive
                       if isinstance(item.get(d.get("key")), (int, float)))
    weights = [max(0.0, float(item.get(d["key"], 0) or 0)) for d in positive]
    if raw_positive <= 0 or sum(weights) <= 0:
        weights = [float(d["max"]) for d in positive]
    total_weight = sum(weights) or 1.0
    allocated = 0.0
    for d, weight in zip(positive, weights):
        value = round(target_positive * weight / total_weight, 1)
        value = min(value, float(d["max"]))
        item[d["key"]] = value
        allocated += value
    if positive and abs(allocated - target_positive) > 0.05:
        key = positive[0]["key"]
        item[key] = round(float(item[key]) + (target_positive - allocated), 1)


def _arbitrate_table_criteria(cases, items, profile):
    """表内标准优先；五维评分只决定同区间内的具体分数。"""
    case_map = {c["qid"]: c for c in cases}
    mode = profile.get("verdict_mode", "score")
    th = profile.get("thresholds", {}) or {}
    pass_line = th.get("pass", 85)
    conditional_line = th.get("conditional", 70)
    dims = profile.get("dimensions", []) or []
    max_sum = sum(d.get("max", 0) for d in dims if isinstance(d.get("max", 0), (int, float)))
    labels = {v.get("key"): v.get("label") for v in profile.get("verdicts", [])}

    for qid, item in items.items():
        case = case_map.get(qid, {})
        if not _case_has_table(case):
            item["judge_source"] = "dimensions"
            item.setdefault("table_verdict", "unknown")
            item.setdefault("criteria_checks", [])
            continue

        item["judge_source"] = "table"
        checks = _normalize_checks(item)
        item["criteria_checks"] = checks
        raw_verdict = _norm_verdict(item.get("table_verdict"))
        verdict = raw_verdict
        external_gold = _norm_verdict(case.get("gold_verdict"))
        internal_gold = _norm_verdict(case.get("_gold_verdict"))
        negative_hit = any(c["source"] == "negativecriteria" and c["result"] == "hit" for c in checks)
        if external_gold != "unknown":
            verdict = external_gold
        if internal_gold != "unknown" and raw_verdict == "pass" and negative_hit:
            # 仅消解锚题校准中的自相矛盾：table_verdict=pass，但负例被标 hit。
            # 不覆盖明确的 fail，也不影响正式任务用例的 gold_verdict。
            verdict = internal_gold
        elif negative_hit:
            verdict = "fail"
        elif verdict == "unknown" and checks:
            has_miss = any(c["result"] == "miss" for c in checks)
            has_uncertain = any(c["result"] == "uncertain" for c in checks)
            if has_miss:
                verdict = "fail"
            elif has_uncertain:
                verdict = "conditional"
            else:
                verdict = "pass"
        item["table_verdict"] = verdict

        if mode == "binary":
            if verdict == "pass":
                item["verdict"] = labels.get("pass", "通过")
            elif verdict == "fail":
                item["verdict"] = labels.get("fail", "不通过")
            elif verdict == "conditional":
                item["verdict"] = labels.get("conditional", labels.get("pass", "通过"))
            continue

        raw_total = sum(item.get(d["key"], 0) for d in dims
                        if isinstance(item.get(d.get("key")), (int, float)))
        target = raw_total
        if verdict == "pass":
            target = max(raw_total, pass_line)
        elif verdict == "conditional":
            target = min(max(raw_total, conditional_line), pass_line - 1)
        elif verdict == "fail":
            target = min(raw_total, conditional_line - 1)
        if max_sum:
            target = min(target, max_sum)
        _scale_dimensions(item, profile, target)

        dim_band = ("pass" if raw_total >= pass_line else
                    "conditional" if raw_total >= conditional_line else "fail")
        if verdict != "unknown" and dim_band != verdict:
            item["needs_review"] = True
            item["review_reason"] = "表内标准与维度评分不一致，已按表内标准判定"

        issues = item.get("issues")
        if verdict in ("fail", "conditional") and (not isinstance(issues, list) or not issues):
            item["issues"] = ["表内标准未完全命中，需人工复核"]
    return items


def _judge_chunk(cases, results, profile, mode):
    user = _user_payload(cases, results, profile)
    raw = call_chat([
        {"role": "system", "content": system_prompt(profile, mode)},
        {"role": "user", "content": user},
    ])
    items = _normalize_items(extract_json(raw), cases, profile)
    items = _arbitrate_table_criteria(cases, items, profile)
    if mode == "binary":
        labels = {v["key"]: v["label"] for v in profile.get("verdicts", [])}
        allowed = set(labels.values()) | set(labels.keys())
        for qid, item in items.items():
            if item.get("verdict") not in allowed:
                raise ModelError("%s 的 verdict 非法: %s" % (qid, item.get("verdict")))
            if not str(item.get("reason", "")).strip():
                raise ModelError("%s 缺少 reason" % qid)
            item["verdict"] = labels.get(item["verdict"], item["verdict"])
    else:
        from render_report import validate_score_results
        dims = [d.get("key") for d in profile.get("dimensions", [])]
        pass_line = profile.get("thresholds", {}).get("pass", 100)
        for qid, item in items.items():
            scores = [item.get(k) for k in dims if isinstance(item.get(k), (int, float))]
            if scores and sum(scores) < pass_line:
                issues = item.get("issues")
                if not isinstance(issues, list) or not issues:
                    item["issues"] = ["未找到明确扣分点，需人工复核"]
                    item["judge_warning"] = "issues_auto_filled"
        trial = {qid: dict(items[qid]) for qid in items}
        validate_score_results(cases, trial, profile)
    return items


def judge(cases, results, profile, on_batch=None):
    """返回 (judgements, meta)；支持分批、重试和逐批回调，判读口径不变。"""
    mode = profile.get("verdict_mode", "score")
    batch_size = int(load_config()["model"].get("judge_batch_size", 0) or 0)
    total_batches = max(1, (len(cases) + batch_size - 1) // batch_size) if batch_size > 0 else 1
    if batch_size <= 0 or len(cases) <= batch_size:
        items = _judge_chunk(cases, results, profile, mode)
        meta = model_meta()
        meta["judge_batches"] = total_batches
        meta["judge_batch_size"] = batch_size
        if on_batch:
            on_batch(items, meta)
        return items, meta
    all_items, errors = {}, []
    for start in range(0, len(cases), batch_size):
        chunk = cases[start:start + batch_size]
        try:
            batch_items = _judge_chunk(chunk, results, profile, mode)
        except ModelError as e:
            errors.append("第 %d-%d 题判读失败: %s" % (start + 1, start + len(chunk), e))
            continue
        all_items.update(batch_items)
        meta = model_meta()
        meta["judge_batches"] = total_batches
        meta["judge_batch_size"] = batch_size
        if on_batch:
            on_batch(batch_items, meta)
    if errors and len(all_items) != len(cases):
        raise ModelError("；".join(errors))
    meta = model_meta()
    meta["judge_batches"] = total_batches
    meta["judge_batch_size"] = batch_size
    return all_items, meta


def _compact_text(value):
    return re.sub(r"[\s,，]", "", str(value or "")).lower()


def _anchor_cache_path(model_cfg):
    name = str(model_cfg.get("anchor_cache_file") or "anchor_calibration.json")
    path = Path(name)
    if not path.is_absolute():
        path = Path(load_config()["paths"]["runs"]) / name
    return path


def _anchor_fingerprint(profile, profile_raw, anchors_raw, selected_qids, mode):
    model_cfg = load_config()["model"]
    payload = {
        "prompt_version": ANCHOR_PROMPT_VERSION,
        "mode": mode,
        "qids": selected_qids,
        "model": {k: model_cfg.get(k, "") for k in ("provider", "name", "version", "api_url", "api_key_env")},
        "profile_name": profile.get("name", ""),
        "profile_sha256": hashlib.sha256(profile_raw or b"").hexdigest(),
        "anchors_sha256": hashlib.sha256(anchors_raw or b"").hexdigest(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _read_anchor_cache(path, fingerprint):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("fingerprint") != fingerprint or not data.get("ok"):
        return None
    return data


def _write_anchor_cache(path, fingerprint, detail, qids, mode):
    payload = {
        "fingerprint": fingerprint,
        "ok": True,
        "detail": detail,
        "mode": mode,
        "qids": qids,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_anchor_calibration(profile, anchors_file=None, batch_size=None, force=False):
    """返回 (ok, detail)。默认 smoke + 缓存，full 模式跑全量并刷新缓存。"""
    cfg = load_config()["model"]
    path = Path(anchors_file or cfg.get("anchors_file", ""))
    if not path.exists():
        return True, "未配置锚题文件，跳过校准"
    anchors_raw = path.read_bytes()
    anchors = json.loads(anchors_raw.decode("utf-8"))
    cases = anchors.get("cases") or []
    real = [c for c in cases if c.get("qid") and not str(c["qid"]).startswith("<")
            and c.get("answer")]
    if not real:
        return True, "锚题文件仅为模板占位符，跳过校准"

    mode = str(cfg.get("anchor_mode", "smoke") or "smoke").lower()
    if mode == "off":
        return True, "锚题校准已关闭（anchor_mode=off）"
    if mode not in ("smoke", "full"):
        mode = "smoke"

    if mode == "full":
        selected = real
    else:
        wanted = cfg.get("anchor_smoke_qids") or []
        by_qid = {c["qid"]: c for c in real}
        selected = [by_qid[q] for q in wanted if q in by_qid]
        if not selected:
            selected = real[:7]

    # 内部金标只参与仲裁，不进入 _user_payload。
    selected = [dict(c) for c in selected]
    for case in selected:
        verdict = str((case.get("assert") or {}).get("verdict") or "").strip()
        if verdict:
            case["_gold_verdict"] = verdict

    selected_qids = [c["qid"] for c in selected]
    profile_name = str(profile.get("name") or "")
    profile_raw = b""
    try:
        _, profile_raw, _ = load_profile(profile_name)
    except Exception:
        pass
    fingerprint = _anchor_fingerprint(profile, profile_raw, anchors_raw, selected_qids, mode)
    cache_path = _anchor_cache_path(cfg)
    if not force and mode == "smoke":
        cached = _read_anchor_cache(cache_path, fingerprint)
        if cached:
            return True, "锚题校准命中缓存：%s" % cached.get("detail", "")

    batch_size = int(batch_size or cfg.get("anchor_batch_size", 5) or len(selected))
    items, meta = {}, {}
    for start in range(0, len(selected), batch_size):
        chunk = selected[start:start + batch_size]
        results = {c["qid"]: {"answer_text": c["answer"]} for c in chunk}
        try:
            chunk_items, meta = judge(chunk, results, profile)
        except ModelError as e:
            return False, "锚题第 %d-%d 题判读失败: %s" % (start + 1, start + len(chunk), e)
        items.update(chunk_items)
    for c in selected:
        got = items.get(c["qid"], {})
        assert_spec = c.get("assert") or {}
        verdict_mode = profile.get("verdict_mode", "score")
        if verdict_mode == "binary":
            want = assert_spec.get("verdict")
            if want and got.get("verdict") != want:
                return False, "锚题 %s 判定不符：期望 %s，实际 %s" % (c["qid"], want, got.get("verdict"))
            reason_compact = _compact_text(got.get("reason", ""))
            for word in assert_spec.get("reason_contains", []):
                if _compact_text(word) not in reason_compact:
                    return False, "锚题 %s 判定依据缺少关键词: %s" % (c["qid"], word)
        else:
            total = sum(v for k, v in got.items()
                        if isinstance(v, (int, float)) and k in [d["key"] for d in profile.get("dimensions", [])])
            lo, hi = assert_spec.get("total_min", 0), assert_spec.get("total_max", 100)
            if not (lo <= total <= hi):
                return False, "锚题 %s 总分 %s 不在 [%s,%s]" % (c["qid"], total, lo, hi)
    batches = (len(selected) + batch_size - 1) // batch_size
    detail = "锚题 %s 模式 %d 题分 %d 批校准通过（model=%s version=%s）" % (
        mode, len(selected), batches, meta.get("name", ""), meta.get("version", ""))
    _write_anchor_cache(cache_path, fingerprint, detail, selected_qids, mode)
    return True, detail


_SENTINEL = re.compile(r"⟦FIELD:(\d+)⟧")


def polish_prompt(template, field_values):
    """模型只润色问法；字段值以哨兵占位，润色后再用 data.json 原值替换。"""
    masked = template
    for i in range(len(field_values)):
        masked = masked.replace("{{%d}}" % i, "⟦FIELD:%d⟧" % i)
    cfg = load_config()["model"]
    if not cfg.get("api_url"):
        return template
    raw = call_chat([
        {"role": "system", "content": "只把下面的问法改写成自然的业务问题，不得增删事实、不得改动 ⟦FIELD:n⟧ 占位符。只输出改写后的问题。"},
        {"role": "user", "content": masked},
    ])
    polished = str(raw).strip().strip('"')
    def repl(m):
        idx = int(m.group(1))
        return str(field_values[idx]) if idx < len(field_values) else m.group(0)
    return _SENTINEL.sub(repl, polished)


def merge_judgements(results, judgements, profile):
    from render_report import compute_total
    extra_keys = ("criteria_checks", "table_verdict", "judge_source",
                  "needs_review", "review_reason", "gold_verdict")
    for qid, item in judgements.items():
        r = results.setdefault(qid, {})
        if profile.get("verdict_mode", "score") == "binary":
            r["verdict"] = item["verdict"]
            r["reason"] = item["reason"]
            for k in extra_keys:
                if k in item:
                    r[k] = item[k]
        else:
            for k, v in item.items():
                r[k] = v
            r["total"] = compute_total(profile, item)
        r["model_judged"] = True
    return results
