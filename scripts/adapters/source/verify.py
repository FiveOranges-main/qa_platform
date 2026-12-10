# -*- coding: utf-8 -*-
"""内置取数核验：分段合计、截断检测、字段溯源、空结果二次确认。"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_adapter, make_headers, session_ok  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.data, encoding="utf-8") as fh:
        data = json.load(fh)
    adapter = load_adapter(args.adapter)
    segments = data.get("segments") or []
    warnings, checks = [], {}

    segment_sum = sum(int(s.get("rows") or 0) for s in segments)
    raw = int(data.get("raw_rows") or 0)
    checks["segment_sum_ok"] = segment_sum == raw
    if segment_sum != raw:
        warnings.append("分段合计 %s ≠ 原始行数 %s" % (segment_sum, raw))

    capped = [s for s in segments if s.get("hit_cap")]
    checks["no_truncation"] = not capped
    if capped:
        warnings.append("%d 段命中上限，可能未拉全" % len(capped))

    dedup_rows = int(data.get("dedup_rows") or 0)
    checks["dedup_ok"] = dedup_rows <= raw
    ratio = dedup_rows / raw if raw else 0
    if len(segments) > 1 and ratio < 0.5:
        warnings.append("去重后仅剩 %.0f%%，检查 dedup_key 是否选错" % (ratio * 100))

    checks["empty_recheck"] = "not_needed"
    if raw == 0:
        try:
            ok, detail = session_ok(adapter, make_headers(adapter), adapter["base_url"])
            if ok:
                checks["empty_recheck"] = "session_ok_empty_is_real"
            else:
                checks["empty_recheck"] = "session_dead"
                warnings.append("零行且会话自检失败 —— 空结果可能是假空")
        except Exception as e:
            checks["empty_recheck"] = "skipped"
            warnings.append("无法二次确认: %s" % e)

    checks["fields_recorded"] = bool(data.get("fields"))
    checks["filter_field_recorded"] = bool(data.get("filter_field"))
    if not checks["filter_field_recorded"]:
        warnings.append("未记录过滤字段 —— 无法证明口径正确")

    manifest = {
        "site": data.get("site"), "object": data.get("object"),
        "form_id": data.get("form_id"), "adapter": os.path.basename(args.adapter),
        "filter": data.get("filter"), "filter_field": data.get("filter_field"),
        "filter_confirmed_by": "user (--filter-confirmed at fetch)",
        "fields": data.get("fields"), "dedup_key": data.get("dedup_key"),
        "counts": {"raw_rows": raw, "dedup_rows": dedup_rows,
                   "segments": len(segments)},
        "segments": [{"slice": s.get("slice"), "rows": s.get("rows"),
                      "hit_cap": s.get("hit_cap")} for s in segments],
        "checks": checks, "warnings": warnings,
        "verdict": "通过" if not warnings else "有告警",
        "auth_env": adapter.get("auth_env"),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print("[核验] %s" % manifest["verdict"])
    for key, value in checks.items():
        print("  %s: %s" % (key, value))
    for warning in warnings:
        print("  ! %s" % warning)
    print("manifest 保存 %s" % args.out)


if __name__ == "__main__":
    main()
