# -*- coding: utf-8 -*-
"""解析 .xlsx 测试用例表为标准 cases 数组。

仅依赖 Python 标准库；不写文件、不保存上传内容。
支持表内评判标准列缺失：此时 case.criteria_source = "none"，后续按五维评分。
"""
from __future__ import annotations

import io
import json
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


def _match_field_detail(header: str) -> tuple[str | None, float, bool]:
    """返回 (字段, 置信度, 是否歧义)。精确别名 1.0，包含匹配 0.7。"""
    norm = _norm(header)
    if not norm:
        return None, 0.0, False
    exact = set()
    candidates = []
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            a = _norm(alias)
            if not a:
                continue
            if a == norm:
                exact.add(field)
            elif a in norm:
                candidates.append((len(a), field))
    if exact:
        return sorted(exact)[0], 1.0, len(exact) > 1
    if candidates:
        field = max(candidates)[1]
        ambiguous = len({f for _, f in candidates}) > 1
        return field, 0.7, ambiguous
    return None, 0.0, False


def _match_field(header: str):
    return _match_field_detail(header)[0]


def _header_map_with_confidence(row: list[tuple[str, str]]) -> tuple[dict[str, str], float]:
    mapping = {}
    scores = []
    ambiguous = False
    for col, value in row:
        field, score, is_ambiguous = _match_field_detail(value)
        ambiguous = ambiguous or is_ambiguous
        if field and field not in mapping:
            mapping[field] = col
            scores.append(score)
    if not mapping:
        return {}, 0.0
    confidence = sum(scores) / len(scores)
    if ambiguous:
        confidence -= 0.15
    return mapping, max(0.0, min(1.0, confidence))


def _header_map(row: list[tuple[str, str]]) -> dict[str, str]:
    return _header_map_with_confidence(row)[0]


def _get_model_judge():
    import model_judge
    return model_judge


def _sheet_preview(rows: list[list[tuple[str, str]]], max_rows: int = 20,
                   max_cols: int = 26, max_chars: int = 120) -> list[dict]:
    preview = []
    for row_no, row in enumerate(rows[:max_rows], start=1):
        cells = []
        for col, value in row[:max_cols]:
            text = str(value or "")
            cells.append({"col": col, "value": text[:max_chars]})
        preview.append({"row": row_no, "cells": cells})
    return preview


def _extract_json(text: str) -> dict:
    s = str(text or "").strip()
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 未返回 JSON 对象")
    return json.loads(s[start:end + 1])


def _ai_header_mapping(rows: list[list[tuple[str, str]]]) -> dict:
    """只在确定性解析失败时调用；AI 只返回表结构映射，不改写单元格内容。"""
    mj = _get_model_judge()
    fields = sorted(_ALIASES)
    system = (
        "你是 Excel 测试表结构识别器。只识别表头和列映射，不改写任何单元格内容。"
        "只输出 JSON。结构："
        '{"header_row":1,"data_start_row":2,"mapping":{"qid":"A","prompt":"B"},'
        '"ignored_columns":["C"],"confidence":0.0,"warnings":[]}。'
        "mapping 的 key 必须从给定 fields 中选择，value 必须是 Excel 列字母。"
        "prompt 必须映射。不要输出 cases，不要输出测试题内容。"
    )
    user = json.dumps({
        "allowed_fields": fields,
        "preview_rows": _sheet_preview(rows),
    }, ensure_ascii=False)
    obj = _extract_json(mj.call_chat([
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]))
    header_row = int(obj.get("header_row") or 0)
    if header_row < 1 or header_row > len(rows):
        raise ValueError("AI 返回的表头行号无效")
    mapping = obj.get("mapping") or {}
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("AI 未返回列映射")
    mapping = {str(k): str(v).strip().upper() for k, v in mapping.items() if str(v).strip()}
    if "prompt" not in mapping:
        raise ValueError("AI 未映射 prompt 列")
    for field, col in mapping.items():
        if field not in _ALIASES:
            raise ValueError("AI 返回未知字段: %s" % field)
        if not re.fullmatch(r"[A-Z]+", col):
            raise ValueError("AI 返回非法列名: %s" % col)
    cols = list(mapping.values())
    if len(set(cols)) != len(cols):
        raise ValueError("AI 返回重复列映射")
    header_values = dict(rows[header_row - 1])
    for col in cols:
        if col not in header_values:
            raise ValueError("AI 映射的列不存在: %s" % col)
    data_start_row = int(obj.get("data_start_row") or header_row + 1)
    if data_start_row < header_row + 1:
        data_start_row = header_row + 1
    confidence = obj.get("confidence")
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "header_index": header_row - 1,
        "header_map": mapping,
        "start_index": data_start_row - 1,
        "confidence": confidence,
        "ignored_columns": [str(x).upper() for x in (obj.get("ignored_columns") or [])],
        "warnings": [str(x) for x in (obj.get("warnings") or [])],
    }


def parse_xlsx_cases(data: bytes, filename: str = "", use_ai: bool = True) -> dict:
    """解析 xlsx bytes，返回 {"cases": [...], "summary": {...}}。"""
    if not data:
        raise ValueError("Excel 文件为空")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            rows = _sheet_rows(zf)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise ValueError("无法解析 Excel 文件，请确认是 .xlsx 格式: %s" % e)

    ai_info = None
    fallback_warnings = []
    header_index, header_map, header_confidence = -1, {}, 0.0
    for i, row in enumerate(rows[:30]):
        candidate, confidence = _header_map_with_confidence(row)
        has_prompt = "prompt" in candidate
        has_anchor = "qid" in candidate or any(f in candidate for f in _CRITERIA_FIELDS)
        if has_prompt and has_anchor:
            header_index, header_map, header_confidence = i, candidate, confidence
            break
    if header_index < 0 and use_ai:
        try:
            ai_info = _ai_header_mapping(rows)
            header_index = ai_info["header_index"]
            header_map = ai_info["header_map"]
        except Exception as e:
            raise ValueError("未找到表头，且 AI 结构识别失败: %s" % e)
    elif 0 <= header_index and header_confidence < 0.8 and use_ai:
        deterministic_index, deterministic_map = header_index, header_map
        try:
            ai_info = _ai_header_mapping(rows)
            header_index = ai_info["header_index"]
            header_map = ai_info["header_map"]
        except Exception as e:
            header_index, header_map = deterministic_index, deterministic_map
            fallback_warnings.append("低置信度表头已使用确定性结果，AI 结构识别失败: %s" % e)
    if header_index < 0:
        raise ValueError("未找到表头：需要“测试问题/prompt”列，并建议包含题号或评判标准列")

    start_index = ai_info["start_index"] if ai_info else header_index + 1
    cases = []
    for offset, row in enumerate(rows[start_index:], start=1):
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
        "preview": {
            "parse_source": "ai" if ai_info else "deterministic",
            "header_row": header_index + 1,
            "data_start_row": start_index + 1,
            "mapping": {k: v for k, v in header_map.items()},
            "confidence": ai_info.get("confidence", 1.0) if ai_info else header_confidence,
            "ignored_columns": ai_info.get("ignored_columns", []) if ai_info else [],
            "warnings": (ai_info.get("warnings", []) if ai_info else []) + fallback_warnings,
            "requires_confirm": True,
        },
    }
