from __future__ import annotations

import re

from cleanpilot.core.models import CleanRule
from cleanpilot.core.rule_loader import RuleLoader, save_user_rules
from cleanpilot.core.rule_utils import generate_custom_rule_id


def make_user_rule(rule_id: str = "custom_keep_id", updated_at: str = "2026-05-03 15:30:12") -> CleanRule:
    return CleanRule(
        id=rule_id,
        name="我的项目缓存",
        category="开发缓存",
        enabled=True,
        risk_level="low",
        paths=[r"D:\code_2026"],
        recursive=True,
        patterns=["__pycache__", ".pytest_cache", "build", "dist"],
        exclude_patterns=["*.lock"],
        older_than_days=0,
        delete_empty_dirs=True,
        require_admin=False,
        description="清理项目缓存。",
        impact="不会影响源码。",
        recommendation="建议扫描确认后再清理。",
        source="user",
        updated_at=updated_at,
    )


def test_generate_custom_rule_id_format() -> None:
    rule_id = generate_custom_rule_id()

    assert re.fullmatch(r"custom_\d{8}_\d{6}_[0-9a-f]{4}", rule_id)


def test_custom_rule_id_stays_same_after_save(tmp_path) -> None:
    rule = make_user_rule()

    save_user_rules([rule], config_dir=tmp_path)
    reloaded = RuleLoader(config_dir=tmp_path).load_user_rules()[0]

    assert reloaded.id == "custom_keep_id"


def test_updated_at_changes_after_edit(tmp_path) -> None:
    original = make_user_rule(updated_at="2026-05-03 15:30:12")
    edited = original.model_copy(update={"name": "我的项目缓存 v2", "updated_at": "2026-05-03 15:35:00"})

    save_user_rules([original], config_dir=tmp_path)
    save_user_rules([edited], config_dir=tmp_path)
    reloaded = RuleLoader(config_dir=tmp_path).load_user_rules()[0]

    assert reloaded.id == original.id
    assert reloaded.updated_at == "2026-05-03 15:35:00"
    assert reloaded.name == "我的项目缓存 v2"


def test_deleted_rule_is_removed_from_yaml(tmp_path) -> None:
    keep = make_user_rule(rule_id="custom_keep")
    remove = make_user_rule(rule_id="custom_remove")

    save_user_rules([keep, remove], config_dir=tmp_path)
    save_user_rules([keep], config_dir=tmp_path)
    reloaded_ids = {rule.id for rule in RuleLoader(config_dir=tmp_path).load_user_rules()}

    assert "custom_keep" in reloaded_ids
    assert "custom_remove" not in reloaded_ids
