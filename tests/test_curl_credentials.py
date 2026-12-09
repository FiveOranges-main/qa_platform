# -*- coding: utf-8 -*-
"""cURL 解析与脱敏最小回归测试。"""
from __future__ import annotations

import pytest

from curl_credentials import extract_credentials, parse_curl_command, split_blocks

CURL = r'''curl 'https://chat.example.com/api/v1/workspace/sessions/s1/messages' \
  -H 'content-type: application/json' \
  -b 'session=FAKE_COOKIE; csrf=FAKE_CSRF' \
  --data-raw '{"prompt":"问题","assistantRef":"cs-faq"}' \
  --compressed'''


def test_parse_curl_extracts_cookie_csrf_and_assistant():
    parsed = parse_curl_command(CURL)
    assert parsed["assistant_ref"] == "cs-faq"
    assert parsed["cookies"]["session"] == "FAKE_COOKIE"
    assert parsed["cookies"]["csrf"] == "FAKE_CSRF"
    assert parsed["is_message"] is True
    assert parsed["base_url"].endswith("/api/v1/workspace")


def test_extract_credentials_sanitizes_cookie_values():
    result = extract_credentials(CURL)
    assert result["assistant_ref"] == "cs-faq"
    assert "session" in result["cookies"]
    assert "session=FAKE_COOKIE" not in result["sanitized_curl"]
    assert "FAKE_CSRF" not in result["sanitized_curl"]


def test_extract_credentials_rejects_empty_text():
    with pytest.raises(ValueError, match="cURL 文本为空"):
        extract_credentials("")
