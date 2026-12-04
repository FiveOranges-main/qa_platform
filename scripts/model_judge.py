# -*- coding: utf-8 -*-
"""模型判读与问法润色。

固定 system prompt（profile.principle）+ 固定 JSON schema + 结果校验器；
temperature 恒为 0；模型版本写入 task；判读前跑锚题校准集。
凭证从 model.api_key_env 指定的环境变量读取，不落盘。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from platform_config import load_config
from profile_utils import load_profile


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


def call_chat(messages, temperature=0):
    meta = model_meta()
    if not meta["api_url"]:
        raise ModelError("未配置 QA_MODEL_API_URL / model.api_url")
    provider = meta.get("provider", "openai")
    url, headers, payload = _build_request(provider, meta, messages)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    timeout = load_config()["model"].get("timeout", 120)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ModelError("模型调用失败: %s" % e)
    return _parse_response(provider, data)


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
    if mode == "binary":
        schema = ('{"items":[{"qid":"题号",'
                  '"verdict":"通过|不通过|未采集",'
                  '"reason":"判定依据"}]}')
        extra = "verdict 必须是 profile.verdicts 中允许的中文 label 之一。"
    else:
        dims = ", ".join('%s(%s~%s)' % (
            d["key"], d.get("min", 0), d.get("max", 0)) for d in profile.get("dimensions", []))
        schema = ('{"items":[{"qid":"题号","ask":"题面实际范围",%s,'
                  '"why":"总理由","issues":["扣分点"],"miss":["漏答要点"]}]}' % dims)
        thresholds = profile.get("thresholds", {})
        pass_line = thresholds.get("pass", 85)
        conditional = thresholds.get("conditional", 70)
        extra = ("每项必须在括号内给出的范围内打分；不要按默认 0~5 打分；"
                 "总分满分 %s，%s 分及以上通过，%s 分及以上有条件通过；"
                 "extra 只能取负数或 0；低于通过线的题 issues 不得为空；"
                 "如果找不到明确扣分点，issues 也要写“未找到明确扣分点，需人工复核”，不允许留空数组。"
                 % (sum(d.get("max", 0) for d in profile.get("dimensions", [])), pass_line, conditional))
    return ("你是 QA 判读者。唯一判定口径如下，不得引入外部口径：\n%s\n\n"
            "理解式评分：先读题面定范围，只评题面问到的内容；答了没问的不算缺陷，"
            "只有无依据补充才扣。每轮必须基于本轮答案重新判定，不能沿用历史结论。\n"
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


def judge(cases, results, profile):
    """返回 (judgements, meta)；judgements 可直接合并进 results.json。"""
    mode = profile.get("verdict_mode", "score")
    user = _user_payload(cases, results, profile)
    raw = call_chat([
        {"role": "system", "content": system_prompt(profile, mode)},
        {"role": "user", "content": user},
    ])
    items = _normalize_items(extract_json(raw), cases, profile)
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
    return items, model_meta()


def _compact_text(value):
    return re.sub(r"[\s,，]", "", str(value or "")).lower()


def run_anchor_calibration(profile, anchors_file=None, batch_size=None):
    """返回 (ok, detail)。未配置真实锚题时跳过并返回 ok=True + 说明。"""
    path = Path(anchors_file or load_config()["model"].get("anchors_file", ""))
    if not path.exists():
        return True, "未配置锚题文件，跳过校准"
    anchors = json.loads(path.read_text(encoding="utf-8"))
    cases = anchors.get("cases") or []
    real = [c for c in cases if c.get("qid") and not str(c["qid"]).startswith("<")
            and c.get("answer")]
    if not real:
        return True, "锚题文件仅为模板占位符，跳过校准"
    batch_size = int(batch_size or load_config()["model"].get("anchor_batch_size", 5) or len(real))
    items, meta = {}, {}
    for start in range(0, len(real), batch_size):
        chunk = real[start:start + batch_size]
        results = {c["qid"]: {"answer_text": c["answer"]} for c in chunk}
        try:
            chunk_items, meta = judge(chunk, results, profile)
        except ModelError as e:
            return False, "锚题第 %d-%d 题判读失败: %s" % (start + 1, start + len(chunk), e)
        items.update(chunk_items)
    for c in real:
        got = items.get(c["qid"], {})
        assert_spec = c.get("assert") or {}
        mode = profile.get("verdict_mode", "score")
        if mode == "binary":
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
    batches = (len(real) + batch_size - 1) // batch_size
    return True, "锚题 %d 题分 %d 批校准通过（model=%s version=%s）" % (
        len(real), batches, meta.get("name", ""), meta.get("version", ""))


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
    for qid, item in judgements.items():
        r = results.setdefault(qid, {})
        if profile.get("verdict_mode", "score") == "binary":
            r["verdict"] = item["verdict"]
            r["reason"] = item["reason"]
        else:
            for k, v in item.items():
                r[k] = v
            r["total"] = compute_total(profile, item)
        r["model_judged"] = True
    return results
