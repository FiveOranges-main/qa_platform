# -*- coding: utf-8 -*-
"""Docker 部署文件最小回归测试。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_files_exist():
    for name in ("Dockerfile", "docker-compose.yml", ".dockerignore",
                 ".env.example", "docker-entrypoint.sh"):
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
    assert "QA_SERVER_PORT: ${QA_SERVER_PORT:-8765}" in text
    assert "QA_MODEL_API_URL: ${QA_MODEL_API_URL:-}" in text
    assert "healthcheck:" in text


def test_dockerignore_excludes_local_secrets_and_data():
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in ("runs/", "data/", ".env", "config/users.json",
                    "config/local.env", "config/platform.json"):
        assert pattern in text


def test_gitignore_excludes_deploy_secrets():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in text
    assert "data/" in text
