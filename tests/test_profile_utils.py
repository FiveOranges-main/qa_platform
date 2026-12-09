# -*- coding: utf-8 -*-
"""判卷标准校验与 sha 冻结最小回归测试。"""
from __future__ import annotations

from pathlib import Path

import pytest

from profile_utils import (
    ProfileError,
    assert_profile_name,
    load_profile,
    validate_profile,
    write_profile,
)

BINARY_PROFILE = {
    "name": "selftest-binary",
    "scene": "selftest",
    "version": "v1",
    "verdict_mode": "binary",
    "principle": "按预期要点判定通过或不通过",
    "verdicts": [
        {"key": "pass", "label": "通过"},
        {"key": "fail", "label": "不通过"},
        {"key": "not_collected", "label": "未采集"},
    ],
    "report": {"group_by": "category", "show": ["qid", "prompt", "verdict"]},
}


def test_assert_profile_name_rejects_path_traversal():
    with pytest.raises(ProfileError):
        assert_profile_name("../bad")


def test_validate_profile_requires_principle():
    profile = dict(BINARY_PROFILE)
    profile.pop("principle")
    errors = validate_profile(profile, "")
    assert any("principle" in e for e in errors)


def test_write_and_load_profile(tmp_path: Path):
    sha = write_profile("selftest-binary", BINARY_PROFILE, base_dir=tmp_path)
    loaded, _, _ = load_profile("selftest-binary", base_dir=tmp_path)
    assert loaded["verdict_mode"] == "binary"
    assert (tmp_path / "selftest-binary.json").exists()
    assert (tmp_path / "selftest-binary.yaml").exists()
    assert len(sha) == 64
