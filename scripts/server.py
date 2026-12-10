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

import credential_store
from curl_credentials import extract_credentials, parse_curl_command, split_blocks
from platform_config import load_config, project_root, run_dir
from xlsx_cases import parse_xlsx_cases
import platform_engine as engine
import platform_store as store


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

    def _authorized(self, query=""):
        token = self._server_cfg().get("api_token")
        if not token:
            return True
        auth = self.headers.get("Authorization", "")
        provided = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if not provided:
            provided = (parse_qs(query).get("token") or [""])[0]
        return provided == token

    def _require_auth(self, path, query=""):
        if path in ("/api/health", "/health"):
            return True
        if path in ("/", "/prototype", "/prototype/index.html") or path.startswith(("/assets/", "/prototype/")):
            return True
        return self._authorized(query)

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
        self._send(code, obj)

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
        try:
            if not self._require_auth(path, parts.query):
                return self._json(401, {"error": "unauthorized"})
            if path in ("/api/health", "/health"):
                model = load_config()["model"]
                key_env = model.get("api_key_env") or "QA_MODEL_API_KEY"
                return self._json(200, {
                    "ok": True,
                    "tasks": len(store.list_tasks()),
                    "model_configured": bool(model.get("api_url") and os.environ.get(key_env)),
                    "model_name": model.get("name", ""),
                })
            if path in ("/api/tasks", "/tasks"):
                return self._json(200, engine.list_views())
            if path in ("/api/profiles", "/profiles"):
                return self._json(200, engine.profiles_view())
            if path in ("/api/credentials", "/credentials"):
                return self._json(200, credential_store.list_credentials())
            if path.startswith("/api/tasks/"):
                tail = path[len("/api/tasks/"):].split("/")
                task_id = tail[0]
                if len(tail) == 1:
                    return self._json(200, engine.get_task_view(task_id))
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
                else:
                    return self._json(404, {"error": "unknown task resource"})
                return self._json(200, json.loads(data.read_text(encoding="utf-8")) if data.exists() else {})
            if path.startswith("/tasks/") and path.endswith("/report"):
                task_id = path[len("/tasks/"):-len("/report")]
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
        except Exception as e:
            return self._json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path).rstrip("/") or "/"
        try:
            if not self._require_auth(path, parts.query):
                return self._json(401, {"error": "unauthorized"})
            body = self._body()
            if path in ("/api/credentials/import", "/credentials/import"):
                parsed = extract_credentials(body.get("curl_text", ""))
                summary = credential_store.put(
                    body.get("cookie_env") or "QA_COOKIE",
                    body.get("credential_id") or "default",
                    parsed,
                )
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
            if path in ("/api/tasks/batch", "/tasks/batch"):
                ids = body.get("ids") or []
                if not isinstance(ids, list):
                    return self._json(400, {"error": "ids 必须是数组"})
                action = str(body.get("action") or "").strip()
                if action not in ("cancel", "resume", "rerun", "archive", "unarchive", "delete", "restore", "purge"):
                    return self._json(400, {"error": "不支持的批量操作"})
                return self._json(200, engine.batch_tasks(ids, action))
            if path in ("/api/tasks", "/tasks"):
                result = engine.create_task(body)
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
                if action == "curl":
                    return self._json(200, engine.update_task_curl(
                        task_id, body.get("curl_text", ""), body.get("cookie_env") or "QA_COOKIE"))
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
        tpl = root / "prototype" / "index.template.html"
        fallback = root / "prototype" / "index.html"
        source = tpl if tpl.exists() else fallback
        html = source.read_text(encoding="utf-8")
        tasks = engine.list_views()
        seed = []
        for t in tasks:
            try:
                rows = engine.view_data(t["task_id"])
                if rows:
                    seed = rows
                    break
            except Exception:
                continue
        html = html.replace("__DATA__", json.dumps(seed, ensure_ascii=False))
        return self._send(200, html, "text/html; charset=utf-8")


def main():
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
