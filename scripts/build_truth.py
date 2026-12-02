# -*- coding: utf-8 -*-
"""从 web-data-fetch 的 data.json 构造预期要点，并逐字段记录溯源。"""
from __future__ import annotations

import json
import re
from pathlib import Path

_PLACEHOLDER = re.compile(r"\{\{(\d+)\}\}")


def row_to_dict(data, row):
    fields = data.get("fields", [])
    if isinstance(row, dict):
        return {k: row.get(k, "") for k in fields} | row
    return {field: row[i] if i < len(row) else "" for i, field in enumerate(fields)}


def format_with_fields(template, values):
    return _PLACEHOLDER.sub(lambda m: str(values[int(m.group(1))]) if int(m.group(1)) < len(values) else "", template)


def build_truth(data, row, template):
    """返回 (expected_html, source_fields, trace)。所有值仅来自 data.json 的行。"""
    mapping = row_to_dict(data, row)
    fields = template.get("fields") or []
    values = [mapping.get(f, "") for f in fields]
    expected = format_with_fields(template.get("expected", ""), values)
    trace = [{"field": f, "value": v, "source": "data.json"} for f, v in zip(fields, values)]
    return expected, list(fields), trace


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--template", required=True, help="模板对象 JSON 文件")
    ap.add_argument("--row-index", type=int, default=0)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    data = json.loads(Path(a.data).read_text(encoding="utf-8"))
    template = json.loads(Path(a.template).read_text(encoding="utf-8"))
    rows = data.get("rows", [])
    if a.row_index >= len(rows):
        raise SystemExit("row-index 越界")
    expected, fields, trace = build_truth(data, rows[a.row_index], template)
    payload = {"expected": expected, "source_fields": fields, "trace": trace}
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
