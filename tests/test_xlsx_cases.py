# -*- coding: utf-8 -*-
"""Excel 用例解析最小回归测试。"""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from xlsx_cases import parse_xlsx_cases


def _xlsx(rows: list[list[str]]) -> bytes:
    def esc(value):
        return (str(value).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    sheet = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for ri, row in enumerate(rows, start=1):
        sheet.append('<row r="%d">' % ri)
        for ci, value in enumerate(row):
            col = chr(ord("A") + ci)
            sheet.append('<c r="%s%d" t="inlineStr"><is><t>%s</t></is></c>'
                         % (col, ri, esc(value)))
        sheet.append('</row>')
    sheet.append('</sheetData></worksheet>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", "".join(sheet))
    return buf.getvalue()


def test_parse_xlsx_cases_reads_header_and_rows():
    data = _xlsx([
        ["题号", "测试问题", "评判标准"],
        ["Q1", "如何查询订单？", "必须给出查询入口"],
        ["Q2", "如何退款？", "必须说明退款条件"],
    ])
    result = parse_xlsx_cases(data, "cases.xlsx")
    assert result["summary"]["case_count"] == 2
    assert result["summary"]["table_criteria_count"] == 2
    assert result["cases"][0]["qid"] == "Q1"
    assert result["cases"][1]["criteria_source"] == "table"


def test_parse_xlsx_cases_accepts_single_assistant_role():
    data = _xlsx([
        ["题号", "测试问题", "评判标准", "目标助手"],
        ["Q1", "问题一", "标准一", "cs-faq"],
        ["Q2", "问题二", "标准二", "cs-faq"],
    ])
    result = parse_xlsx_cases(data, "single-role.xlsx")
    assert result["summary"]["assistant_ref"] == "cs-faq"
    assert all(c["assistant_ref"] == "cs-faq" for c in result["cases"])


def test_parse_xlsx_cases_rejects_multiple_assistant_roles():
    data = _xlsx([
        ["题号", "测试问题", "评判标准", "目标助手"],
        ["Q1", "问题一", "标准一", "cs-faq"],
        ["Q2", "问题二", "标准二", "erp-query"],
    ])
    with pytest.raises(ValueError, match="只能包含一个角色助手"):
        parse_xlsx_cases(data)


def test_parse_xlsx_cases_rejects_duplicate_qid():
    data = _xlsx([
        ["题号", "测试问题", "评判标准"],
        ["Q1", "问题一", "标准一"],
        ["Q1", "问题二", "标准二"],
    ])
    with pytest.raises(ValueError, match="用例编号重复"):
        parse_xlsx_cases(data)


def test_parse_xlsx_preview_metadata():
    data = _xlsx([
        ["题号", "测试问题", "评判标准"],
        ["Q1", "问题一", "标准一"],
    ])
    result = parse_xlsx_cases(data, "cases.xlsx", use_ai=False)
    assert result["preview"]["parse_source"] == "deterministic"
    assert result["preview"]["requires_confirm"] is True
    assert result["preview"]["mapping"]["prompt"] == "B"


def test_parse_xlsx_ai_mapping_only(monkeypatch):
    import xlsx_cases

    class FakeMJ:
        @staticmethod
        def call_chat(messages):
            return json.dumps({
                "header_row": 2,
                "data_start_row": 3,
                "mapping": {"qid": "A", "prompt": "B", "expected": "C"},
                "ignored_columns": ["D"],
                "confidence": 0.91,
                "warnings": ["自定义表头"],
            }, ensure_ascii=False)

    monkeypatch.setattr(xlsx_cases, "_get_model_judge", lambda: FakeMJ)
    data = _xlsx([
        ["说明行", "", ""],
        ["编号", "题目", "验收标准"],
        ["Q1", "问题一", "标准一"],
    ])
    result = parse_xlsx_cases(data, "ai.xlsx")
    assert result["preview"]["parse_source"] == "ai"
    assert result["preview"]["mapping"]["prompt"] == "B"
    assert result["cases"][0]["prompt"] == "问题一"
    assert result["cases"][0]["expected"] == "标准一"


def test_parse_xlsx_ai_rejects_invalid_mapping(monkeypatch):
    import xlsx_cases

    class FakeMJ:
        @staticmethod
        def call_chat(messages):
            return json.dumps({
                "header_row": 1,
                "data_start_row": 2,
                "mapping": {"qid": "A", "prompt": "Z"},
                "confidence": 0.9,
            }, ensure_ascii=False)

    monkeypatch.setattr(xlsx_cases, "_get_model_judge", lambda: FakeMJ)
    data = _xlsx([
        ["编号", "题目", "验收标准"],
        ["Q1", "问题一", "标准一"],
    ])
    with pytest.raises(ValueError, match="AI 映射的列不存在"):
        parse_xlsx_cases(data, "bad-ai.xlsx")


def test_parse_xlsx_low_confidence_uses_ai(monkeypatch):
    import xlsx_cases

    class FakeMJ:
        @staticmethod
        def call_chat(messages):
            return json.dumps({
                "header_row": 1,
                "data_start_row": 2,
                "mapping": {"qid": "A", "prompt": "B", "expected": "C"},
                "confidence": 0.95,
            }, ensure_ascii=False)

    monkeypatch.setattr(xlsx_cases, "_get_model_judge", lambda: FakeMJ)
    data = _xlsx([
        ["题号备注", "测试问题备注", "评判标准备注"],
        ["Q1", "问题一", "标准一"],
    ])
    result = parse_xlsx_cases(data, "low-confidence.xlsx")
    assert result["preview"]["parse_source"] == "ai"
    assert result["preview"]["confidence"] == 0.95
    assert result["cases"][0]["prompt"] == "问题一"


def test_parse_xlsx_low_confidence_invalid_ai_falls_back(monkeypatch):
    import xlsx_cases

    class FakeMJ:
        @staticmethod
        def call_chat(messages):
            return json.dumps({
                "header_row": 1,
                "data_start_row": 2,
                "mapping": {"qid": "A", "prompt": "B", "expected": "Z"},
                "confidence": 0.95,
            }, ensure_ascii=False)

    monkeypatch.setattr(xlsx_cases, "_get_model_judge", lambda: FakeMJ)
    data = _xlsx([
        ["题号备注", "测试问题备注", "评判标准备注"],
        ["Q1", "问题一", "标准一"],
    ])
    result = parse_xlsx_cases(data, "low-confidence-invalid-ai.xlsx")
    assert result["preview"]["parse_source"] == "deterministic"
    assert any("低置信度" in x for x in result["preview"]["warnings"])


def test_parse_xlsx_low_confidence_ai_failure_falls_back(monkeypatch):
    import xlsx_cases

    class FakeMJ:
        @staticmethod
        def call_chat(messages):
            raise RuntimeError("model unavailable")

    monkeypatch.setattr(xlsx_cases, "_get_model_judge", lambda: FakeMJ)
    data = _xlsx([
        ["题号备注", "测试问题备注", "评判标准备注"],
        ["Q1", "问题一", "标准一"],
    ])
    result = parse_xlsx_cases(data, "fallback.xlsx")
    assert result["preview"]["parse_source"] == "deterministic"
    assert any("低置信度" in x for x in result["preview"]["warnings"])
