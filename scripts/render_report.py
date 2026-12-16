# -*- coding: utf-8 -*-
"""profile 驱动的判定报告渲染器。

用法: python render_report.py --task runs/<task_id>/task.json [--out report.html]
读取: task.json / cases.json / results.json / profile 双版 / assets/report.css
按 profile.verdict_mode 分支: binary 卡片报告 | score 五维加法注入报告。
"""
from __future__ import annotations

import argparse
import html
import importlib.util
import json
import os
from pathlib import Path

from platform_config import adapter_script, load_config, skill_script
from profile_utils import check_task_profile, profile_sha256


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def css_text():
    candidates = [
        Path(load_config()["paths"]["assets"]) / "report.css",
        Path(__file__).resolve().parent.parent / "assets" / "report.css",
        Path(__file__).resolve().parent.parent / "prototype" / "assets" / "report.css",
    ]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    return ".wrap{max-width:1200px;margin:20px auto;font-family:system-ui,sans-serif}"


def _read_json(path, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _load_inject_module():
    """优先加载仓库内置报告规则；兼容模式下可回退到本地 skill。"""
    candidates = [Path(adapter_script("rules.py", "report"))]
    runtime = (load_config().get("runtime") or {})
    if runtime.get("allow_local_skills"):
        candidates.append(Path(skill_script("inject_details.py")))
    for path in candidates:
        if not path.exists():
            continue
        try:
            spec = importlib.util.spec_from_file_location("qa_report_rules", str(path))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        except Exception:
            continue
    return None


def _dims(profile):
    return [(d["key"], d.get("name", d["key"]), d.get("max"), d.get("min"))
            for d in profile.get("dimensions", [])]


def _score_of(result):
    return result.get("scores") if isinstance(result.get("scores"), dict) else result


def compute_total(profile, scores):
    total = 0.0
    for key, _, mx, _ in _dims(profile):
        v = scores.get(key, 0)
        if not isinstance(v, (int, float)):
            raise ValueError("维度 %s 的分数必须是数字" % key)
        total += v
    return round(total, 1)


def validate_score_results(cases, results, profile):
    """按 profile 校验分数结构；返回 [(qid, scores, total)]。"""
    errors = []
    th = profile.get("thresholds", {})
    pass_line = th.get("pass", 100)
    validated = []
    dims = _dims(profile)
    for c in cases:
        qid = c["qid"]
        r = results.get(qid)
        if not isinstance(r, dict):
            errors.append("%s: 缺少判定结果" % qid)
            continue
        scores = _score_of(r)
        total = 0.0
        for key, _, mx, mn in dims:
            v = scores.get(key)
            if not isinstance(v, (int, float)):
                errors.append("%s.%s: 分数缺失或非数字" % (qid, key))
                continue
            if mx == 0:
                low = mn if isinstance(mn, (int, float)) else -10
                if not (low <= v <= 0):
                    errors.append("%s.%s: %s 超出 [%s, 0]" % (qid, key, v, low))
            elif not (0 <= v <= mx):
                errors.append("%s.%s: %s 超出 [0, %s]" % (qid, key, v, mx))
            total += v
        total = round(total, 1)
        if "total" in r and isinstance(r["total"], (int, float)) and abs(r["total"] - total) > 0.11:
            errors.append("%s.total: 声明 %s，按 profile 计算为 %s" % (qid, r["total"], total))
        issues = r.get("issues")
        if issues is None:
            issues = scores.get("issues")
        if not isinstance(issues, list):
            errors.append("%s.issues: 必须是数组" % qid)
        elif total < pass_line and not issues:
            errors.append("%s.issues: 低于通过线必须给出扣分点" % qid)
        validated.append((qid, scores, total))
    if errors:
        raise ValueError("score 结果校验失败: " + "; ".join(errors))
    return validated


# ---------------------------------------------------------------------------
# binary 分支：保持既有无损输出
# ---------------------------------------------------------------------------

def build_binary(task, cases, results, profile, css, run_dir=None):
    labels = {v["key"]: v["label"] for v in profile.get("verdicts", [])}
    key_of = {label: k for k, label in labels.items()}
    show = profile.get("report", {}).get("show", [])
    group_by = profile.get("report", {}).get("group_by", "category")

    def vkey(c):
        raw = results.get(c["qid"], {}).get("verdict") or "not_collected"
        return key_of.get(raw, raw)

    n = len(cases)
    cnt = {k: 0 for k in labels}
    for c in cases:
        cnt[vkey(c)] = cnt.get(vkey(c), 0) + 1
    passed = cnt.get("pass", 0)
    rate = round(passed / n * 100, 1) if n else 0.0

    out = []
    out.append('<!doctype html><html lang=zh><meta charset=utf-8><title>%s</title><style>%s</style>'
               % (esc(task.get("title", "判定报告")), css))
    out.append('<div class=wrap><h1>%s</h1>' % esc(task.get("title", "判定报告")))
    out.append('<div class=lead>%s</div>' % esc(task.get("lead", "")))

    groups = {}
    for c in cases:
        groups.setdefault(c.get(group_by, "未分类"), []).append(c)
    out.append('<div class=nav>' + "".join(
        '<a href="#d%d">%s</a>' % (i, esc(g)) for i, g in enumerate(groups)) + '</div>')

    out.append('<div class=stats>')
    out.append('<div class=stat><div class=n>%d</div><div class=l>冒烟用例</div></div>' % n)
    out.append('<div class=stat><div class=n>%d</div><div class=l>通过</div></div>' % passed)
    out.append('<div class="stat bad"><div class=n>%d</div><div class=l>不通过</div></div>' % cnt.get("fail", 0))
    out.append('<div class=stat><div class=n>%d</div><div class=l>未采集</div></div>' % cnt.get("not_collected", 0))
    out.append('<div class=stat><div class=n>%.1f</div><div class=l>通过率%%</div></div>' % rate)
    out.append('</div>')

    out.append('<div class=summary id=summary><h3>一、总体结论</h3>')
    out.append('%d 条冒烟用例：<b>%d 条通过、%d 条不通过、%d 条未采集</b>，通过率 <b>%.1f%%</b>。<br>'
               % (n, passed, cnt.get("fail", 0), cnt.get("not_collected", 0), rate))
    fails = [c for c in cases if vkey(c) == "fail"]
    if fails:
        out.append('<b>不通过 %d 条</b>：' % len(fails))
        out.append("；".join(esc(c["qid"]) + "（" + esc(results[c["qid"]].get("reason", "")[:60]) + "）" for c in fails) + "。<br>")
    for line in profile.get("summary_lines", []):
        out.append("<b>%s</b><br>" % esc(line))
    out.append('<br></div>')

    out.append('<div class=std><b>判定说明：</b><br>')
    out.append("① 判定模式：" + esc(profile.get("principle", "")) + "<br>")
    out.append("② 二元判定：通过/不通过/未采集；先读题面定范围。<br>")
    out.append("③ 真值来源：原判定回填表预期要点（金标）。<br></div>")

    for gi, (gname, group) in enumerate(groups.items()):
        out.append('<h2 class=%s id=d%d>%s（%d 条）</h2>'
                   % ("good" if all(vkey(c) == "pass" for c in group) else "bad",
                      gi, esc(gname), len(group)))
        for c in group:
            r = results.get(c["qid"], {})
            v = vkey(c)
            cls = "pass" if v == "pass" else "failtag"
            card_cls = "card" if v == "pass" else "card fail"
            out.append('<div class="%s"><div class=hd>' % card_cls)
            if "qid" in show:
                out.append('<span class=qid>%s</span>' % esc(c["qid"]))
            if "category" in show:
                out.append('<span class=cat>%s</span>' % esc(c["category"]))
            out.append('<span class=%s>%s</span>' % (cls, esc(labels.get(v, v))))
            if c.get("orig") and "orig" in show:
                out.append('<span class=orig>%s</span>' % esc(c["orig"]))
            if r.get("manual_recheck"):
                out.append('<span class=reason>人工实测复核</span>')
            if r.get("rejudged"):
                out.append('<span class=reason>%s</span>' % esc(r["rejudged"]))
            out.append('</div>')
            if "question" in show:
                out.append('<div class=row><b>测试问题：</b>%s</div>' % c.get("prompt", ""))
            if "expected" in show:
                out.append('<div class=expect><b>预期要点：</b>%s</div>' % c.get("expected", ""))
            if "reason" in show:
                out.append('<div class=verdict><b>判定依据：</b>%s</div>' % r.get("reason", ""))
            if "answer" in show:
                out.append('<details><summary>%s</summary><div class=txt>%s</div></details>'
                           % (esc(r.get("summary", "看助手回答")), r.get("answer_html", "")))
            out.append('</div>')

    _append_extras(out, run_dir, task, cases, results)
    out.append('<div class=foot>%s</div></div></html>' % esc(task.get("truth_note", "")))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# score 分支：三段纯加法注入，不改写原文
# ---------------------------------------------------------------------------

SCORE_CSS = """
.std{background:#fff;border:1px solid #e3e5e9;border-radius:10px;padding:14px 16px;margin:0 0 20px}
table.detail{border-collapse:collapse;width:100%;font-size:12px;table-layout:fixed;margin-top:6px}
table.detail th,table.detail td{border:1px solid #e3e5e9;padding:6px 8px;line-height:1.55;word-break:break-word}
table.detail th{background:#eef2f7;text-align:center}
table.detail td.dim{text-align:center;font-weight:600}
table.detail td.num{text-align:center}
.plus{color:#1a7f37}.minus{color:#c0392b}
tr.total td{font-weight:700;background:#f7f9fc}
"""


def _loss_of(qid, key, mx, mn, scores, helper):
    if helper and hasattr(helper, "loss_of"):
        try:
            return helper.loss_of(qid, key, mx, mn, scores)
        except Exception:
            pass
    v = scores.get(key, 0)
    return -v if mx in (None, 0) else mx - v


def _issue_dims(issue, profile, dim_keys, helper):
    att = profile.get("attribution", {}) or {}
    hits = [k for k in dim_keys if any(word in issue for word in att.get(k, []))]
    if hits:
        return hits
    if helper and hasattr(helper, "classify"):
        try:
            guessed = helper.classify(issue, profile)
            if guessed in dim_keys:
                return [guessed]
        except Exception:
            pass
    return [dim_keys[0]] if dim_keys else []


def _why_phrase(why, keywords, fallback):
    text = str(why or "")
    for part in re_split_reason(text):
        if any(k in part for k in keywords):
            return part.strip().lstrip("但扣分：，、 ")[:50]
    return fallback


def re_split_reason(text):
    import re
    return [p for p in re.split(r"[。；，]", text) if p.strip()]


def _build_standard(profile):
    dims = _dims(profile)
    hints = profile.get("deduction_hints", {}) or {}
    rows = ["<div class=std>",
            '<h2 style="font-size:17px;margin:0 0 10px;color:#2c6fbb;border:0;padding:0">评分标准 · %s（维度分类基准，全文统一）</h2>'
            % esc(profile.get("scene", profile.get("name", ""))),
            '<table class=detail><colgroup><col style="width:120px"><col style="width:70px"><col><col></colgroup>',
            '<tr><th>维度</th><th>满分</th><th>评什么</th><th>主要扣分情形</th></tr>']
    desc_of = {d.get("key"): d.get("desc", "") for d in profile.get("dimensions", []) if isinstance(d, dict)}
    for key, name, mx, mn in dims:
        full = ("0 ~ %s" % mn) if mx in (None, 0) and mn is not None else str(mx)
        rows.append('<tr><td class=dim>%s</td><td class=num>%s</td><td>%s</td><td>%s</td></tr>'
                    % (esc(name), esc(full), esc(desc_of.get(key, "")),
                       esc("；".join(hints.get(key, [])))))
    rows.append('</table><div style="font-size:11.5px;color:#999;margin-top:8px">%s</div></div>' % esc(profile.get("principle", "")))
    return "\n".join(rows)


def _build_detail(qid, scores, profile, helper, total):
    dims = _dims(profile)
    issues = scores.get("issues") or []
    miss = scores.get("miss") or []
    why = scores.get("why") or ""
    att = profile.get("attribution", {}) or {}
    checks = scores.get("criteria_checks") or []
    source_labels = {
        "expected": "正向标准", "key_checks": "关键值", "negativecriteria": "负例标准",
        "negativecriteria": "负例标准", "negative_criteria": "负例标准",
    }
    result_labels = {"hit": "命中", "miss": "未命中", "uncertain": "待复核"}
    result_cls = {"hit": "pass", "miss": "b-fail", "uncertain": "b-wait"}
    rows = []
    if checks:
        rows.append('<div class="criteria-block"><b>表内标准核对</b><table class=detail>')
        rows.append('<tr><th>来源</th><th>标准</th><th>结果</th><th>依据</th></tr>')
        for check in checks:
            if not isinstance(check, dict):
                continue
            source = source_labels.get(str(check.get("source", "")).lower(),
                                       str(check.get("source", "")).lower())
            result = str(check.get("result", "uncertain")).lower()
            rows.append('<tr><td>%s</td><td>%s</td><td><span class="badge %s">%s</span></td><td>%s</td></tr>'
                        % (esc(source), esc(check.get("criterion", "")),
                           esc(result_cls.get(result, "b-wait")), esc(result_labels.get(result, "待复核")),
                           esc(check.get("evidence", "")) or "—"))
        verdict = str(scores.get("table_verdict", "unknown")).lower()
        verdict_label = {"pass": "通过", "conditional": "条件通过", "fail": "不通过",
                         "unknown": "未判定"}.get(verdict, "未判定")
        rows.append('<tr><td colspan=4><b>表内结论：</b>%s</td></tr>' % esc(verdict_label))
        if scores.get("needs_review"):
            rows.append('<tr><td colspan=4><b>复核提示：</b>%s</td></tr>'
                        % esc(scores.get("review_reason", "表内标准与维度评分不一致")))
        rows.append('</table></div>')
    rows.append('<table class=detail><colgroup><col style="width:100px"><col style="width:56px"><col style="width:60px"><col><col></colgroup>')
    rows.append('<tr><th>维度</th><th>满分</th><th>得分</th><th>打分点（得分依据）</th><th>扣分点（失分依据）</th></tr>')
    for key, name, mx, mn in dims:
        v = scores.get(key, 0)
        loss = _loss_of(qid, key, mx, mn, scores, helper)
        cls = "full" if loss == 0 else ("part" if loss <= 3 else "heavy")
        full = "≤0" if mx in (None, 0) else str(mx)
        plus_parts = []
        if key == "cover" and miss:
            plus_parts.append("漏答：" + esc("、".join(str(x) for x in miss)))
        plus_parts.append(esc(_why_phrase(why, att.get(key, []), "该维度达标")))
        minus_parts = []
        for issue in issues:
            if key in _issue_dims(str(issue), profile, [d[0] for d in dims], helper):
                minus_parts.append('<span class=minus>−%s </span>%s' % (esc(loss), esc(issue)))
        rows.append('<tr><td class=dim>%s</td><td class=num>%s</td><td class="num %s">%s</td>'
                    '<td>%s</td><td>%s</td></tr>'
                    % (esc(name), full, cls, esc(v), "<br>".join(plus_parts) or "—",
                       "<br>".join(minus_parts) or "—"))
    max_sum = sum(d[2] or 0 for d in dims)
    expr = " + ".join("%s=%s" % (d[0], scores.get(d[0], 0)) for d in dims)
    rows.append('<tr class=total><td class=dim>合计</td><td class=num>%s</td><td class=num>%s</td><td colspan=2>%s = %s</td></tr>'
                % (esc(max_sum), esc(total), esc(expr), esc(total)))
    rows.append('</table>')
    return "\n".join(rows)


def _build_summary(profile, validated):
    dims = _dims(profile)
    keys = [d[0] for d in dims]
    tot = {k: 0.0 for k in keys}
    cnt = {k: 0 for k in keys}
    helper = _load_inject_module()
    for qid, scores, _ in validated:
        for key, name, mx, mn in dims:
            loss = _loss_of(qid, key, mx, mn, scores, helper)
            tot[key] += loss
            if loss:
                cnt[key] += 1
    grand = sum(tot.values()) or 1
    rows = ['<div class=summary style="margin-top:26px;background:#fff;border:2px solid #2c6fbb;border-radius:12px;padding:18px 20px">',
            '<h2 style="font-size:18px;margin:0 0 6px;color:#2c6fbb;border:0;padding:0">扣分点维度分布总结（%d 题）</h2>' % len(validated),
            '<table class=detail><colgroup><col style="width:120px"><col style="width:60px"><col style="width:80px"><col style="width:80px"><col></colgroup>',
            '<tr><th>维度</th><th>满分</th><th>累计扣分</th><th>扣分题数</th><th>占比</th></tr>']
    for key, name, mx, mn in dims:
        full = ("0 ~ %s" % mn) if mx in (None, 0) and mn is not None else str(mx)
        ratio = tot[key] / grand
        cls = "part" if ratio < 0.1 else "heavy"
        rows.append('<tr><td class=dim>%s</td><td class=num>%s</td><td class="num %s">%s</td>'
                    '<td class=num>%d / %d</td><td><b>%.1f%%</b></td></tr>'
                    % (esc(name), esc(full), cls, esc(round(tot[key], 1)), cnt[key], len(validated), ratio * 100))
    rows.append('</table><div style="font-size:12px;color:#999;margin-top:10px">扣分额客观（满分−得分 / 扣分项取负分绝对值），维度归属为语义映射；一条 issue 可归多个维度。</div></div>')
    return "\n".join(rows)


def _inject_score_addons(base, profile, validated):
    """三处纯加法注入：CSS / 标准表 / 每题明细 / 扣分总结。原文不重排、不改写。"""
    helper = _load_inject_module()
    # base 已经有 <style> 时，只能追加 CSS 文本。
    # 不能再插入一个完整 <style>...</style>，否则会形成嵌套 style，浏览器会忽略全部样式。
    if "</style>" in base:
        base = base.replace("</style>", "\n" + SCORE_CSS + "\n</style>", 1)
    else:
        base = "<style>%s</style>" % SCORE_CSS + base
    base = base.replace("<style><style>", "<style>").replace("</style></style>", "</style>")

    pos = base.find("<h2")
    standard = _build_standard(profile)
    base = base[:pos] + standard + "\n" + base[pos:] if pos >= 0 else base + "\n" + standard

    by_qid = {qid: (scores, total) for qid, scores, total in validated}
    for qid in sorted(by_qid, key=len, reverse=True):
        marker = '<span class=qid>%s</span>' % qid
        idx = base.find(marker)
        if idx < 0:
            continue
        dep = base.find("<details>", idx)
        if dep < 0:
            continue
        ins = base.rfind("</div>", idx, dep)
        if ins < 0:
            ins = dep
        scores, total = by_qid[qid]
        base = base[:ins] + "\n" + _build_detail(qid, scores, profile, helper, total) + base[ins:]

    summary = _build_summary(profile, validated)
    anchor = base.find('<h2 id=clean>')
    if anchor < 0:
        anchor = base.find('<div class=foot>')
    if anchor < 0:
        anchor = len(base)
    return base[:anchor] + summary + "\n" + base[anchor:]


def _build_score_base(task, cases, results, profile, css, validated):
    th = profile.get("thresholds", {})
    pass_line, cond_line = th.get("pass", 85), th.get("conditional", 70)
    by_qid = {qid: (scores, total) for qid, scores, total in validated}
    ranked = sorted(validated, key=lambda x: x[2])
    passed = sum(1 for _, _, t in validated if t >= pass_line)
    conditional = sum(1 for _, _, t in validated if cond_line <= t < pass_line)
    failed = len(validated) - passed - conditional
    avg = round(sum(t for _, _, t in validated) / len(validated), 1) if validated else 0.0

    out = ['<!doctype html><html lang=zh><meta charset=utf-8><title>%s</title><style>%s</style>'
           % (esc(task.get("title", "评分报告")), css),
           '<div class=wrap><h1>%s</h1><div class=lead>%s</div>' % (esc(task.get("title", "评分报告")), esc(task.get("lead", ""))),
           '<div class=stats>'
           '<div class=stat><div class=n>%d</div><div class=l>用例</div></div>'
           '<div class=stat><div class=n>%d</div><div class=l>通过</div></div>'
           '<div class=stat><div class=n>%d</div><div class=l>条件通过</div></div>'
           '<div class=stat><div class=n>%d</div><div class=l>不通过</div></div>'
           '<div class=stat><div class=n>%.1f</div><div class=l>平均分</div></div></div>'
           % (len(validated), passed, conditional, failed, avg),
           '<h2 id=issues>① 问题明细（%d 题，按分数升序）</h2>' % len(ranked)]
    case_map = {c["qid"]: c for c in cases}
    for qid, scores, total in ranked:
        r = results.get(qid, {})
        c = case_map.get(qid, {})
        label = "通过" if total >= pass_line else ("条件通过" if total >= cond_line else "不通过")
        cls = "pass" if total >= pass_line else ("b-wait" if total >= cond_line else "failtag")
        issues = scores.get("issues") or []
        out.append('<div class="card%s"><div class=hd><span class=qid>%s</span>'
                   '<span class="badge %s">%s · %s分</span><span class=cat>%s</span></div>'
                   % (" fail" if total < cond_line else "", esc(qid), cls, esc(label), esc(total), esc(c.get("category", ""))))
        out.append('<div class=row><b>测试问题：</b>%s</div>' % c.get("prompt", ""))
        out.append('<div class=row><b>题面范围：</b>%s</div>' % esc(scores.get("ask", "")))
        table_verdict = str(scores.get("table_verdict", "unknown")).lower()
        if table_verdict != "unknown":
            verdict_label = {"pass": "通过", "conditional": "条件通过", "fail": "不通过"}.get(
                table_verdict, table_verdict)
            out.append('<div class=row><b>表内标准：</b>%s（优先于五维参考分）</div>' % esc(verdict_label))
        out.append('<div class=verdict><b>评分理由：</b>%s</div>' % esc(scores.get("why", "")))
        out.append('<div class=tags>%s</div>' % "".join('<span class="badge b-fail">%s</span> ' % esc(x) for x in issues))
        out.append('<details><summary>看实际答案全文</summary><div class=txt>%s</div></details>' % r.get("answer_html", ""))
        out.append('</div>')
    clean = sorted(validated, key=lambda x: x[2], reverse=True)
    out.append('<h2 id=clean>② 干净回答参照（%d 条，按分数降序）</h2>' % len(clean))
    for qid, scores, total in clean:
        c = case_map.get(qid, {})
        out.append('<div class=card><div class=hd><span class=qid>%s</span><span class=badge b-pass>%s分</span></div>'
                   '<div class=row><b>测试问题：</b>%s</div><div class=verdict>%s</div></div>'
                   % (esc(qid), esc(total), c.get("prompt", ""), esc(scores.get("why", ""))))
    return "\n".join(out)


def build_score(task, cases, results, profile, css, run_dir=None, source=None):
    validated = validate_score_results(cases, results, profile)
    if source:
        base = Path(source).read_text(encoding="utf-8")
    else:
        base = _build_score_base(task, cases, results, profile, css, validated)
    body = _inject_score_addons(base, profile, validated)
    return _append_extras_body(body, run_dir, task, cases, results)


# ---------------------------------------------------------------------------
# 拓展 diff / SSE 事件 / 回归基线
# ---------------------------------------------------------------------------

def _table_block(title, headers, rows):
    return ('<div class=card><h3>%s</h3><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % (esc(title), "".join("<th>%s</th>" % esc(h) for h in headers),
               "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(cell) for cell in row) for row in rows)))


def _append_extras(out, run_dir, task, cases, results):
    if not run_dir:
        return
    diff = _read_json(Path(run_dir) / "expansion_diff.json", None)
    if diff:
        fields = ["qid", "prompt", "expected", "category", "type", "reason", "source_field"]
        for key, title in (("added", "拓展新增"), ("removed", "拓展移除"), ("modified", "拓展修改")):
            rows = [[item.get(f, "") for f in fields] for item in diff.get(key, [])]
            out.append(_table_block("%s（%d）" % (title, len(rows)), fields, rows))

    def _inline_table(headers, rows):
        return ('<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>'
                % ("".join("<th>%s</th>" % esc(h) for h in headers),
                   "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(cell) for cell in row)
                           for row in rows)))

    rerun = _read_json(Path(run_dir) / "rerun_compare.json", None)
    if rerun:
        summary = rerun.get("summary") or {}
        has_prev = bool(rerun.get("has_previous"))
        intro = ("对比对象：上一次运行结果（%s）。用于确认重跑是否解决失败题或引入新问题。"
                 % esc(rerun.get("run_at") or "时间未知") if has_prev else
                 "首次运行，暂无可对比的历史轮次。本轮结果会作为下次重跑的对比基线。")
        html = '<div class=card><h3>重跑前后变化</h3><p class=muted>%s</p>' % intro
        if has_prev:
            html += ('<p><b>改善 %s</b> · <b>退化 %s</b> · <b>无变化 %s</b> · 共 %s 题</p>'
                     % (esc(summary.get("improved", 0)), esc(summary.get("regressed", 0)),
                        esc(summary.get("unchanged", 0)), esc(summary.get("total", 0))))
            rows = [[x.get("qid", ""), x.get("previous", ""), x.get("current", ""),
                     x.get("delta", ""), x.get("change", "")]
                    for x in rerun.get("items", [])]
            metric = str(rerun.get("metric") or "")
            html += _inline_table(["题号", "上轮" + metric, "本轮" + metric, "变化值", "结论"], rows)
        html += '</div>'
        out.append(html)

    stability = _read_json(Path(run_dir) / "stability_compare.json", None)
    if stability and isinstance(stability.get("items"), list):
        summary = stability.get("summary") or {}
        rounds = len(stability.get("rounds") or [])
        metric = str(stability.get("metric") or "")
        html = ('<div class=card><h3>失败题稳定性分析</h3>'
                '<p class=muted>基于最近 %s 轮结果分析失败题是否稳定、偶发、已恢复或回归。'
                '稳定失败和回归题应优先处理。</p>' % esc(rounds))
        if rounds >= 2:
            html += ('<p><b>稳定失败 %s</b> · <b>高频失败 %s</b> · <b>偶发失败 %s</b> · '
                     '<b>已恢复 %s</b> · <b>回归 %s</b> · <b>稳定通过 %s</b></p>'
                     % (esc(summary.get("stable_fail", 0)), esc(summary.get("high_freq", 0)),
                        esc(summary.get("occasional", 0)), esc(summary.get("recovered", 0)),
                        esc(summary.get("regression", 0)), esc(summary.get("stable_pass", 0))))
            risky = [x for x in stability["items"]
                     if x.get("trend") in ("稳定失败", "高频失败", "偶发失败", "回归")]
            rows = [[x.get("qid", ""), x.get("trend", ""),
                     "%s%%" % x.get("failure_rate", 0), x.get("consecutive_failures", 0),
                     " → ".join(str(v) for v in x.get("values", []))]
                    for x in risky]
            if rows:
                html += _inline_table(["题号", "趋势", "失败率", "连续失败", "多轮轨迹"], rows)
            else:
                html += '<p class=muted>当前没有需要重点关注的失败题。</p>'
        else:
            html += '<p class=muted>当前只有 1 轮结果，重跑后即可生成稳定性分析。</p>'
        html += '</div>'
        out.append(html)

    baseline = _read_json(Path(run_dir) / "baseline_compare.json", None)
    if baseline and isinstance(baseline.get("items"), list):
        rows = [[x.get("qid", ""), x.get("previous", ""), x.get("current", ""), x.get("change", "")]
                for x in baseline["items"]]
        out.append('<div class=card><h3>同标准历史基线（参考）</h3><p class=muted>'
                   '该模块对比相同判卷标准、相同助手下不同任务的判定结果；'
                   '不表示当前任务重跑前后的变化。</p>'
                   + _inline_table(["题号", "上轮", "本轮", "结论"], rows) + '</div>')

    events_path = Path(run_dir) / "events.jsonl"
    report_cfg = task.get("report") or {}
    if events_path.exists() and report_cfg.get("include_sse_events", True):
        lines = [line for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = []
        for line in lines[-50:]:
            try:
                e = json.loads(line)
                rows.append([e.get("time", ""), e.get("state", ""), e.get("event", ""), str(e.get("detail", ""))[:120]])
            except Exception:
                continue
        if rows:
            out.append(_table_block("SSE 事件存证（最近 %d 条）" % len(rows), ["时间", "状态", "事件", "详情"], rows))


def _append_extras_body(body, run_dir, task, cases, results):
    if not run_dir:
        return body
    extras = []
    _append_extras(extras, run_dir, task, cases, results)
    if not extras:
        return body
    block = "\n".join(extras)
    if "<div class=foot>" in body:
        body = body.replace("<div class=foot>", block + "\n<div class=foot>", 1)
    else:
        body = body + "\n" + block
    return body


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, help="runs/<task_id>/task.json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--src", default=None, help="score 模式下可作为原报告做纯加法注入")
    a = ap.parse_args()
    task_path = Path(a.task).resolve()
    run_dir = task_path.parent
    task = json.loads(task_path.read_text(encoding="utf-8"))
    cases = json.loads((run_dir / "cases.json").read_text(encoding="utf-8"))
    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))

    profile, warning = check_task_profile(task)
    mode = profile.get("verdict_mode", "score")
    css = css_text()
    if mode == "binary":
        body = build_binary(task, cases, results, profile, css, run_dir)
    elif mode == "score":
        body = build_score(task, cases, results, profile, css, run_dir, a.src)
    else:
        raise SystemExit("未知 verdict_mode: %s" % mode)

    out = Path(a.out) if a.out else run_dir / "report.html"
    out.write_text(body, encoding="utf-8")
    print("报告生成: %s" % out)
    print("profile=%s mode=%s 用例=%d sha=%s"
          % (task["profile"], mode, len(cases), profile_sha256(task["profile"])[:12]))
    if warning:
        print("警告: %s" % warning)


if __name__ == "__main__":
    main()
