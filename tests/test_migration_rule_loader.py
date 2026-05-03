from __future__ import annotations

from cleanpilot.core.migration_rule_loader import MigrationRuleLoader


def test_load_migration_rules_from_builtin_config() -> None:
    rules = MigrationRuleLoader().load_migration_rules()

    assert len(rules) >= 7
    ids = {rule.rule_id for rule in rules}
    assert "pip_cache" in ids
    assert "gradle_user_home" in ids
    assert "npm_cache" not in ids
    assert "chrome_cache" in ids
    assert "edge_cache" in ids


def test_missing_migration_rules_file_is_created(tmp_path) -> None:
    loader = MigrationRuleLoader(config_dir=tmp_path)

    rules = loader.load_migration_rules()

    assert rules
    assert (tmp_path / "migration_rules.yaml").exists()
