# -*- coding: utf-8 -*-
"""标准库 HTTP 服务：REST 接口 + 报告文件 + 原型页面。"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import audit_store
import credential_store
import session_store
import user_store
from curl_credentials import extract_credentials, parse_curl_command, split_blocks
from platform_config import load_config, project_root, run_dir
from xlsx_cases import parse_xlsx_cases
import platform_engine as engine
import platform_store as store
import openapi_engine

class Handler(BaseHTTPRequestHandler):
    server_version = "QAPlatform/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _server_cfg(self):
        return load_config()["server"]

    def _cors_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return None
        allowed = self._server_cfg().get("allowed_origins") or []
        return origin if origin in allowed else None

    def _provided_token(self, query=""):
        auth = self.headers.get("Authorization", "")
        provided = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if not provided:
            provided = str(self.headers.get("X-Session-Token") or "").strip()
        if not provided:
            provided = (parse_qs(query).get("token") or [""])[0]
        return provided

    def _session_user(self, token):
        if not token:
            return None
        item = session_store.get(token)
        if not item:
            return None
        fresh = user_store.get_user(item["username"])
        if not fresh:
            return None
        return {"username": item["username"], "role": fresh.get("role", "viewer"),
                "source": "session", "token": token}

    def _actor(self, query=""):
        token = self._provided_token(query)
        api_token = self._server_cfg().get("api_token")
        if api_token and token == api_token:
            return {"username": "api-token", "name": "API Token", "role": "admin",
                    "source": "api_token"}
        user = self._session_user(token)
        if user:
            return user
        if not api_token and not user_store.has_users():
            return {"username": "local", "name": "本机用户", "role": "admin",
                    "source": "local"}
        return None

    def _authorized(self, query=""):
        return self._actor(query) is not None

    def _current_actor(self):
        return getattr(self, "actor", None) or {
            "username": "local", "role": "admin", "source": "local"}

    def _query_one(self, query, key):
        values = parse_qs(query or "").get(key) or []
        return values[0] if values else ""

    def _require_admin(self):
        if (self._current_actor() or {}).get("role") != "admin":
            raise PermissionError("需要管理员权限")

    def _require_task(self, task_id, write=False):
        row = store.get_task(task_id)
        if not engine.can_access_task(row, self._current_actor(), write=write):
            raise KeyError(task_id)
        return row

    def _can_access_all_tasks(self):
        return engine.can_access_task({"owner": None}, self._current_actor(), write=True)

    def _audit_get_path(self, path):
        if path in ("/api/health", "/health", "/api/session", "/session"):
            return False
        if path in ("/api/tasks", "/tasks", "/api/reports", "/reports-list",
                    "/api/audit", "/audit", "/api/users", "/users",
                    "/api/credentials", "/credentials"):
            return True
        return (path.startswith("/api/tasks/") or
                (path.startswith("/tasks/") and path.endswith("/report")) or
                (path.startswith("/reports/") and path.endswith("/report")))

    def _require_auth(self, path, query=""):
        if path in ("/api/health", "/health", "/api/login", "/api/session", "/session"):
            return True
        if path.startswith("/reports/") and path.endswith("/report"):
            return True
        if path in ("/", "/prototype", "/prototype/index.html") or path.startswith(("/assets/", "/prototype/")):
            return True
        self.actor = self._actor(query)
        return self.actor is not None

    def _allowed_write(self, path, body):
        if path in ("/api/login", "/api/logout"):
            return True
        role = (getattr(self, "actor", None) or {}).get("role")
        if role == "admin":
            return True
        if role != "tester":
            return False
        if path in ("/api/credentials/import", "/api/curl/parse"):
            return True
        if path in ("/api/reports/publish", "/reports/publish",
                    "/api/reports/revoke", "/reports/revoke"):
            return True
        if path in ("/api/tasks", "/tasks", "/api/cases/import", "/cases/import"):
            return True
        if path.startswith("/api/openapi/"):
            if path.endswith("/run"):
                return True
            return False
        if path in ("/api/tasks/batch", "/tasks/batch"):
            action = str((body or {}).get("action") or "")
            return action in ("cancel", "resume", "rerun")
        if path.startswith("/api/tasks/"):
            return True
        return False

    def _send(self, code, body, content_type="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        origin = self._cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        meta = getattr(self, "_audit_meta", None)
        if meta:
            try:
                result = meta.get("result")
                if result is None:
                    result = {"ok": 200 <= code < 400}
                audit_store.append(meta.get("method", ""), meta.get("path", ""),
                                   getattr(self, "actor", None), code,
                                   meta.get("body") or {}, result)
            except Exception:
                pass
        self._send(code, obj)

    def _auth_info(self, query=""):
        actor = self._actor(query)
        auth_mode = "api_token" if (actor or {}).get("source") == "api_token" else (
            "session" if (actor or {}).get("source") == "session" else
            "local" if (actor or {}).get("source") == "local" else "required")
        role = (actor or {}).get("role") or "anonymous"
        return {
            "user": actor,
            "auth_mode": auth_mode,
            "users_exist": user_store.has_users(),
            "permissions": {
                "read": role in ("admin", "tester", "viewer") or auth_mode == "local",
                "write": role in ("admin", "tester"),
                "admin": role == "admin",
            },
        }

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ValueError("请求体不是合法 JSON")

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path).rstrip("/") or "/"
        self._audit_meta = None
        try:
            if not self._require_auth(path, parts.query):
                audit_store.append("GET", path, None, 401, {}, {"ok": False})
                return self._json(401, {"error": "unauthorized"})
            if self._audit_get_path(path):
                self._audit_meta = {"method": "GET", "path": path, "body": {}}
            if path in ("/api/health", "/health"):
                model = load_config()["model"]
                key_env = model.get("api_key_env") or "QA_MODEL_API_KEY"
                worker = engine.worker_status()
                if not worker.get("alive"):
                    engine.start_background()
                    worker = engine.worker_status()
                return self._json(200, {
                    "ok": True,
                    "database": store.backend_name(),
                    "tasks": len(store.list_tasks()),
                    "model_configured": bool(model.get("api_url") and os.environ.get(key_env)),
                    "model_name": model.get("name", ""),
                    "worker": worker,
                    "adapters": engine.adapter_status(),
                })
            if path == "/api/openapi/test-plans":
                if self._query_one(parts.query, "all") in ("1", "true", "yes"):
                    self._require_admin()
                    return self._json(200, openapi_engine.list_all_plans())
                return self._json(200, openapi_engine.list_public_plans())
            if path.startswith("/api/openapi/test-runs/"):
                run_id = path.split("/")[-1]
                return self._json(200, openapi_engine.get_run(run_id, self._current_actor()))
            if path in ("/api/openapi/agents", "/api/openapi/test-sets",
                        "/api/openapi/test-cases") or path.startswith("/api/openapi/test-plans/"):
                self._require_admin()
                if path == "/api/openapi/agents":
                    return self._json(200, openapi_engine.list_agents())
                if path == "/api/openapi/test-sets":
                    return self._json(200, openapi_engine.list_test_sets())
                if path == "/api/openapi/test-cases":
                    return self._json(200, openapi_engine.list_test_cases(
                        set_id=self._query_one(parts.query, "set_id"),
                        agent_id=self._query_one(parts.query, "agent_id"),
                        enabled_only=False))
                if path.endswith("/preview"):
                    plan_id = path.split("/")[-2]
                    return self._json(200, openapi_engine.preview_plan(plan_id))
            if path in ("/api/bootstrap", "/bootstrap"):
                data = engine.bootstrap_view(self._current_actor())
                data["auth"] = self._auth_info(parts.query)
                data["reports"] = engine.list_report_views()
                return self._json(200, data)
            if path in ("/api/session", "/session"):
                return self._json(200, self._auth_info(parts.query))
            if path in ("/api/users", "/users"):
                if not (getattr(self, "actor", None) or {}).get("role") == "admin":
                    return self._json(403, {"error": "需要管理员权限"})
                return self._json(200, user_store.list_users())
            if path in ("/api/audit", "/audit"):
                if not (getattr(self, "actor", None) or {}).get("role") == "admin":
                    return self._json(403, {"error": "需要管理员权限"})
                q = parse_qs(parts.query)
                if any(k in q for k in ("page", "size", "keyword", "actor", "status")):
                    return self._json(200, audit_store.read_page(
                        q.get("page", ["1"])[0], q.get("size", ["50"])[0],
                        q.get("keyword", [""])[0], q.get("actor", [""])[0],
                        q.get("status", [""])[0]))
                return self._json(200, audit_store.read(q.get("limit", ["200"])[0]))
            if path in ("/api/tasks", "/tasks"):
                return self._json(200, engine.list_views(self._current_actor()))
            if path in ("/api/reports", "/reports-list"):
                return self._json(200, engine.list_report_views())
            if path in ("/api/profiles", "/profiles"):
                return self._json(200, engine.profiles_view())
            if path in ("/api/credentials", "/credentials"):
                return self._json(200, credential_store.list_credentials(
                    engine.actor_name(self._current_actor()),
                    include_all=self._can_access_all_tasks()))
            if path.startswith("/api/tasks/"):
                tail = path[len("/api/tasks/"):].split("/")
                task_id = tail[0]
                self._require_task(task_id, write=False)
                if len(tail) == 1:
                    return self._json(200, engine.get_task_view(task_id, self._current_actor()))
                what = tail[1]
                rd = run_dir(task_id)
                if what == "cases":
                    data = (rd / "cases.json")
                elif what == "progress":
                    data = (rd / "progress.json")
                elif what == "results":
                    data = (rd / "results.json")
                elif what == "events":
                    return self._json(200, store.events(task_id))
                elif what == "review-queue":
                    data = (rd / "review_queue.json")
                    if not data.exists():
                        data = (rd / "pending_rejudge.json")
                elif what == "view-data":
                    return self._json(200, engine.view_data(task_id))
                elif what == "manual-review":
                    return self._json(200, engine.manual_review_view(task_id))
                elif what == "stability":
                    rd = run_dir(task_id)
                    data = engine._read(rd / "stability_compare.json", {})
                    if not data:
                        data = engine._build_stability(
                            rd, engine._read(rd / "task.json", {}),
                            engine._read(rd / "cases.json", []) or [],
                            engine._read(rd / "results.json", {}) or {})
                    return self._json(200, data)
                else:
                    return self._json(404, {"error": "unknown task resource"})
                return self._json(200, json.loads(data.read_text(encoding="utf-8")) if data.exists() else {})
            if path.startswith("/reports/") and path.endswith("/report"):
                publication_id = path[len("/reports/"):-len("/report")]
                publication = store.get_report_publication(publication_id)
                if not publication or publication.get("revoked_at"):
                    return self._json(404, {"error": "report not found"})
                report = Path(publication["report_path"])
                if not report.is_file():
                    return self._json(404, {"error": "report not found"})
                headers = {}
                download = (parse_qs(parts.query).get("download") or [""])[0].lower()
                if download in ("1", "true", "yes"):
                    headers["Content-Disposition"] = (
                        'attachment; filename="report_%s.html"' % publication_id)
                return self._send(200, report.read_text(encoding="utf-8"),
                                  "text/html; charset=utf-8", headers)
            if path.startswith("/tasks/") and path.endswith("/report"):
                task_id = path[len("/tasks/"):-len("/report")]
                self._require_task(task_id, write=False)
                report = run_dir(task_id) / "report.html"
                if not report.exists():
                    return self._json(404, {"error": "report not found"})
                headers = {}
                download = (parse_qs(parts.query).get("download") or [""])[0].lower()
                if download in ("1", "true", "yes"):
                    safe_id = task_id.replace("/", "_").replace("\\", "_")
                    headers["Content-Disposition"] = 'attachment; filename="report_%s.html"' % safe_id
                return self._send(200, report.read_text(encoding="utf-8"),
                                  "text/html; charset=utf-8", headers)
            if path in ("/", "/prototype", "/prototype/index.html"):
                return self._serve_prototype()
            return self._serve_file(path)
        except KeyError:
            return self._json(404, {"error": "not found"})
        except PermissionError as e:
            return self._json(403, {"error": str(e)})
        except RuntimeError as e:
            return self._json(502, {"error": str(e)})
        except Exception as e:
            return self._json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path).rstrip("/") or "/"
        self._audit_meta = {"method": "POST", "path": path, "body": {}}
        try:
            if not self._require_auth(path, parts.query):
                return self._json(401, {"error": "unauthorized"})
            body = self._body()
            self._audit_meta["body"] = body
            if not self._allowed_write(path, body):
                return self._json(403, {"error": "当前角色没有此操作权限"})
            if path in ("/api/login", "/login"):
                username = str(body.get("username") or "").strip()
                user = user_store.verify_user(username, body.get("password", ""))
                if not user:
                    return self._json(401, {"error": "用户名或密码错误"})
                token = session_store.issue(username, user["role"])
                self.actor = {"username": username, "role": user["role"], "source": "session"}
                return self._json(200, {"token": token, "user": user})
            if path in ("/api/logout", "/logout"):
                token = self._provided_token(parts.query)
                session_store.delete(token)
                return self._json(200, {"logged_out": True})
            if path in ("/api/users/create", "/users/create"):
                if (getattr(self, "actor", None) or {}).get("role") != "admin":
                    return self._json(403, {"error": "需要管理员权限"})
                return self._json(201, user_store.create_user(
                    body.get("username"), body.get("password"), body.get("role") or "tester"))
            if path.startswith("/api/users/") or path.startswith("/users/"):
                if (getattr(self, "actor", None) or {}).get("role") != "admin":
                    return self._json(403, {"error": "需要管理员权限"})
                prefix = "/api/users/" if path.startswith("/api/users/") else "/users/"
                tail = path[len(prefix):].split("/")
                username = tail[0] if tail else ""
                action = tail[1] if len(tail) > 1 else ""
                if action == "role":
                    return self._json(200, user_store.set_role(username, body.get("role")))
                if action == "password":
                    return self._json(200, user_store.set_password(username, body.get("password")))
                if action == "delete":
                    return self._json(200, user_store.delete_user(username))
                return self._json(404, {"error": "unknown user action"})
            if path in ("/api/credentials/import", "/credentials/import"):
                parsed = extract_credentials(body.get("curl_text", ""))
                owner = engine.actor_name(self._current_actor())
                credential_id = credential_store.scoped_id(
                    owner, body.get("credential_id") or "default")
                summary = credential_store.put(
                    body.get("cookie_env") or "QA_COOKIE", credential_id, parsed)
                return self._json(200, summary)
            if path in ("/api/curl/parse", "/curl/parse"):
                text = str(body.get("curl_text") or "").strip()
                if not text:
                    return self._json(400, {"error": "请先粘贴 cURL"})
                try:
                    parsed = extract_credentials(text)
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
                blocks = [parse_curl_command(b) for b in split_blocks(text)]
                message = next((b for b in blocks if b.get("is_message")), {})
                return self._json(200, {
                    "assistant_ref": parsed.get("assistant_ref", ""),
                    "base_url": parsed.get("base_url", ""),
                    "message_method": message.get("method", ""),
                    "request_method": blocks[0].get("method", "") if blocks else "",
                    "has_message": bool(parsed.get("has_message")),
                    "block_count": parsed.get("block_count", 0),
                    "cookie_names": sorted(parsed.get("cookies", {}).keys()),
                    "cookie_count": len(parsed.get("cookies", {})),
                    "csrf_found": bool(parsed.get("csrf")),
                    "sanitized_curl": parsed.get("sanitized_curl", ""),
                })
            if path in ("/api/credentials/clear", "/credentials/clear"):
                credential_store.clear()
                return self._json(200, {"cleared": True})
            if path in ("/api/cases/import", "/cases/import"):
                try:
                    raw = base64.b64decode(body.get("content_base64", ""), validate=True)
                except Exception:
                    return self._json(400, {"error": "Excel 内容的 base64 编码无效"})
                try:
                    return self._json(200, parse_xlsx_cases(raw, body.get("filename", "")))
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
            if path.startswith("/api/openapi/"):
                try:
                    actor = self._current_actor()
                    if path == "/api/openapi/agents":
                        return self._json(410, {"error": "Agent 由正式 API 实时获取，不允许手工配置"})
                    if path == "/api/openapi/test-sets":
                        self._require_admin()
                        return self._json(200, openapi_engine.save_test_set(body, actor))
                    if path.startswith("/api/openapi/test-sets/") and path.endswith("/cases"):
                        self._require_admin()
                        set_id = path.split("/")[-2]
                        return self._json(200, openapi_engine.import_test_cases(
                            set_id, body.get("cases") or [], actor))
                    if path == "/api/openapi/test-plans":
                        self._require_admin()
                        return self._json(200, openapi_engine.save_test_plan(body, actor))
                    if path.startswith("/api/openapi/test-plans/") and path.endswith("/publish"):
                        self._require_admin()
                        plan_id = path.split("/")[-2]
                        return self._json(200, openapi_engine.publish_test_plan(plan_id, actor))
                    if path.startswith("/api/openapi/test-plans/") and path.endswith("/run"):
                        plan_id = path.split("/")[-2]
                        return self._json(202, openapi_engine.run_plan(plan_id, body, actor))
                except PermissionError as e:
                    return self._json(403, {"error": str(e)})
                except RuntimeError as e:
                    return self._json(502, {"error": str(e)})
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
            if path in ("/api/reports/publish", "/reports/publish"):
                task_id = str(body.get("task_id") or "").strip()
                if not task_id:
                    return self._json(400, {"error": "缺少 task_id"})
                return self._json(201, engine.publish_report(
                    task_id, self._current_actor(),
                    {"include_answers": body.get("include_answers", True)}))
            if path in ("/api/reports/revoke", "/reports/revoke"):
                publication_id = str(body.get("publication_id") or "").strip()
                if not publication_id:
                    return self._json(400, {"error": "缺少 publication_id"})
                return self._json(200, engine.revoke_report(
                    publication_id, self._current_actor()))
            if path in ("/api/tasks/batch", "/tasks/batch"):
                ids = body.get("ids") or []
                if not isinstance(ids, list):
                    return self._json(400, {"error": "ids 必须是数组"})
                if not self._can_access_all_tasks():
                    ids = [tid for tid in ids
                           if engine.can_access_task(store.get_task(tid), self._current_actor(), write=True)]
                action = str(body.get("action") or "").strip()
                if action not in ("cancel", "resume", "rerun", "archive", "unarchive", "delete", "restore", "purge"):
                    return self._json(400, {"error": "不支持的批量操作"})
                return self._json(200, engine.batch_tasks(ids, action))
            if path in ("/api/tasks", "/tasks"):
                result = engine.create_task(body, self._current_actor())
                return self._json(201 if not result.get("existing") else 200, result)
            if path in ("/api/profiles/create", "/profiles/create"):
                return self._json(201, engine.create_profile(body))
            if path in ("/api/profiles/delete", "/profiles/delete"):
                name = str(body.get("name") or "").strip()
                if not name:
                    return self._json(400, {"error": "缺少判卷标准名称"})
                try:
                    return self._json(200, engine.delete_profile(name))
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
            if path in ("/api/profiles", "/profiles"):
                return self._json(200, engine.save_profile_version(body.get("name", ""), body))
            if path.startswith("/api/tasks/"):
                tail = path[len("/api/tasks/"):].split("/")
                task_id, action = tail[0], tail[1] if len(tail) > 1 else ""
                self._require_task(task_id, write=True)
                if action == "curl":
                    kind = body.get("kind") or "target"
                    default_env = "K3_COOKIE" if kind == "source" else "QA_COOKIE"
                    return self._json(200, engine.update_task_curl(
                        task_id, body.get("curl_text", ""), body.get("cookie_env") or default_env,
                        self._current_actor(), kind=kind))
                if action == "settings":
                    return self._json(200, engine.update_task_settings(task_id, body))
                if action == "manual-review":
                    return self._json(200, engine.save_manual_review(task_id, body))
                if action == "confirm":
                    return self._json(200, engine.confirm_task(task_id, body))
                if action == "resume":
                    return self._json(200, engine.resume_task(task_id))
                if action == "rerun":
                    return self._json(200, engine.rerun_task(task_id))
                if action == "cancel":
                    return self._json(200, engine.cancel_task(task_id))
                if action == "rejudge":
                    rd = run_dir(task_id)
                    p = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name("sync_results.py")),
                         "--run", str(rd), "--rejudge",
                         "--pending-out", str(rd / "pending_rejudge.json")],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
                    if p.returncode != 0:
                        return self._json(500, {"error": p.stderr[-1000:]})
                    return self._json(200, {"path": str(rd / "pending_rejudge.json")})
            return self._json(404, {"error": "unknown endpoint"})
        except (ValueError, KeyError) as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:
            return self._json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def _serve_file(self, path):
        root = project_root().resolve()
        candidate = (root / path.lstrip("/")).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return self._json(404, {"error": "not found"})
        ctype = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return self._send(200, candidate.read_bytes(), ctype)

    def _serve_prototype(self):
        root = project_root().resolve()
        source = root / "prototype" / "index.html"
        return self._send(200, source.read_text(encoding="utf-8"), "text/html; charset=utf-8")


def main():
    user_store.bootstrap_from_env()
    cfg = load_config()["server"]
    httpd = ThreadingHTTPServer((cfg["host"], int(cfg["port"])), Handler)
    print("QA Platform 已启动: http://%s:%s/" % (cfg["host"], cfg["port"]))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
