# -*- coding: utf-8 -*-
"""Docker 部署文件最小回归测试。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_files_exist():
    for name in ("Dockerfile", "docker-compose.yml", ".dockerignore",
                 ".env.example", "docker-entrypoint.sh", "nginx.conf",
                 "scripts/deploy.sh"):
        assert (ROOT / name).is_file(), name


def test_dockerfile_uses_python_and_keeps_defaults():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in text
    assert "COPY scripts ./scripts" in text
    assert "COPY prototype ./prototype" in text
    assert "/app/defaults/config" in text
    assert "/app/defaults/profiles" in text
    assert 'CMD ["python", "scripts/server.py"]' in text


def test_compose_has_persistent_volumes_and_healthcheck():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "./data/runs:/app/runs" in text
    assert "./data/profiles:/app/profiles" in text
    assert "./data/config:/app/config" in text
    assert "QA_SERVER_PORT: 8765" in text
    assert "QA_MODEL_API_URL: ${QA_MODEL_API_URL:-}" in text
    assert "QA_DATABASE_BACKEND: postgres" in text
    assert "postgres:16-alpine" in text
    assert "nginx:1.27-alpine" in text
    assert "./data/postgres:/var/lib/postgresql/data" in text
    assert "expose:" in text
    assert "healthcheck:" in text


def test_only_front_publishes_port():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    front = text.split("  front:", 1)[1].split("  qa-platform:", 1)[0]
    qa = text.split("  qa-platform:", 1)[1].split("  postgres:", 1)[0]
    postgres = text.split("  postgres:", 1)[1].split("  migrate:", 1)[0]
    assert "ports:" in front
    assert "ports:" not in qa
    assert "ports:" not in postgres
    assert "proxy_pass http://qa-platform:8765" in (ROOT / "nginx.conf").read_text(encoding="utf-8")


def test_dockerignore_excludes_local_secrets_and_data():
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in ("runs/", "data/", ".env", "config/users.json",
                    "config/local.env", "config/platform.json"):
        assert pattern in text


def test_deploy_script_uses_isolated_docker_login_and_healthcheck():
    text = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    assert "DOCKER_CONFIG=\"$(mktemp -d)\"" in text
    assert "docker login \"$HARBOR_REGISTRY\"" in text
    assert "docker pull \"$IMAGE\"" in text
    assert "qa-platform:previous" in text
    assert "docker compose up -d --no-build --force-recreate qa-platform front" in text
    assert "curl -fsS --max-time 15" in text
    assert "HEALTH_PATH" in text


def test_gitignore_excludes_deploy_secrets():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in text
    assert "data/" in text
