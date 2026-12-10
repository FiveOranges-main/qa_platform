# -*- coding: utf-8 -*-
"""解析 .xlsx 测试用例表为标准 cases 数组。

仅依赖 Python 标准库；不写文件、不保存上传内容。
支持表内评判标准列缺失：此时 case.criteria_source = "none"，后续按五维评分。
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

_ALIASES = {
    "qid": ("qid", "题号", "用例编号", "冒烟编号", "测试编号", "case_id", "caseid", "id"),
    "category": ("category", "分类", "业务域", "模块", "类别", "分组"),
    "orig": ("orig", "原编号", "原用例编号", "原始编号", "来源题号"),
    "prompt": ("prompt", "测试问题", "问题", "题面", "测试题", "question"),
    "expected": ("expected", "预期回答要点", "预期要点", "预期", "评判标准", "判定标准",
                 "验收标准", "评分标准", "参考答案", "金标", "expected_answer", "gold_answer"),
    "key_checks": ("key_checks", "keychecks", "核对关键值", "关键值", "核对点", "关键字段",
                   "核对项", "校验点"),
    "negative_criteria": ("negative_criteria", "negativecriteria", "不通过标准", "负例标准",
                          "错误标准", "禁止出现", "反向标准"),
    "gold_verdict": ("gold_verdict", "goldverdict", "人工判定", "金标判定", "判定结果", "判定", "verdict"),
    "reference_reason": ("reference_reason", "referencereason", "判定依据", "判定理由", "reason"),
    "source": ("source", "来源", "用例来源"),
    "assistant_ref": ("assistantref", "assistant_ref", "assistant", "目标助手", "角色助手", "角色", "助手"),
}

_CRITERIA_FIELDS = ("expected", "key_checks", "negative_criteria", "gold_verdict", "reference_reason")


def _norm(value) -> str:
    return re.sub(r"[\s（）()【】\[\]：:_/\\-]", "", str(value or "")).lower()


def _col_of(ref: str) -> str:
    return re.match(r"[A-Za-z]+", ref or "").group(0).upper() if re.match(r"[A-Za-z]+", ref or "") else ""


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.findall(".//m:t", _NS)).strip()
            for si in root.findall("m:si", _NS)]


def _cell_text(cell, shared: list[str]) -> str:
    t = cell.get("t")
    if t == "s":
        v = cell.find("m:v", _NS)
        if v is None or not v.text:
            return ""
        try:
            return shared[int(v.text)].strip()
        except (ValueError, IndexError):
            return ""
    if t == "inlineStr":
        isel = cell.find("m:is", _NS)
        return "".join(x.text or "" for x in isel.findall(".//m:t", _NS)).strip() if isel is not None else ""
    v = cell.find("m:v", _NS)
    return (v.text or "").strip() if v is not None else ""


def _sheet_rows(zf: zipfile.ZipFile) -> list[list[tuple[str, str]]]:
    sheets = sorted(n for n in zf.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
    if not sheets:
        raise ValueError("xlsx 中没有 worksheet")
    root = ET.fromstring(zf.read(sheets[0]))
    shared = _shared_strings(zf)
    rows = []
    for row in root.findall(".//m:sheetData/m:row", _NS):
        cells = []
        for cell in row.findall("m:c", _NS):
            ref = cell.get("r") or ""
            col = _col_of(ref)
            if not col:
                continue
            cells.append((col, _cell_text(cell, shared)))
        rows.append(cells)
    return rows


def _match_field(header: str):
    norm = _norm(header)
    if not norm:
        return None
    candidates = []
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            a = _norm(alias)
            if not a:
                continue
            if a == norm:
                return field
            if a in norm:
                candidates.append((len(a), field))
    return max(candidates)[1] if candidates else None


def _header_map(row: list[tuple[str, str]]) -> dict[str, str]:
    mapping = {}
    for col, value in row:
        field = _match_field(value)
        if field and field not in mapping:
            mapping[field] = col
    return mapping


def parse_xlsx_cases(data: bytes, filename: str = "") -> dict:
    """解析 xlsx bytes，返回 {"cases": [...], "summary": {...}}。"""
    if not data:
        raise ValueError("Excel 文件为空")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            rows = _sheet_rows(zf)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise ValueError("无法解析 Excel 文件，请确认是 .xlsx 格式: %s" % e)

    header_index, header_map = -1, {}
    for i, row in enumerate(rows[:30]):
        candidate = _header_map(row)
        has_prompt = "prompt" in candidate
        has_anchor = "qid" in candidate or any(f in candidate for f in _CRITERIA_FIELDS)
        if has_prompt and has_anchor:
            header_index, header_map = i, candidate
            break
    if header_index < 0:
        raise ValueError("未找到表头：需要“测试问题/prompt”列，并建议包含题号或评判标准列")

    cases = []
    for offset, row in enumerate(rows[header_index + 1:], start=1):
        values = dict(row)

        def get(field):
            col = header_map.get(field)
            return values.get(col, "").strip() if col else ""

        prompt = get("prompt")
        if not prompt:
            continue
        expected = get("expected")
        key_checks = get("key_checks")
        negative = get("negative_criteria")
        gold = get("gold_verdict")
        reason = get("reference_reason")
        has_table_criteria = any((expected, key_checks, negative, gold, reason))

        case = {
            "qid": get("qid") or "XLSX-%03d" % offset,
            "category": get("category") or "未分类",
            "prompt": prompt,
            "expected": expected or key_checks or "",
            "source": get("source") or "original",
            "criteria_source": "table" if has_table_criteria else "none",
        }
        if expected:
            case["expected"] = expected
        if key_checks:
            case["key_checks"] = key_checks
        if negative:
            case["negative_criteria"] = negative
        if gold:
            case["gold_verdict"] = gold
        if reason:
            case["reference_reason"] = reason
        case["criteria_columns"] = {
            field: header_map[field] for field in _CRITERIA_FIELDS if field in header_map
        }
        orig = get("orig")
        if orig:
            case["orig"] = orig
        assistant_ref = get("assistant_ref")
        if assistant_ref:
            case["assistant_ref"] = assistant_ref
        cases.append(case)

    if not cases:
        raise ValueError("Excel 中没有解析到有效用例（至少要有“测试问题”列）")

    qids = [c["qid"] for c in cases]
    duplicates = sorted({q for q in qids if qids.count(q) > 1})
    if duplicates:
        raise ValueError("用例编号重复: %s" % ", ".join(duplicates[:10]))

    assistant_refs = sorted({c["assistant_ref"] for c in cases if c.get("assistant_ref")})
    if len(assistant_refs) > 1:
        raise ValueError(
            "一份测试集只能包含一个角色助手，发现多个：%s；请按助手拆成多份测试集"
            % ", ".join(assistant_refs[:10]))

    return {
        "cases": cases,
        "summary": {
            "filename": filename,
            "header_row": header_index + 1,
            "case_count": len(cases),
            "columns": {k: v for k, v in header_map.items()},
            "criteria_columns": {k: v for k, v in header_map.items() if k in _CRITERIA_FIELDS},
            "table_criteria_count": sum(1 for c in cases if c["criteria_source"] == "table"),
            "no_criteria_count": sum(1 for c in cases if c["criteria_source"] == "none"),
            "categories": sorted({c["category"] for c in cases}),
            "assistant_ref": assistant_refs[0] if assistant_refs else "",
        },
    }
