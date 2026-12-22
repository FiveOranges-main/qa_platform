# -*- coding: utf-8 -*-
"""平台配置：环境变量优先，其次是 config/platform.json / config/platform.example.json。

所有路径都从项目根、用户目录或配置推导；代码里不写死具体 skill 绝对路径、
用例集名、题号、被测助手名或报告标题。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def project_root() -> Path:
    env = os.environ.get("QA_PROJECT_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def _skills_home() -> Path:
    env = os.environ.get("QA_SKILLS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path.home() / ".workbuddy" / "skills"


def _sub_env(value):
    if not isinstance(value, str):
        return value
    return _ENV_REF.sub(lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), value)


def _expand(value, root: Path):
    if not isinstance(value, str):
        return value

    value = _sub_env(value)
    if value.startswith("~/") or value.startswith("~\\"):
        value = os.path.expanduser(value)
    p = Path(value)
    if not p.is_absolute():
        p = root / p
    return str(p.resolve()) if p.exists() or p.parent.exists() else str(p)


def _env_bool(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _apply_env_overrides(cfg, root: Path):
    """部署时环境变量优先，避免上线改配置文件或代码。"""
    runtime = cfg["runtime"]
    runtime["use_builtin_adapters"] = _env_bool(
        "QA_USE_BUILTIN_ADAPTERS", runtime.get("use_builtin_adapters", True))
    runtime["allow_local_skills"] = _env_bool(
        "QA_ALLOW_LOCAL_SKILLS", runtime.get("allow_local_skills", False))

    if os.environ.get("QA_DATABASE_BACKEND"):
        cfg["database"]["backend"] = os.environ["QA_DATABASE_BACKEND"]
    if os.environ.get("QA_DATABASE_URL"):
        cfg["database"]["url"] = os.environ["QA_DATABASE_URL"]

    paths = cfg["paths"]
    for key, env in (("runs", "QA_RUNS_DIR"), ("profiles", "QA_PROFILES_DIR"),
                     ("assets", "QA_ASSETS_DIR"), ("prototype", "QA_PROTOTYPE_DIR"),
                     ("db", "QA_DB_PATH")):
        if os.environ.get(env):
            paths[key] = os.environ[env]
    if os.environ.get("QA_CONFIG_ADAPTERS_DIR"):
        cfg["adapters"]["config"] = os.environ["QA_CONFIG_ADAPTERS_DIR"]

    execution = cfg["execution"]
    for key, env in (("gap_seconds", "QA_GAP_SECONDS"), ("fail_limit", "QA_FAIL_LIMIT"),
                     ("probe_interval", "QA_PROBE_INTERVAL"),
                     ("watchdog_max_retries", "QA_WATCHDOG_MAX_RETRIES"),
                     ("lock_ttl_seconds", "QA_LOCK_TTL_SECONDS"),
                     ("lock_wait_seconds", "QA_LOCK_WAIT_SECONDS")):
        if os.environ.get(env):
            try:
                execution[key] = int(os.environ[env])
            except ValueError:
                pass

    model = cfg["model"]
    int_env = (("timeout", "QA_MODEL_TIMEOUT"),
               ("anchor_batch_size", "QA_ANCHOR_BATCH_SIZE"),
               ("judge_batch_size", "QA_JUDGE_BATCH_SIZE"),
               ("retry_limit", "QA_MODEL_RETRY_LIMIT"))
    str_env = (("provider", "QA_MODEL_PROVIDER"), ("api_url", "QA_MODEL_API_URL"),
               ("api_key_env", "QA_MODEL_API_KEY_ENV"), ("name", "QA_MODEL_NAME"),
               ("version", "QA_MODEL_VERSION"), ("anchors_file", "QA_ANCHORS_FILE"),
               ("anchor_mode", "QA_ANCHOR_MODE"),
               ("anchor_failure_policy", "QA_ANCHOR_FAILURE_POLICY"),
               ("anchor_cache_file", "QA_ANCHOR_CACHE_FILE"))
    for key, env in str_env:
        if os.environ.get(env):
            model[key] = os.environ[env]
    for key, env in int_env:
        if os.environ.get(env):
            try:
                model[key] = int(os.environ[env])
            except ValueError:
                pass
    if os.environ.get("QA_ANCHOR_SMOKE_QIDS"):
        model["anchor_smoke_qids"] = [x.strip() for x in os.environ["QA_ANCHOR_SMOKE_QIDS"].split(",")
                                      if x.strip()]
    if os.environ.get("QA_MODEL_RETRY_BACKOFF"):
        try:
            model["retry_backoff_seconds"] = float(os.environ["QA_MODEL_RETRY_BACKOFF"])
        except ValueError:
            pass
    if os.environ.get("QA_MODEL_TEMPERATURE"):
        try:
            model["temperature"] = float(os.environ["QA_MODEL_TEMPERATURE"])
        except ValueError:
            pass

    server = cfg["server"]
    if os.environ.get("QA_SERVER_HOST"):
        server["host"] = os.environ["QA_SERVER_HOST"]
    if os.environ.get("QA_SERVER_PORT"):
        try:
            server["port"] = int(os.environ["QA_SERVER_PORT"])
        except ValueError:
            pass
    if os.environ.get("QA_API_TOKEN"):
        server["api_token"] = os.environ["QA_API_TOKEN"]
    if os.environ.get("QA_ALLOWED_ORIGINS"):
        server["allowed_origins"] = [x.strip() for x in
                                     os.environ["QA_ALLOWED_ORIGINS"].split(",") if x.strip()]

    openapi = cfg.setdefault("openapi", {})
    for key, env in (("base_url", "QA_OPENAPI_BASE_URL"),
                     ("client_id_env", "QA_OPENAPI_CLIENT_ID_ENV"),
                     ("client_secret_env", "QA_OPENAPI_CLIENT_SECRET_ENV"),
                     ("subject_token_env", "QA_OPENAPI_SUBJECT_TOKEN_ENV"),
                     ("principal_ref", "QA_OPENAPI_PRINCIPAL_REF"),
                     ("identity_issuer", "QA_OPENAPI_IDENTITY_ISSUER"),
                     ("identity_subject", "QA_OPENAPI_IDENTITY_SUBJECT")):
        if os.environ.get(env):
            openapi[key] = os.environ[env]
    for key, env in (("subject_token_expires_in", "QA_OPENAPI_SUBJECT_TOKEN_EXPIRES_IN"),
                     ("poll_interval", "QA_OPENAPI_POLL_INTERVAL"),
                     ("poll_timeout", "QA_OPENAPI_POLL_TIMEOUT")):
        if os.environ.get(env):
            try:
                openapi[key] = int(os.environ[env])
            except ValueError:
                pass


def _load_env_file(root: Path):
    """加载本地临时 env 文件；已存在的环境变量优先，不覆盖。"""
    path = root / "config" / "local.env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def load_config() -> dict:
    root = project_root()
    _load_env_file(root)
    explicit = os.environ.get("QA_PLATFORM_CONFIG")
    candidates = [Path(explicit).expanduser()] if explicit else [
        root / "config" / "platform.json",
        root / "config" / "platform.example.json",
    ]
    cfg = {}
    for p in candidates:
        if p.exists():
            cfg = json.loads(p.read_text(encoding="utf-8"))
            break
    cfg.setdefault("root", str(root))

    home = _skills_home()
    cfg.setdefault("skills", {})
    cfg["skills"].setdefault("qa", os.environ.get("QA_SKILL_DIR", str(home / "onto-qa-app-question-test")))
    cfg["skills"].setdefault("data", os.environ.get("QA_DATA_SKILL_DIR", str(home / "web-data-fetch")))

    cfg.setdefault("runtime", {})
    cfg["runtime"].setdefault("use_builtin_adapters", True)
    cfg["runtime"].setdefault("allow_local_skills", False)

    cfg.setdefault("adapters", {})
    cfg["adapters"].setdefault("collector", str(root / "scripts" / "adapters" / "collector"))
    cfg["adapters"].setdefault("source", str(root / "scripts" / "adapters" / "source"))
    cfg["adapters"].setdefault("report", str(root / "scripts" / "adapters" / "report"))
    cfg["adapters"].setdefault("config", str(root / "config" / "adapters"))

    cfg.setdefault("database", {})
    cfg["database"].setdefault("backend", os.environ.get("QA_DATABASE_BACKEND", "sqlite"))
    cfg["database"].setdefault("url", os.environ.get("QA_DATABASE_URL", ""))

    cfg.setdefault("paths", {})
    cfg["paths"].setdefault("runs", str(root / "runs"))
    cfg["paths"].setdefault("profiles", str(root / "profiles"))
    cfg["paths"].setdefault("assets", str(root / "assets"))
    cfg["paths"].setdefault("prototype", str(root / "prototype"))
    cfg["paths"].setdefault("db", str(root / "runs" / "platform.sqlite3"))

    cfg.setdefault("execution", {})
    cfg["execution"].setdefault("gap_seconds", int(os.environ.get("QA_GAP_SECONDS", "15")))
    cfg["execution"].setdefault("fail_limit", int(os.environ.get("QA_FAIL_LIMIT", "3")))
    cfg["execution"].setdefault("probe_interval", int(os.environ.get("QA_PROBE_INTERVAL", "60")))
    cfg["execution"].setdefault("watchdog_max_retries", int(os.environ.get("QA_WATCHDOG_MAX_RETRIES", "3")))
    cfg["execution"].setdefault("lock_ttl_seconds", int(os.environ.get("QA_LOCK_TTL_SECONDS", "300")))
    cfg["execution"].setdefault("lock_wait_seconds", int(os.environ.get("QA_LOCK_WAIT_SECONDS", "60")))

    cfg.setdefault("model", {})
    cfg["model"].setdefault("provider", os.environ.get("QA_MODEL_PROVIDER", "openai"))
    cfg["model"].setdefault("api_url", os.environ.get("QA_MODEL_API_URL", ""))
    cfg["model"].setdefault("api_key_env", os.environ.get("QA_MODEL_API_KEY_ENV", "QA_MODEL_API_KEY"))
    cfg["model"].setdefault("name", os.environ.get("QA_MODEL_NAME", "deepseek-v4.1-flash"))
    cfg["model"].setdefault("version", os.environ.get("QA_MODEL_VERSION", "deepseek-v4.1-flash"))
    cfg["model"].setdefault("temperature", 0)
    cfg["model"].setdefault("timeout", int(os.environ.get("QA_MODEL_TIMEOUT", "300")))
    cfg["model"].setdefault("anchors_file", os.environ.get("QA_ANCHORS_FILE", str(root / "config" / "anchors.json")))
    cfg["model"].setdefault("anchor_batch_size", int(os.environ.get("QA_ANCHOR_BATCH_SIZE", "5")))
    cfg["model"].setdefault("anchor_mode", os.environ.get("QA_ANCHOR_MODE", "smoke"))
    cfg["model"].setdefault("anchor_failure_policy", os.environ.get("QA_ANCHOR_FAILURE_POLICY", "warn"))
    cfg["model"].setdefault(
        "anchor_smoke_qids",
        ["SM-BR-01", "SM-SR-01", "SM-SR-04", "SM-API-03", "SM-BOM-03", "SM-ORD-01", "SM-PUR-04"])
    cfg["model"].setdefault("anchor_cache_file", os.environ.get("QA_ANCHOR_CACHE_FILE", "anchor_calibration.json"))
    cfg["model"].setdefault("judge_batch_size", int(os.environ.get("QA_JUDGE_BATCH_SIZE", "0")))
    cfg["model"].setdefault("retry_limit", int(os.environ.get("QA_MODEL_RETRY_LIMIT", "2")))
    cfg["model"].setdefault("retry_backoff_seconds", float(os.environ.get("QA_MODEL_RETRY_BACKOFF", "1")))

    cfg.setdefault("server", {})
    cfg["server"].setdefault("host", os.environ.get("QA_SERVER_HOST", "127.0.0.1"))
    cfg["server"].setdefault("port", int(os.environ.get("QA_SERVER_PORT", "8765")))
    cfg["server"].setdefault("api_token", os.environ.get("QA_API_TOKEN", ""))
    cfg["server"].setdefault(
        "allowed_origins",
        [x.strip() for x in os.environ.get("QA_ALLOWED_ORIGINS", "").split(",") if x.strip()],
    )

    cfg.setdefault("openapi", {})
    cfg["openapi"].setdefault("base_url", os.environ.get("QA_OPENAPI_BASE_URL", ""))
    cfg["openapi"].setdefault("client_id_env", os.environ.get("QA_OPENAPI_CLIENT_ID_ENV", "PA_CLIENT_ID"))
    cfg["openapi"].setdefault("client_secret_env", os.environ.get("QA_OPENAPI_CLIENT_SECRET_ENV", "PA_CLIENT_SECRET"))
    cfg["openapi"].setdefault("subject_token_env", os.environ.get("QA_OPENAPI_SUBJECT_TOKEN_ENV", "PA_SUBJECT_TOKEN"))
    cfg["openapi"].setdefault("principal_ref", os.environ.get("QA_OPENAPI_PRINCIPAL_REF", ""))
    cfg["openapi"].setdefault("identity_issuer", os.environ.get("QA_OPENAPI_IDENTITY_ISSUER", ""))
    cfg["openapi"].setdefault("identity_subject", os.environ.get("QA_OPENAPI_IDENTITY_SUBJECT", ""))
    cfg["openapi"].setdefault("subject_token_expires_in", int(os.environ.get("QA_OPENAPI_SUBJECT_TOKEN_EXPIRES_IN", "1800")))
    cfg["openapi"].setdefault("poll_interval", int(os.environ.get("QA_OPENAPI_POLL_INTERVAL", "2")))
    cfg["openapi"].setdefault("poll_timeout", int(os.environ.get("QA_OPENAPI_POLL_TIMEOUT", "600")))
    cfg["openapi"].setdefault("recommended_sets", {})

    for section in ("skills", "paths", "adapters"):
        for k, v in list(cfg[section].items()):
            if isinstance(v, str):
                cfg[section][k] = _expand(v, root)
    for k, v in list(cfg["model"].items()):
        if not isinstance(v, str):
            continue
        # 只有 anchors_file 是路径；模型地址、模型名、环境变量名不能被路径化。
        cfg["model"][k] = _expand(v, root) if k == "anchors_file" else _sub_env(v)
    for k, v in list(cfg["database"].items()):
        if isinstance(v, str):
            cfg["database"][k] = _sub_env(v)
    cfg["server"]["host"] = _sub_env(cfg["server"].get("host")) or "127.0.0.1"
    cfg["server"]["port"] = _sub_env(cfg["server"].get("port")) or "8765"
    try:
        cfg["server"]["port"] = int(cfg["server"]["port"])
    except (TypeError, ValueError):
        cfg["server"]["port"] = 8765
    cfg["server"]["api_token"] = _sub_env(cfg["server"].get("api_token"))
    _apply_env_overrides(cfg, root)
    for section in ("paths", "adapters"):
        for k, v in list(cfg[section].items()):
            if isinstance(v, str):
                cfg[section][k] = _expand(v, root)
    if cfg["model"].get("anchors_file"):
        cfg["model"]["anchors_file"] = _expand(cfg["model"]["anchors_file"], root)
    return cfg


def skill_script(script_name: str, skill: str = "qa") -> str:
    cfg = load_config()
    return str(Path(cfg["skills"][skill]) / "scripts" / script_name)


def skill_asset(relative: str, skill: str = "data") -> str:
    cfg = load_config()
    return str(Path(cfg["skills"][skill]) / relative)


def adapter_script(script_name: str, kind: str = "source") -> str:
    """返回内置适配器脚本路径；只有显式开启时才回退到本地 skill。"""
    cfg = load_config()
    runtime = cfg.get("runtime") or {}
    builtin = Path(cfg["adapters"][kind]) / script_name
    if runtime.get("use_builtin_adapters", True) and builtin.exists():
        return str(builtin)
    if runtime.get("allow_local_skills"):
        skill = "qa" if kind == "collector" else "data"
        return skill_script(script_name, skill)
    return str(builtin)


def adapter_config(name: str) -> str:
    """适配器配置：优先 config/adapters/<name>，再找内置示例。"""
    explicit = Path(name)
    if explicit.exists():
        return str(explicit)
    cfg = load_config()
    base = Path(cfg["adapters"]["config"])
    candidate = base / name
    if candidate.exists():
        return str(candidate)
    example = base / (name if name.endswith(".example.json") else
                      name.replace(".json", ".example.json"))
    return str(example if example.exists() else candidate)


def env_name(value: str | None, default: str) -> str:
    return (value or default).strip()


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError("环境变量 %s 未设置" % name)
    return value


def runs_dir() -> Path:
    return Path(load_config()["paths"]["runs"])


def profiles_dir() -> Path:
    return Path(load_config()["paths"]["profiles"])


def run_dir(task_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", task_id)
    if not safe or safe in (".", ".."):
        raise ValueError("非法 task_id: %s" % task_id)
    return runs_dir() / safe
