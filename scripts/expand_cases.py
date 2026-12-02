# -*- coding: utf-8 -*-
"""取数拓展生成器：模板 × data.json 数据行 → 可溯源用例 → 去重 → 人工闸门 → 合并。

模板是配置不是代码；模型只做问法润色，字段值始终来自 data.json。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from build_truth import build_truth, format_with_fields, row_to_dict
from dedup_cases import dedup
from review_gate import apply_queue, build_queue


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _slug(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", str(text)).strip("-") or "tpl"


def generate(data, templates, target_count=50, dedup_threshold=0.9,
             filter_field_confirmed=False, polish=False):
    if not filter_field_confirmed:
        raise RuntimeError("filter_field_confirmed=false，任务必须停在 WAIT_CONFIRM")
    data_field = data.get("filter_field")
    for t in templates:
        t_field = t.get("filter_field")
        if data_field and t_field and data_field != t_field:
            raise RuntimeError("模板过滤字段 %s 与 data.json 的 %s 不一致" % (t_field, data_field))

    rows = data.get("rows", [])
    candidates = []
    for t in templates:
        fields = t.get("fields") or []
        for idx, row in enumerate(rows):
            expected, source_fields, trace = build_truth(data, row, t)
            mapping = row_to_dict(data, row)
            values = [mapping.get(f, "") for f in fields]
            prompt_tpl = t.get("prompt", "")
            if polish:
                from model_judge import polish_prompt
                prompt = polish_prompt(prompt_tpl, values)
            else:
                prompt = format_with_fields(prompt_tpl, values)
            seed = "%s|%s|%s" % (t.get("id", ""), idx, "|".join(str(v) for v in values))
            qid = "EX-%s-%s" % (_slug(t.get("id", "tpl"))[:16],
                                hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8])
            candidates.append({
                "qid": qid,
                "category": t.get("category", "拓展"),
                "orig": t.get("id", ""),
                "prompt": prompt,
                "expected": expected,
                "source": "expanded",
                "source_field": source_fields,
                "trace": trace,
                "reason": t.get("reason", ""),
                "filter_field": data_field,
                "row_index": idx,
            })

    kept, removed = dedup(candidates, dedup_threshold)
    kept = kept[:target_count] if target_count and target_count > 0 else kept
    manifest = {
        "filter_field": data_field,
        "filter_field_confirmed": True,
        "target_count": target_count,
        "dedup_threshold": dedup_threshold,
        "raw_rows": data.get("raw_rows", len(rows)),
        "dedup_rows": data.get("dedup_rows", len(rows)),
        "generated": len(candidates),
        "kept": len(kept),
        "dedup_removed": len(removed),
        "polish": polish,
    }
    return kept, removed, manifest


def compute_diff(original, candidates):
    old = {c.get("qid"): c for c in original}
    new = {c.get("qid"): c for c in candidates}
    fields = ["qid", "prompt", "expected", "category", "type", "reason", "source_field"]

    def row(c, typ):
        return {
            "qid": c.get("qid", ""),
            "prompt": c.get("prompt", ""),
            "expected": c.get("expected", ""),
            "category": c.get("category", ""),
            "type": typ,
            "reason": c.get("reason", ""),
            "source_field": "、".join(c.get("source_field", [])) if isinstance(c.get("source_field"), list) else c.get("source_field", ""),
        }

    return {
        "added": [row(new[q], "added") for q in new if q not in old],
        "removed": [row(old[q], "removed") for q in old if q not in new],
        "modified": [row(new[q], "modified") for q in new if q in old and (
            old[q].get("prompt") != new[q].get("prompt") or
            old[q].get("expected") != new[q].get("expected") or
            old[q].get("category") != new[q].get("category"))],
    }


def merge_candidates(original, approved, out_dir, diff=None):
    out = Path(out_dir)
    merged = list(original) + [c for c in approved if c.get("qid") not in {x.get("qid") for x in original}]
    write_json(out / "cases.json", merged)
    if diff is not None:
        write_json(out / "expansion_diff.json", diff)
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="web-data-fetch 产出的 data.json")
    ap.add_argument("--templates", required=True, help="模板配置 JSON")
    ap.add_argument("--out", required=True, help="runs/<task_id>")
    ap.add_argument("--original", default=None, help="原 cases.json；用于生成 diff 与合并")
    ap.add_argument("--target-count", type=int, default=50)
    ap.add_argument("--dedup-threshold", type=float, default=0.9)
    ap.add_argument("--filter-field-confirmed", action="store_true")
    ap.add_argument("--require-review", action="store_true")
    ap.add_argument("--reviewed", default=None, help="已审核的 review_queue.json")
    ap.add_argument("--polish", action="store_true", help="用模型润色问法（字段值仍来自 data.json）")
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load_json(a.data)
    tcfg = load_json(a.templates)
    templates = tcfg.get("templates", []) if isinstance(tcfg, dict) else tcfg
    original = load_json(a.original) if a.original else []
    candidates, removed, manifest = generate(
        data, templates, a.target_count, a.dedup_threshold,
        a.filter_field_confirmed, a.polish)
    write_json(out / "expansion_manifest.json", manifest)
    write_json(out / "dedup_removed.json", removed)
    diff = compute_diff(original, candidates)
    write_json(out / "expansion_diff.json", diff)

    if a.require_review and not a.reviewed:
        write_json(out / "cases_candidate.json", candidates)
        write_json(out / "review_queue.json", build_queue(candidates, True))
        print("生成候选 %d 条，等待人工审核 -> %s" % (len(candidates), out / "review_queue.json"))
        return

    approved = candidates
    if a.reviewed:
        reviewed = load_json(a.reviewed)
        approved, _ = apply_queue(candidates, reviewed)
    merged = merge_candidates(original, approved, out, diff)
    print("合并后 %d 条（新增 %d）-> %s" % (len(merged), len(approved), out / "cases.json"))


if __name__ == "__main__":
    main()
