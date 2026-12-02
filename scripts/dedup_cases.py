# -*- coding: utf-8 -*-
"""基于题面+预期的近重复去重；阈值来自 profile / 入参，不写死。"""
from __future__ import annotations

import argparse
import difflib
import json
from pathlib import Path


def signature(case):
    return str(case.get("prompt", "")) + "\n" + str(case.get("expected", ""))


def dedup(cases, threshold=0.9):
    kept, removed = [], []
    for c in cases:
        duplicate = None
        for k in kept:
            ratio = difflib.SequenceMatcher(None, signature(c), signature(k)).ratio()
            if ratio >= threshold:
                duplicate = (k, ratio)
                break
        if duplicate:
            removed.append({**c, "duplicate_of": duplicate[0].get("qid"), "similarity": round(duplicate[1], 3)})
        else:
            kept.append(c)
    return kept, removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", required=True)
    ap.add_argument("--threshold", type=float, default=0.9)
    ap.add_argument("--out", required=True)
    ap.add_argument("--removed-out", default=None)
    a = ap.parse_args()
    cases = json.loads(Path(a.cases).read_text(encoding="utf-8"))
    kept, removed = dedup(cases, a.threshold)
    Path(a.out).write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.removed_out:
        Path(a.removed_out).write_text(json.dumps(removed, ensure_ascii=False, indent=1), encoding="utf-8")
    print("去重后 %d 条，移除 %d 条（threshold=%s）" % (len(kept), len(removed), a.threshold))


if __name__ == "__main__":
    main()
