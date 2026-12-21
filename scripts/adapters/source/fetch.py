# -*- coding: utf-8 -*-
"""内置配置驱动取数引擎：会话自检 → 分段 → offset 翻页 → 去重 → 落盘。"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import detect_error, http, load_adapter, make_headers, session_ok  # noqa: E402


def fetch_segment(adapter, headers, form_id, fields, filt, offset, limit):
    url = adapter["base_url"] + adapter.get("api_path", "")
    body = {"data": {"FormId": form_id, "FieldKeys": ",".join(fields),
                     "FilterString": filt, "OrderString": "",
                     "TopRowCount": limit, "StartRow": offset,
                     "Limit": limit, "SubSystemId": ""}}
    status, response_headers, text = http("POST", url, headers, json.dumps(body))
    err, code, action = detect_error(text, adapter)
    if err:
        return None, err, code, action
    try:
        rows = [x for x in json.loads(text) if isinstance(x, list)]
    except Exception as e:
        return None, "parse error: %s" % e, None, "stop"
    return rows, None, None, None


def build_slices(adapter, base_filter, obj=None):
    pagination = dict(adapter.get("pagination") or {})
    if obj:
        for key in ("slice_by", "slice_field", "slice_years"):
            if key in obj:
                pagination[key] = obj[key]
    style = pagination.get("slice_by", "none")
    if style == "none":
        return [("all", base_filter or "")]
    if style == "month":
        field = pagination.get("slice_field", "FDate")
        years = pagination.get("slice_years", [2024, 2025, 2026])
        result = []
        for year in years:
            for month in range(1, 13):
                start = "%04d-%02d" % (year, month)
                next_year, next_month = year, month + 1
                if next_month > 12:
                    next_month, next_year = 1, year + 1
                high = "%04d-%02d-01" % (next_year, next_month)
                filt = "%s >= '%s-01' and %s < '%s'" % (field, start, field, high)
                if base_filter:
                    filt = "(%s) and %s" % (base_filter, filt)
                result.append((start, filt))
        return result
    if style == "category":
        categories = pagination.get("categories") or []
        field = pagination.get("slice_field", "FDocumentStatus")
        return [(str(cat), "(%s) and %s='%s'" % (base_filter, field, cat)
                 if base_filter else "%s='%s'" % (field, cat)) for cat in categories]
    return [("all", base_filter or "")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--object", required=True)
    parser.add_argument("--filter", default="")
    parser.add_argument("--filter-confirmed", action="store_true")
    parser.add_argument("--out", required=True)
    parser.add_argument("--cap", type=int, default=0)
    parser.add_argument("--base-url", default="")
    args = parser.parse_args()

    adapter = load_adapter(args.adapter)
    if args.base_url:
        adapter["base_url"] = args.base_url
    obj = (adapter.get("objects") or {}).get(args.object)
    if not obj:
        print("!! 无对象 %s" % args.object)
        sys.exit(3)
    filter_field = obj.get("filter_field")
    print("[过滤字段] %s" % filter_field)
    if not args.filter_confirmed:
        print("!! 请确认过滤字段口径后加 --filter-confirmed 重跑")
        sys.exit(4)

    headers = make_headers(adapter)
    ok, detail = session_ok(adapter, headers, adapter["base_url"])
    print("[会话自检] %s: %s" % ("通过" if ok else "失败", detail))
    if not ok:
        sys.exit(2)

    cap = args.cap or (adapter.get("pagination") or {}).get("hard_cap_hint", 1000)
    fields = obj["fields"]
    dedup = obj.get("dedup_key", fields[0])
    slices = build_slices(adapter, args.filter, obj)
    print("[分段] %d 段 | 单段上限 %s | dedup_key=%s" % (len(slices), cap, dedup))

    all_rows, segment_records = [], []
    for label, filt in slices:
        offset, rows_in_segment, hit_cap = 0, [], False
        while True:
            rows, err, code, action = fetch_segment(
                adapter, headers, obj["form_id"], fields, filt, offset, cap)
            if err:
                print("  [%s] 失败 %s: %s" % (label, code or "", err))
                if code == "BUDGET_EXCEEDED":
                    sys.exit(4)
                if action == "stop":
                    sys.exit(5)
                break
            rows_in_segment.extend(rows)
            if len(rows) >= cap:
                hit_cap = True
                offset += cap
            else:
                break
        all_rows.extend(rows_in_segment)
        segment_records.append({"slice": label, "filter": filt,
                                "rows": len(rows_in_segment), "hit_cap": hit_cap})
        print("  [%s] %d 行" % (label, len(rows_in_segment)))

    seen = {}
    for row in all_rows:
        try:
            key = row[fields.index(dedup)] if dedup in fields else row[0]
        except Exception:
            key = str(row[0])
        seen.setdefault(str(key), row)
    unique = list(seen.values())
    print("[合计] 原始 %d 行 → 去重 %d 个" % (len(all_rows), len(unique)))

    payload = {
        "site": adapter.get("site"), "object": args.object, "form_id": obj["form_id"],
        "filter": args.filter, "filter_field": filter_field,
        "fields": fields, "dedup_key": dedup,
        "raw_rows": len(all_rows), "dedup_rows": len(unique),
        "segments": segment_records, "rows": unique,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("保存 %s" % args.out)


if __name__ == "__main__":
    main()
