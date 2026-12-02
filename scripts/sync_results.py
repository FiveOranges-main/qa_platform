# -*- coding: utf-8 -*-
"""把 progress.json 的答案写回 results.json，并支持逐题重判。

用法:
  python sync_results.py --run runs/<task_id> [--diff]
  python sync_results.py --run runs/<task_id> --rejudge [--pending-out file]
  判读者填写待判清单后：
  python sync_results.py --run runs/<task_id> --apply-rejudge file
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
from pathlib import Path

from profile_utils import load_profile


def to_html(text):
    if not text:
        return ""
    esc = html.escape(text, quote=False)
    return esc.replace("\r\n", "\n").replace("\n", "<br>")


def _plain(text):
    return html.unescape(re.sub(r"<br\s*/?>", "\n", re.sub(r"<[^>]+>", "", text or "")))


def _read(run_dir, name, default):
    p = Path(run_dir) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _write(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _current_answer(qid, progress, result):
    ans = (progress.get(qid) or {}).get("answer")
    return ans if ans else _plain(result.get("answer_html", ""))


def _pending_list(run_dir, cases, results, profile):
    progress = _read(run_dir, "progress.json", {})
    pending = []
    for c in cases:
        qid = c["qid"]
        r = results.get(qid, {})
        item = {
            "qid": qid,
            "category": c.get("category", ""),
            "prompt": c.get("prompt", ""),
            "expected": c.get("expected", ""),
            "answer": _current_answer(qid, progress, r),
            "previous_verdict": r.get("verdict", ""),
            "previous_reason": r.get("reason", ""),
            "mode": profile.get("verdict_mode", "score"),
        }
        if profile.get("verdict_mode") == "score":
            item["filled_scores"] = {k: r.get(k, 0) for k in (d.get("key") for d in profile.get("dimensions", []))}
            item["why"] = r.get("why", "")
            item["issues"] = r.get("issues", [])
            item["miss"] = r.get("miss", [])
        else:
            item["filled_verdict"] = ""
            item["filled_reason"] = ""
        pending.append(item)
    return pending


def _apply_rejudge(run_dir, cases, results, profile, filled):
    if isinstance(filled, dict):
        filled = filled.get("items", [])
    by_qid = {x.get("qid"): x for x in filled if x.get("qid")}
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    mode = profile.get("verdict_mode", "score")
    updated = []
    for c in cases:
        qid = c["qid"]
        item = by_qid.get(qid)
        if not item:
            continue
        r = results.setdefault(qid, {})
        if mode == "binary":
            verdict = item.get("filled_verdict") or item.get("verdict")
            reason = item.get("filled_reason") or item.get("reason")
            if not verdict or not reason:
                raise SystemExit("重判项 %s 缺少 verdict/reason" % qid)
            r["verdict"] = verdict
            r["reason"] = reason
        else:
            dims = [d.get("key") for d in profile.get("dimensions", [])]
            scores = item.get("filled_scores") or item.get("scores") or {}
            missing = [k for k in dims if not isinstance(scores.get(k), (int, float))]
            if missing:
                raise SystemExit("重判项 %s 缺少维度分数: %s" % (qid, missing))
            for k in dims:
                r[k] = scores[k]
            from render_report import compute_total
            r["total"] = compute_total(profile, r)
            for field in ("ask", "why", "issues", "miss"):
                if field in item:
                    r[field] = item[field]
            if not isinstance(r.get("issues"), list):
                r["issues"] = []
        r["rejudged"] = now
        updated.append(qid)
    _write(Path(run_dir) / "results.json", results)
    return updated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--diff", action="store_true", help="仅显示与旧答案的长度差，不写回")
    ap.add_argument("--rejudge", action="store_true", help="输出基于当前答案的待判清单")
    ap.add_argument("--pending-out", default=None)
    ap.add_argument("--apply-rejudge", default=None, help="读取已填写的待判清单并写回")
    a = ap.parse_args()

    run = Path(a.run).resolve()
    progress = _read(run, "progress.json", {})
    results = _read(run, "results.json", {})
    cases = _read(run, "cases.json", [])
    task = _read(run, "task.json", {})
    profile, _, _ = load_profile(task.get("profile", ""))

    if a.rejudge:
        out = Path(a.pending_out) if a.pending_out else run / "pending_rejudge.json"
        items = _pending_list(run, cases, results, profile)
        _write(out, {"task_id": task.get("task_id"), "mode": profile.get("verdict_mode"), "items": items})
        print("待判清单 %d 题 -> %s" % (len(items), out))
        return

    if a.apply_rejudge:
        filled = json.loads(Path(a.apply_rejudge).read_text(encoding="utf-8"))
        updated = _apply_rejudge(run, cases, results, profile, filled)
        print("重判写回 %d 题 -> %s" % (len(updated), run / "results.json"))
        return

    updated, missing, diff = 0, [], []
    for qid, r in results.items():
        p = progress.get(qid, {})
        ans = p.get("answer")
        if not ans:
            missing.append(qid)
            continue
        new_answer = to_html(ans)
        old_len = len(re.sub(r"<[^>]+>", "", r.get("answer_html", "")))
        diff.append((qid, old_len, len(ans), p.get("elapsed")))
        if not a.diff:
            r["answer_html"] = new_answer
            r["summary"] = "真采集回答（%d字）" % len(ans)
            r["collected_elapsed"] = p.get("elapsed")
            r["collected_session"] = p.get("session_id")
            updated += 1

    if a.diff:
        print("题号\t原字数\t新字数\t耗时s")
        for qid, old, new, el in diff:
            print("%s\t%d\t%d\t%s" % (qid, old, new, el))
        print("缺答案:", missing or "无")
        return
    _write(run / "results.json", results)
    print("回写 %d 题 -> %s" % (updated, run / "results.json"))
    if missing:
        print("未采集（保留原答案）:", missing)


if __name__ == "__main__":
    main()
