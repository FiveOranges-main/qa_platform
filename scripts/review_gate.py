# -*- coding: utf-8 -*-
"""拓展用例人工闸门：生成待审清单，只有显式 approved=true 才允许合并。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def build_queue(cases, require_review):
    return {
        "require_review": bool(require_review),
        "status": "PENDING" if require_review else "NOT_REQUIRED",
        "items": [{"qid": c.get("qid"), "prompt": c.get("prompt"), "expected": c.get("expected"),
                   "category": c.get("category"), "reason": c.get("reason", ""),
                   "source_field": c.get("source_field", []), "approved": False} for c in cases],
    }


def apply_queue(cases, reviewed):
    if isinstance(reviewed, dict):
        reviewed = reviewed.get("items", [])
    by_qid = {x.get("qid"): x for x in reviewed if x.get("qid")}
    approved, rejected = [], []
    for c in cases:
        item = by_qid.get(c.get("qid"))
        if item and (item.get("approved") is True or str(item.get("approved")).lower() == "true"):
            approved.append(c)
        else:
            rejected.append(c)
    return approved, rejected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", required=True)
    ap.add_argument("--queue-out", required=True)
    ap.add_argument("--require-review", action="store_true")
    ap.add_argument("--reviewed", default=None)
    ap.add_argument("--approved-out", default=None)
    ap.add_argument("--rejected-out", default=None)
    a = ap.parse_args()
    cases = json.loads(Path(a.cases).read_text(encoding="utf-8"))
    if not a.reviewed:
        Path(a.queue_out).write_text(json.dumps(build_queue(cases, a.require_review), ensure_ascii=False, indent=1), encoding="utf-8")
        print("待审清单 %d 条 -> %s" % (len(cases), a.queue_out))
        return
    reviewed = json.loads(Path(a.reviewed).read_text(encoding="utf-8"))
    approved, rejected = apply_queue(cases, reviewed)
    if a.approved_out:
        Path(a.approved_out).write_text(json.dumps(approved, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.rejected_out:
        Path(a.rejected_out).write_text(json.dumps(rejected, ensure_ascii=False, indent=1), encoding="utf-8")
    print("通过 %d / 驳回 %d" % (len(approved), len(rejected)))


if __name__ == "__main__":
    main()
