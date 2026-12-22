# -*- coding: utf-8 -*-
"""前端模块化结构最小回归测试。"""
from __future__ import annotations

import re
from pathlib import Path

import platform_engine as engine

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "prototype" / "index.html"
ASSETS = ROOT / "prototype" / "assets"
MODULES = [
    "qa.js",
    "lib/state.js",
    "lib/core.js",
    "lib/pager.js",
    "views/tasks.js",
    "views/detail.js",
    "views/reports.js",
    "views/profiles.js",
    "views/wizard.js",
    "views/system.js",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_index_is_module_shell_without_seed_or_inline_code():
    html = _read(INDEX)
    assert '__DATA__' not in html
    assert 'id="seed"' not in html
    assert '<style>' not in html
    assert '<script>' not in html
    assert re.search(r'<script type="module" src="/prototype/assets/qa\.js\?v=[^"]+"></script>', html)
    assert re.search(r'<link rel="stylesheet" href="/prototype/assets/qa\.css\?v=[^"]+">', html)
    assert 'id="v-system"' in html
    assert 'id="loginUser"' in html
    assert 'id="apiToken"' not in html
    assert 'saveApiToken()' not in html
    assert not (ROOT / "prototype" / "index.template.html").exists()


def test_lists_have_pagination_containers_and_state():
    html = _read(INDEX)
    state = _read(ASSETS / "lib" / "state.js")
    pager = _read(ASSETS / "lib" / "pager.js")
    qa = _read(ASSETS / "qa.js")
    assert 'id="recentPager"' in html
    assert 'id="taskPager"' in html
    assert 'id="reportPager"' in html
    for key in ("recent: {page:1, size:6}", "tasks: {page:1, size:20}",
                "generated: {page:1, size:10}", "reports: {page:1, size:10}",
                "audit: {page:1, size:50}"):
        assert key in state
    assert "export function paginate" in pager
    assert "export function renderPager" in pager
    assert "qa_platform_pagination_v1" in pager
    assert "function applyPagerPrefs" in qa
    assert "savePagerPrefs({tasks:S.PAGE.tasks.size,reports:S.PAGE.reports.size,audit:S.PAGE.audit.size})" in qa
    assert "function setPagerPage" in qa
    assert "function setPagerSize" in qa


def test_system_tables_are_independent_and_responsive():
    css = _read(ASSETS / "qa.css")
    system = _read(ASSETS / "views" / "system.js")
    assert ".system-table-wrap" in css
    assert "data-label" in system
    assert "system-table-audit" in system
    assert "system-table-users" in system


def test_all_modules_exist():
    for name in MODULES:
        path = ASSETS / name
        assert path.exists(), name
        assert path.stat().st_size > 0, name


def test_task_buttons_are_fixed_three():
    tasks = _read(ASSETS / "views" / "tasks.js")
    detail = _read(ASSETS / "views" / "detail.js")
    assert ">查看详细</button>" in tasks
    assert ">归档</button>" in tasks
    assert ">删除</button>" in tasks
    assert "taskDrawerActions" in detail
    assert "publishCurrentReport" not in detail
    assert "revokePublishedReport" not in detail
    assert '<tr onclick="openTaskDetail' not in tasks
    assert '<div class="card" onclick="openTaskDetail' not in tasks
    css = _read(ASSETS / "qa.css")
    assert "height:72px" in css
    assert "height:148px" in css
    assert "height:78px" in css
    assert "blankTableRows" in tasks
    assert "S.PAGE.recent.size-list.length" in tasks
    assert "S.PAGE.tasks.size-list.length" in tasks
    assert "blankRows" in _read(ASSETS / "views" / "reports.js")


def test_task_detail_refreshes_while_drawer_is_open():
    qa = _read(ASSETS / "qa.js")
    detail = _read(ASSETS / "views" / "detail.js")
    css = _read(ASSETS / "qa.css")
    assert "if(drawerOpen" in qa
    assert "refreshTaskDetail(d)" in qa
    assert "setInterval(refreshLive,15000)" in qa
    assert "visibilitychange" in qa
    assert "function refreshTaskDetail" in detail
    assert "renderRows(d.view_data||[],true)" in detail
    assert "phase-timeline" in detail
    assert "@keyframes phasePulse" in css
    assert "@keyframes phaseSweep" in css
    assert "state-running" in css


def test_report_center_has_mine_and_square():
    reports = _read(ASSETS / "views" / "reports.js")
    assert "我的报告" in reports
    assert "报告广场" in reports
    assert "publishTaskReport" in reports
    assert "revokePublishedReport" in reports


def test_audit_default_page_size_is_50():
    state = _read(ASSETS / "lib" / "state.js")
    system = _read(ASSETS / "views" / "system.js")
    qa = _read(ASSETS / "qa.js")
    assert "audit: {page:1, size:50}" in state
    assert "api/audit?page=" in system
    assert "size='+S.PAGE.audit.size" in system
    assert "setAuditPageSize" in qa
    assert "sizeAction:'setAuditPageSize(this.value)'" in system


def test_module_imports_resolve():
    for name in MODULES:
        path = ASSETS / name
        for rel in re.findall(r"from\s+['\"](\.[^'\"]+)['\"]", _read(path)):
            target = (path.parent / rel.split('?', 1)[0]).resolve()
            assert target.exists(), "%s -> %s" % (name, rel)


def test_inline_handlers_are_exposed_to_window():
    qa = _read(ASSETS / "qa.js")
    match = re.search(r"Object\.assign\(window,\{(.*?)\}\);", qa, re.S)
    assert match
    names = set(re.findall(r"\b([A-Za-z_$][\w$]*)\s*,", match.group(1)))
    names.update(re.findall(r"\b([A-Za-z_$][\w$]*)\s*$", match.group(1)))
    required = {
        "boot", "go", "openTokenModal", "saveApiToken", "renderRows",
        "renderTaskCenter", "batchAction", "openTaskDetail", "saveManualReview",
        "setMode", "createTask", "saveProf", "deleteProf", "esc",
        "loginUser", "logoutUser", "createUser", "setUserRole", "refreshSystem",
        "setReportTab", "publishTaskReport", "revokePublishedReport",
    }
    assert required <= names


def test_bootstrap_view_contains_required_sections():
    data = engine.bootstrap_view()
    assert isinstance(data.get("tasks"), list)
    assert isinstance(data.get("profiles"), list)
    assert isinstance(data.get("sample_view_data"), list)
    assert isinstance(data.get("model"), dict)
    assert "configured" in data["model"]
    assert "name" in data["model"]


def test_curl_parse_distinguishes_source_from_target():
    text = (ROOT / "prototype" / "assets" / "views" / "tasks.js").read_text(encoding="utf-8")
    assert "inputId==='ntSourceCurl'" in text
    assert "未识别到 assistantRef" in text
    assert "未识别到 CSRF" in text
    assert "isSource?r.request_method:r.message_method" in text


def test_wait_confirm_buttons_distinguish_stages():
    text = (ROOT / "prototype" / "assets" / "views" / "tasks.js").read_text(encoding="utf-8")
    assert "confirm_stage==='review'" in text
    assert "审核并提交拓展用例" in text
    assert "确认过滤字段并开始拓展" in text


def test_curl_fix_card_shows_for_source_session_error():
    text = (ROOT / "prototype" / "assets" / "views" / "detail.js").read_text(encoding="utf-8")
    assert "取数|取数会话|CSRF|source_curl|K3_COOKIE" in text
    assert "setCurlFixKind(sourceFix?'source':'target')" in text


def test_openapi_routes_registered():
    text = (ROOT / "scripts" / "server.py").read_text(encoding="utf-8")
    assert 'path == "/api/openapi/test-plans"' in text
    assert 'path.startswith("/api/openapi/test-runs/")' in text
    assert 'path.startswith("/api/openapi/test-plans/") and path.endswith("/run")' in text


def test_openapi_ui_registered():
    html = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
    assert 'data-v="openapi"' in html
    assert 'id="v-openapi"' in html
    qa = (ROOT / "prototype" / "assets" / "qa.js").read_text(encoding="utf-8")
    assert "'openapi'" in qa
    assert "loadOpenAssets" in qa


def test_openapi_page_is_guided_and_supports_api_mode():
    html = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
    for token in ("id=\"oaCurrentAgent\"", "第 1 步 · 配置 Agent", "oaTransportApi",
                  "oaApiBaseUrl", "oaImportConfirmBtn", "oaPlanSetList", "oaApiInfo"):
        assert token in html
    js = (ROOT / "prototype" / "assets" / "views" / "openapi.js").read_text(encoding="utf-8")
    assert "personal_agent_api" in js
    assert "confirmOpenCases" in js
    assert "setOpenAgentTransport" in js


def test_openapi_quick_sets_are_agent_specific():
    html = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
    assert 'id="oaSuggestedSets"' in html
    assert 'id="oaQuickSets"' in html
    assert 'onclick="quickOpenSet(\'基础查询集\')"' not in html
    js = (ROOT / "prototype" / "assets" / "views" / "openapi.js").read_text(encoding="utf-8")
    assert "suggested_sets" in js
    assert "oaQuickSets" in js


def test_openapi_review_fixes_registered():
    server = (ROOT / "scripts" / "server.py").read_text(encoding="utf-8")
    assert "except PermissionError as e:" in server
    js = (ROOT / "prototype" / "assets" / "views" / "openapi.js").read_text(encoding="utf-8")
    assert "新建 Agent 并配置推荐测试集后显示" in js


def test_openapi_page_newbie_ux_optimizations():
    html = (ROOT / "prototype" / "index.html").read_text(encoding="utf-8")
    assert "第 0 步" not in html
    assert "开始 · 选择当前 Agent" in html
    assert 'id="oaNextStep"' in html
    assert 'id="oaApiDetails"' in html
    assert "已配置则留空；粘贴新 cURL 才会覆盖" in html
    assert '<input id="oaPlanId" placeholder="系统自动生成" readonly>' in html
    assert '<select id="oaPlanProfile">' in html
    save = html.index("saveOpenPlan(this)")
    preview = html.index("previewOpenPlan()")
    publish = html.index("publishOpenPlan()")
    assert save < preview < publish

    js = (ROOT / "prototype" / "assets" / "views" / "openapi.js").read_text(encoding="utf-8")
    assert "oaNextStep" in js
    assert "oaApiDetails" in js
    assert "S.OPEN_PROFILES" in js
