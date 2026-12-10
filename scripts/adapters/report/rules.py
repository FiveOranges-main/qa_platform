# -*- coding: utf-8 -*-
"""内置报告规则：扣分计算与扣分点维度归属。"""
from __future__ import annotations


def loss_of(qid, key, mx, mn, scores):
    """返回某维度扣分；兼容正向维度和负向扣分项。"""
    value = (scores.get(key, 0) if isinstance(scores, dict) else 0)
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = 0.0
    if mx in (None, 0):
        return max(0.0, -value)
    return max(0.0, float(mx) - value)


def classify(issue, profile):
    """按 profile.attribution 关键词把扣分点归到某个维度。"""
    attribution = (profile or {}).get("attribution") or {}
    dims = (profile or {}).get("dimensions") or []
    text = str(issue or "")
    for dim in dims:
        key = dim.get("key")
        keywords = attribution.get(key) or []
        if any(str(word) in text for word in keywords if word):
            return key
    return dims[0].get("key", "") if dims else ""


def why_phrase(why, keywords, fallback="", limit=50):
    """从评分说明中截取含关键词的短句。"""
    import re
    text = str(why or "")
    for part in re.split(r"[。；，]", text):
        if any(str(word) in part for word in (keywords or []) if word):
            return part.strip().lstrip("但扣分：，、 ")[:limit]
    return fallback
