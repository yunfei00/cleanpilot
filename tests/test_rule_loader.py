from __future__ import annotations

import yaml

from cleanpilot.core.models import CleanRule
from cleanpilot.core.rule_loader import RuleLoader, save_user_rules


def make_rule(rule_id: str = "custom_test", source: str = "user") -> CleanRule:
    return CleanRule(
        id=rule_id,
        name="测试用户规则",
        category="自定义规则",
        enabled=True,
        risk_level="low",
        paths=[r"D:\cache"],
        recursive=True,
        patterns=["*"],
        exclude_patterns=["*.lock"],
        older_than_days=0,
        delete_empty_dirs=True,
        require_admin=False,
        description="测试描述",
        impact="测试影响",
        recommendation="测试建议",
        source=source,
        updated_at="2026-05-03 15:30:12" if source == "user" else None,
    )


def test_load_builtin_rules() -> None:
    rules = RuleLoader().load_builtin_rules()

    assert rules
    assert len(rules) >= 8


def test_builtin_rules_have_required_fields(tmp_path) -> None:
    rules = RuleLoader(user_config_dir=tmp_path).load_rules()

    for rule in rules:
        assert rule.id
        assert rule.name
        assert rule.paths
        assert rule.description
        assert rule.impact
        assert rule.recommendation


def test_builtin_rule_risk_levels_are_valid(tmp_path) -> None:
    rules = RuleLoader(user_config_dir=tmp_path).load_rules()
    valid = {"low", "medium", "high", "danger"}

    assert all(rule.risk_level in valid for rule in rules)


def test_missing_user_rules_file_returns_empty_and_creates_file(tmp_path) -> None:
    loader = RuleLoader(config_dir=tmp_path)

    rules = loader.load_user_rules()

    assert rules == []
    assert (tmp_path / "user_rules.yaml").exists()


def test_default_user_rules_are_saved_under_local_app_data(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    rule = make_rule()

    RuleLoader().save_user_rules([rule])

    user_rules_path = tmp_path / "LocalAppData" / "CleanPilot" / "config" / "user_rules.yaml"
    assert user_rules_path.exists()
    data = yaml.safe_load(user_rules_path.read_text(encoding="utf-8"))
    assert [item["id"] for item in data["rules"]] == [rule.id]


def test_save_and_reload_user_rules(tmp_path) -> None:
    rule = make_rule()

    save_user_rules([rule], config_dir=tmp_path)
    reloaded = RuleLoader(config_dir=tmp_path).load_user_rules()

    assert len(reloaded) == 1
    assert reloaded[0].id == rule.id
    assert reloaded[0].source == "user"
    assert reloaded[0].name == "测试用户规则"


def test_builtin_rules_are_not_saved_to_user_rules(tmp_path) -> None:
    builtin_rule = make_rule(rule_id="builtin_like", source="builtin")

    save_user_rules([builtin_rule], config_dir=tmp_path)
    data = yaml.safe_load((tmp_path / "user_rules.yaml").read_text(encoding="utf-8"))

    assert data == {"rules": []}


def test_load_all_rules_returns_builtin_and_user(tmp_path) -> None:
    builtin_rule = make_rule(rule_id="builtin_test", source="builtin")
    user_rule = make_rule(rule_id="custom_test", source="user")
    (tmp_path / "builtin_rules.yaml").write_text(
        yaml.safe_dump({"rules": [builtin_rule.model_dump(mode="json")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    save_user_rules([user_rule], config_dir=tmp_path)

    rules = RuleLoader(config_dir=tmp_path).load_all_rules()

    assert [rule.id for rule in rules] == ["builtin_test", "custom_test"]


def test_user_rule_id_conflicting_with_builtin_overrides_builtin(tmp_path) -> None:
    builtin_rule = make_rule(rule_id="same_id", source="builtin")
    user_rule = make_rule(rule_id="same_id", source="user").model_copy(update={"name": "override"})
    (tmp_path / "builtin_rules.yaml").write_text(
        yaml.safe_dump({"rules": [builtin_rule.model_dump(mode="json")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    save_user_rules([user_rule], config_dir=tmp_path)

    rules = RuleLoader(config_dir=tmp_path).load_all_rules()

    assert len(rules) == 1
    assert rules[0].source == "user"
    assert rules[0].name == "override"


def test_deleted_builtin_rule_is_hidden(tmp_path) -> None:
    builtin_rule = make_rule(rule_id="hide_me", source="builtin")
    deleted_rule = builtin_rule.model_copy(update={"source": "deleted", "enabled": False})
    (tmp_path / "builtin_rules.yaml").write_text(
        yaml.safe_dump({"rules": [builtin_rule.model_dump(mode="json")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    save_user_rules([deleted_rule], config_dir=tmp_path)

    rules = RuleLoader(config_dir=tmp_path).load_all_rules()

    assert rules == []


def test_deleted_builtin_marker_is_preserved_on_later_saves(tmp_path) -> None:
    builtin_rule = make_rule(rule_id="hide_me", source="builtin")
    deleted_rule = builtin_rule.model_copy(update={"source": "deleted", "enabled": False})
    custom_rule = make_rule(rule_id="custom_test", source="user")
    (tmp_path / "builtin_rules.yaml").write_text(
        yaml.safe_dump({"rules": [builtin_rule.model_dump(mode="json")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    save_user_rules([deleted_rule], config_dir=tmp_path)
    save_user_rules([custom_rule], config_dir=tmp_path)

    user_rules = RuleLoader(config_dir=tmp_path).load_user_rules()
    visible_rules = RuleLoader(config_dir=tmp_path).load_all_rules()

    assert {rule.source for rule in user_rules} == {"deleted", "user"}
    assert [rule.id for rule in visible_rules] == ["custom_test"]
