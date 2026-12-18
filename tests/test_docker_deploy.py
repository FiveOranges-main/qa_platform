# -*- coding: utf-8 -*-
"""Docker 部署文件最小回归测试。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_files_exist():
    for name in ("Dockerfile.api", "Dockerfile.web", "docker-compose.yml",
                 ".dockerignore", ".env.example", "docker-entrypoint.sh",
                 "nginx.conf", "scripts/deploy.sh"):
        assert (ROOT / name).is_file(), name


def test_dockerfiles_split_web_and_api():
    web = (ROOT / "Dockerfile.web").read_text(encoding="utf-8")
    api = (ROOT / "Dockerfile.api").read_text(encoding="utf-8")
    assert "nginx:1.27-alpine" in web
    assert "COPY prototype /usr/share/nginx/html/prototype" in web
    assert "prototype/index.html /usr/share/nginx/html/index.html" in web
    assert "FROM docker.m.daocloud.io/library/python:3.12-slim" in api
    assert "COPY scripts ./scripts" in api
    assert "COPY assets ./assets" in api
    assert "COPY assets ./assets" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["python", "scripts/server.py"]' in api


def test_compose_has_web_api_gateway_postgres():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for service in ("  web:", "  api:", "  postgres:", "  gateway:"):
        assert service in text
    assert text.count("# managed by deploy.sh") == 2
    assert "./data/runs:/app/runs" in text
    assert "./data/profiles:/app/profiles" in text
    assert "./data/config:/app/config" in text
    assert "./data/postgres:/var/lib/postgresql/data" in text
    assert "QA_MODEL_TIMEOUT: ${QA_MODEL_TIMEOUT:-300}" in text
    assert "QA_JUDGE_BATCH_SIZE: ${QA_JUDGE_BATCH_SIZE:-3}" in text
    assert "healthcheck:" in text


def test_only_gateway_publishes_port():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    web = text.split("  web:", 1)[1].split("  api:", 1)[0]
    api = text.split("  api:", 1)[1].split("  postgres:", 1)[0]
    gateway = text.split("  gateway:", 1)[1].split("  migrate:", 1)[0]
    assert "ports:" not in web
    assert "ports:" not in api
    assert "ports:" in gateway


def test_nginx_conf_connects_web_and_api():
    text = (ROOT / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_pass http://api:8765" in text
    assert "proxy_pass http://web:80" in text
    assert "location /api/" in text
    assert "location /tasks" in text
    assert "location /reports/" in text


def test_deploy_script_uses_reference_contract():
    text = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "managed by deploy.sh" in text
    assert "qa-platform-docker-config" in text
    assert "HARBOR_USERNAME" in text
    assert "HARBOR_PASSWORD" in text
    assert "docker pull" in text
    assert "docker compose" in text
    assert "qa-platform-gateway" in text
    assert "HEALTH_URL" in text
    assert "read_env_value" in text
    assert "source \".env\"" not in text
    assert "sync_postgres_password" in text
    assert "ALTER ROLE" in text
    assert "$DC up -d --no-deps postgres" in text
    assert "$DC up -d --no-deps --force-recreate web api" in text
    assert "已回滚" in text
    assert "--prune" in text


def test_dockerignore_excludes_local_secrets_and_data():
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in ("runs/", "data/", ".env", "config/users.json",
                    "config/local.env", "config/platform.json"):
        assert pattern in text


def test_gitignore_excludes_deploy_secrets():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in text
    assert "data/" in text


def test_entrypoint_syncs_versioned_config():
    text = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "/app/defaults/config" in text
    assert "/app/defaults/profiles" in text
    for marker in (
        "anchors.json",
        "anchors.full.json",
        "platform.example.json",
        "index.json",
        "ontoqa-smoke-binary-v2.json",
        "rm -f /app/profiles/ontoqa-smoke-binary.json",
        "cp -f",
    ):
        assert marker in text
