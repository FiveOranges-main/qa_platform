# -*- coding: utf-8 -*-
"""解析 .xlsx 测试用例表为标准 cases 数组。

仅依赖 Python 标准库；不写文件、不保存上传内容。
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
    "expected": ("expected", "预期回答要点", "预期要点", "预期", "金标", "expected_answer"),
    "source": ("source", "来源", "用例来源"),
    "negative_criteria": ("negativecriteria", "核对关键值", "负例标准", "不通过标准", "check"),
    "reference_reason": ("referencereason", "判定依据", "判定理由", "reason"),
}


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
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if norm == _norm(alias) or _norm(alias) in norm:
                return field
    return None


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
        if "prompt" in candidate and "expected" in candidate:
            header_index, header_map = i, candidate
            break
    if header_index < 0:
        raise ValueError("未找到表头：需要同时包含“测试问题/prompt”和“预期回答要点/expected”列")

    cases = []
    for offset, row in enumerate(rows[header_index + 1:], start=1):
        values = dict(row)

        def get(field):
            col = header_map.get(field)
            return values.get(col, "").strip() if col else ""

        prompt, expected = get("prompt"), get("expected")
        if not prompt or not expected:
            continue
        case = {
            "qid": get("qid") or "XLSX-%03d" % offset,
            "category": get("category") or "未分类",
            "prompt": prompt,
            "expected": expected,
            "source": get("source") or "original",
        }
        orig = get("orig")
        if orig:
            case["orig"] = orig
        neg = get("negative_criteria")
        if neg:
            case["negative_criteria"] = neg
        reason = get("reference_reason")
        if reason:
            case["reference_reason"] = reason
        cases.append(case)

    if not cases:
        raise ValueError("Excel 中没有解析到有效用例（测试问题和预期要点不能为空）")

    qids = [c["qid"] for c in cases]
    duplicates = sorted({q for q in qids if qids.count(q) > 1})
    if duplicates:
        raise ValueError("用例编号重复: %s" % ", ".join(duplicates[:10]))

    return {
        "cases": cases,
        "summary": {
            "filename": filename,
            "header_row": header_index + 1,
            "case_count": len(cases),
            "columns": {k: v for k, v in header_map.items()},
            "categories": sorted({c["category"] for c in cases}),
        },
    }
