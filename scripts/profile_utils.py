# -*- coding: utf-8 -*-
"""Profile 加载、双版校验、sha256 冻结。

哈希口径：同名 .json 文件是规范化来源；若只有 .yaml 则哈希其原始字节。
这样无论运行机是否安装 pyyaml，老任务都能按同一 sha256 复现。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from platform_config import profiles_dir

try:
    import yaml
except ImportError:
    yaml = None


class ProfileError(RuntimeError):
    pass


def load_profile(name: str, base_dir: Path | None = None) -> tuple[dict, bytes, Path]:
    base = base_dir or profiles_dir()
    raw_path = Path(name)
    if raw_path.exists() and raw_path.suffix.lower() in (".yaml", ".yml", ".json"):
        yp = jp = None
        src = raw_path.resolve()
    else:
        yp = base / (name + ".yaml")
        jp = base / (name + ".json")
        src = jp if jp.exists() else yp

    if not src.exists():
        raise ProfileError("找不到 profile: %s（已查 %s / %s）" % (name, yp, jp))

    if src.suffix.lower() == ".json":
        raw = src.read_bytes()
        profile = json.loads(raw.decode("utf-8"))
    else:
        raw = src.read_bytes()
        if yaml is None:
            raise ProfileError("需要 pyyaml 才能读取 %s；请提供同名 .json profile" % src)
        profile = yaml.safe_load(raw.decode("utf-8"))

    if not isinstance(profile, dict):
        raise ProfileError("profile 顶层必须是对象: %s" % src)
    return profile, raw, src


def profile_sha256(name: str, base_dir: Path | None = None) -> str:
    """返回规范化 sha256：优先同名 .json 文件字节。"""
    base = base_dir or profiles_dir()
    raw_path = Path(name)
    if raw_path.exists() and raw_path.suffix.lower() in (".yaml", ".yml", ".json"):
        src = raw_path.resolve()
    else:
        jp = base / (name + ".json")
        yp = base / (name + ".yaml")
        src = jp if jp.exists() else yp
    if not src.exists():
        raise ProfileError("找不到 profile: %s" % name)
    return hashlib.sha256(src.read_bytes()).hexdigest()


def validate_profile(profile: dict, name: str = "") -> list[str]:
    errors = []
    mode = profile.get("verdict_mode", "score")
    if mode not in ("binary", "score"):
        errors.append("verdict_mode 必须是 binary 或 score")
    if not profile.get("name"):
        errors.append("profile 缺少 name")
    if not profile.get("principle"):
        errors.append("profile 缺少 principle（判定口径）")

    if mode == "binary":
        verdicts = profile.get("verdicts") or []
        keys = {v.get("key") for v in verdicts if isinstance(v, dict)}
        for required in ("pass", "fail", "not_collected"):
            if required not in keys:
                errors.append("binary profile 缺少 verdict key: %s" % required)
        report = profile.get("report") or {}
        if not isinstance(report.get("show"), list) or not report["show"]:
            errors.append("binary profile.report.show 必须是非空数组")
    else:
        dims = profile.get("dimensions") or []
        if not dims:
            errors.append("score profile 缺少 dimensions")
        seen = set()
        total_max = 0
        for d in dims:
            if not isinstance(d, dict):
                errors.append("dimensions 元素必须是对象")
                continue
            key = d.get("key")
            if not key or key in seen:
                errors.append("dimensions.key 缺失或重复: %s" % key)
            seen.add(key)
            mx = d.get("max")
            if not isinstance(mx, (int, float)):
                errors.append("维度 %s 的 max 必须是数字" % key)
            else:
                total_max += mx
            mn = d.get("min")
            if mx == 0 and not isinstance(mn, (int, float)):
                errors.append("扣分项 %s 必须提供 min" % key)
        if total_max != 100:
            errors.append("dimensions 满分合计应为 100，当前 %s" % total_max)
        th = profile.get("thresholds") or {}
        for k in ("pass", "conditional"):
            if not isinstance(th.get(k), (int, float)):
                errors.append("thresholds.%s 必须是数字" % k)
        if not isinstance(profile.get("deduction_hints", {}), dict):
            errors.append("deduction_hints 必须是对象")
        if not isinstance(profile.get("attribution", {}), dict):
            errors.append("attribution 必须是对象")

    # 双版强制要求：当前任务环境未装 pyyaml，但两种版本必须同时存在。
    if name and not Path(name).exists():
        base = profiles_dir()
        yp, jp = base / (name + ".yaml"), base / (name + ".json")
        missing = [p.name for p in (yp, jp) if not p.exists()]
        if missing:
            errors.append("profile 缺少配套文件: %s" % ", ".join(missing))
    return errors


def assert_profile(profile: dict, name: str = "") -> None:
    errors = validate_profile(profile, name)
    if errors:
        raise ProfileError("profile 校验失败: " + "; ".join(errors))


def freeze_task_profile(task: dict, profile_name: str | None = None) -> dict:
    name = profile_name or task.get("profile")
    if not name:
        raise ProfileError("task 缺少 profile 字段")
    profile, _, _ = load_profile(name)
    assert_profile(profile, name)
    digest = profile_sha256(name)
    task["profile"] = name
    task["profile_sha256"] = digest
    task["verdict_mode"] = profile.get("verdict_mode", "score")
    return task


def check_task_profile(task: dict) -> tuple[dict, str | None]:
    """渲染前校验冻结口径，返回 (profile, 警告文本)。"""
    name = task["profile"]
    profile, _, _ = load_profile(name)
    actual = profile_sha256(name)
    expected = task.get("profile_sha256")
    warning = None
    if not expected:
        warning = "任务未冻结 profile_sha256，无法验证口径一致性"
    elif expected != actual:
        warning = "profile 已变化：任务冻结 %s，当前 %s" % (expected[:12], actual[:12])
    if task.get("verdict_mode") != profile.get("verdict_mode", "score"):
        raise ProfileError("task.verdict_mode 与 profile 不一致")
    return profile, warning
