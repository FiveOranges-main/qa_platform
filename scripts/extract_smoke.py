# -*- coding: utf-8 -*-
"""从既有判定报告 HTML 无损抽取用例与判定，生成 cases/results/task 三份 JSON。

用例选择、标题、被测对象均由入参提供；默认抽取报告中的全部卡片。
用法: python extract_smoke.py --src 原报告.html --out runs/<task_id> [--qid <id>] ...
"""
import argparse
import json
import os
import re

from profile_utils import freeze_task_profile


def extract_all(src):
    s = open(src, encoding="utf-8").read()
    cards = re.split(r'<div class="card(?: fail)?">', s)[1:]
    out = {}
    for c in cards:
        q_m = re.search(r'<span class=qid>(.*?)</span>', c)
        if not q_m:
            continue
        q = q_m.group(1)
        cat_m = re.search(r'<span class=cat>(.*?)</span>', c)
        vm = re.search(r'<span class=(pass|failtag)>(.*?)</span>', c)
        if not vm:
            continue
        orig_m = re.search(r'<span class=orig>(.*?)</span>', c)
        q_text = re.search(r'<b>测试问题：</b>(.*?)</div>', c, re.S)
        e_m = re.search(r'<b>预期要点：</b>(.*?)</div>', c, re.S)
        v_m = re.search(r'<b>判定依据：</b>(.*?)</div>', c, re.S)
        a_m = re.search(r'<div class=txt>(.*?)</div>', c, re.S)
        sm_m = re.search(r'<summary>(.*?)</summary>', c)
        out[q] = {
            "qid": q,
            "category": cat_m.group(1) if cat_m else "未分类",
            "verdict": vm.group(2),
            "orig": orig_m.group(1) if orig_m else "",
            "question": q_text.group(1).strip() if q_text else "",
            "expected": e_m.group(1).strip() if e_m else "",
            "reason": v_m.group(1).strip() if v_m else "",
            "answer_html": a_m.group(1) if a_m else "",
            "summary": sm_m.group(1) if sm_m else "",
        }
    return out


def _read_qids(args):
    ids = list(args.qid or [])
    if args.qid_file:
        extra = json.load(open(args.qid_file, encoding="utf-8"))
        if isinstance(extra, dict):
            extra = extra.get("qids", [])
        ids.extend(str(x) for x in extra)
    # 保持报告中的出现顺序，并去重。
    return list(dict.fromkeys(ids))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="既有判定报告 HTML")
    ap.add_argument("--out", required=True, help="runs/<task_id>")
    ap.add_argument("--profile", required=True, help="profiles 下的 profile 名")
    ap.add_argument("--qid", action="append", help="只抽取指定题号，可重复；不传则抽取全部")
    ap.add_argument("--qid-file", help="JSON 数组文件，内容为题号列表")
    ap.add_argument("--manual-recheck", action="append", default=[], help="标记为人工复核的题号，可重复")
    ap.add_argument("--title", help="报告标题；不传则用文件名")
    ap.add_argument("--lead", default="")
    ap.add_argument("--truth-note", default="")
    ap.add_argument("--target", default="", help="被测助手标识")
    a = ap.parse_args()

    all_cards = extract_all(a.src)
    wanted = _read_qids(a) or list(all_cards)
    missing = [q for q in wanted if q not in all_cards]
    if missing:
        raise SystemExit("原报告缺少题号: %s" % missing)
    if not wanted:
        raise SystemExit("没有可抽取的用例卡片")

    manual = set(a.manual_recheck or [])
    cases, results = [], {}
    for q in wanted:
        c = all_cards[q]
        cases.append({
            "qid": q,
            "category": c["category"],
            "orig": c["orig"],
            "prompt": c["question"],
            "expected": c["expected"],
            "source": "original",
        })
        results[q] = {
            "verdict": c["verdict"],
            "reason": c["reason"],
            "answer_html": c["answer_html"],
            "summary": c["summary"],
            "manual_recheck": q in manual,
        }

    os.makedirs(a.out, exist_ok=True)
    json.dump(cases, open(os.path.join(a.out, "cases.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump(results, open(os.path.join(a.out, "results.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    task = {
        "task_id": os.path.basename(os.path.normpath(a.out)),
        "profile": a.profile,
        "case_count": len(cases),
        "title": a.title or os.path.splitext(os.path.basename(a.src))[0],
        "lead": a.lead,
        "truth_note": a.truth_note,
        "target": a.target,
    }
    freeze_task_profile(task, a.profile)
    json.dump(task, open(os.path.join(a.out, "task.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("抽取 %d 条 -> %s" % (len(cases), a.out))
    for c in cases:
        print("  %s %-8s %s" % (c["qid"], c["category"], results[c["qid"]]["verdict"]))


if __name__ == "__main__":
    main()
