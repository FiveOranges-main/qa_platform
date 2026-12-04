# -*- coding: utf-8 -*-
"""从用户粘贴的 cURL 中解析凭证，并生成不含 Cookie 的安全 cURL 文本。

Cookie / CSRF 只返回给调用方用于内存注入，不写文件、不写日志。
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

_COOKIE_FLAGS = ("-b", "--cookie")
_DATA_FLAGS = ("--data-raw", "--data-binary", "--data")
_CSRF_HEADERS = {"x-csrf-token", "csrf-token", "x-xsrf-token", "x-csrftoken"}


def _normalize(block: str) -> str:
    return re.sub(r"\\\r?\n\s*", " ", block).strip()


def split_blocks(text: str) -> list[str]:
    """按空行或紧邻的 curl 命令拆分，兼容浏览器一次复制多条请求。"""
    raw = str(text or "").strip()
    if not raw:
        return []
    parts = re.split(r"\n(?=\s*curl(?:\.exe)?\s)|\n\s*\n", raw)
    return [b.strip() for b in parts if b.strip()]


def _quoted_value(pattern, text):
    m = re.search(pattern, text, re.S)
    if not m:
        return None
    return m.group(1) or m.group(2) or m.group(3) or ""


def _parse_cookie_header(value: str) -> dict:
    out = {}
    for part in str(value or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if k:
            out[k] = v
    return out


def parse_curl_command(block: str) -> dict:
    """解析单个 cURL 命令。"""
    t = _normalize(block)
    url_m = re.search(r"https?://[^\s'\"]+", t)
    method_m = re.search(r"-X\s+(\w+)", t)
    body = _quoted_value(
        r"--data(?:-raw|-binary)?\s+(?:\"((?:\\.|[^\"\\])*)\"|'((?:[^']|\\')*)'|([^\s]+))", t)
    if body and body.startswith(('"', "'")):
        body = body[1:-1]
        body = re.sub(r'\\(["\\])', r"\1", body)

    headers = []
    for hm in re.finditer(r"-H\s+(?:\"((?:\\.|[^\"\\])*)\"|'((?:[^']|\\')*)'|([^\s]+))", t, re.S):
        raw = hm.group(1) or hm.group(2) or hm.group(3) or ""
        raw = re.sub(r'\\(["\\])', r"\1", raw)
        if ":" in raw:
            name, value = raw.split(":", 1)
            headers.append((name.strip(), value.strip(), raw))

    cookies = {}
    csrf = ""
    kept_headers = []
    for name, value, raw in headers:
        low = name.lower()
        if low == "cookie":
            cookies.update(_parse_cookie_header(value))
            continue
        if low in _CSRF_HEADERS:
            csrf = value
            continue
        kept_headers.append((name, value))

    for flag in _COOKIE_FLAGS:
        val = _quoted_value(re.escape(flag) + r"\s+(?:\"((?:\\.|[^\"\\])*)\"|'((?:[^']|\\')*)'|([^\s]+))", t)
        if val:
            cookies.update(_parse_cookie_header(val))

    url = url_m.group(0) if url_m else ""
    base_url = url.split("/sessions")[0] if "/sessions" in url else ""
    if not base_url and url:
        p = urlsplit(url)
        base_url = "%s://%s" % (p.scheme, p.netloc)

    assistant_ref = ""
    if body:
        m = re.search(r'"assistantRef"\s*:\s*"([^"]+)"', body)
        assistant_ref = m.group(1) if m else ""

    return {
        "url": url,
        "base_url": base_url,
        "method": (method_m.group(1).upper() if method_m else ("POST" if body else "GET")),
        "body": body or "",
        "headers": kept_headers,
        "cookies": cookies,
        "csrf": csrf,
        "assistant_ref": assistant_ref,
        "is_message": "/messages" in url,
    }


def _shell_quote(value: str) -> str:
    return "'" + str(value or "").replace("'", "'\\''") + "'"


def format_curl(parsed: dict) -> str:
    lines = ["curl --url %s" % _shell_quote(parsed.get("url", ""))]
    method = parsed.get("method")
    if method and method != "GET":
        lines.append("-X %s" % method)
    for name, value in parsed.get("headers", []):
        lines.append("-H %s" % _shell_quote("%s: %s" % (name, value)))
    if parsed.get("body"):
        lines.append("--data-raw %s" % _shell_quote(parsed["body"]))
    return " \\\n  ".join(lines)


def extract_credentials(text: str) -> dict:
    """解析 cURL 文本，返回凭证与脱敏后的 cURL。"""
    parsed = [parse_curl_command(b) for b in split_blocks(text)]
    if not parsed:
        raise ValueError("cURL 文本为空")
    cookies = {}
    csrf = ""
    assistant_ref = ""
    for item in parsed:
        cookies.update(item["cookies"])
        csrf = csrf or item["csrf"]
        assistant_ref = assistant_ref or item["assistant_ref"]
    session_blocks = [x for x in parsed if "/sessions" in x.get("url", "")]
    base_url = (session_blocks[0]["base_url"] if session_blocks else
                next((x["base_url"] for x in parsed if x.get("base_url")), ""))
    cookie_text = "; ".join("%s=%s" % (k, v) for k, v in cookies.items())
    safe = "\n\n".join(format_curl(item) for item in parsed)
    return {
        "cookie": cookie_text,
        "cookies": cookies,
        "csrf": csrf,
        "assistant_ref": assistant_ref,
        "base_url": base_url,
        "sanitized_curl": safe,
        "block_count": len(parsed),
        "has_message": any(x["is_message"] for x in parsed),
    }


def mask_summary(parsed: dict) -> dict:
    cookies = parsed.get("cookies") or {}
    return {
        "cookie_names": sorted(cookies.keys()),
        "cookie_count": len(cookies),
        "csrf_found": bool(parsed.get("csrf")),
        "assistant_ref": parsed.get("assistant_ref", ""),
        "base_url": parsed.get("base_url", ""),
        "block_count": parsed.get("block_count", 0),
    }
